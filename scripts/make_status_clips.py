#!/usr/bin/env python3
"""Make the pack of status clips the robot speaks (firmware/brain-core/main/clips/).

Each status in sandy_status.c's table has the Arabic sentence she says when it is shown.
This renders those sentences in her voice, cuts them to 16 kHz mono, levels them, encodes
them as IMA ADPCM and writes one pack in the format sandy_clips.h reads. The clips are
named by the status's heartbeat id, so a renamed status finds no clip and stays silent
rather than saying the wrong line, and `--check` names every status with no clip.

Three ways to get the audio:

  --from-gemini        her own voice, through the backend's Gemini TTS
                       (integrations/gemini_tts.py, GEMINI_TTS_VOICE). Needs GEMINI_API_KEY
                       in the environment and makes one paid call per sentence.
  --from-wavs DIR      one WAV per status, named <id>.wav (no_wifi.wav, ...), any rate,
                       16-bit, mono or stereo: a recording or another TTS.
  --from-recording F   one WAV with every line of `--list` said in order, a clear pause
                       (about 2 s) between lines. It is cut at the pauses of at least
                       `--gap` seconds (0.8) and must give exactly one piece per line, each
                       about as long as its sentence, or nothing is written. `--keep DIR`
                       also saves each piece as <id>.wav to listen to.

Usage (from the repo root, the backend's packages installed):
  GEMINI_API_KEY=... python3 scripts/make_status_clips.py --from-gemini
  python3 scripts/make_status_clips.py --from-wavs ~/sandy-clips
  python3 scripts/make_status_clips.py --from-recording ~/Downloads/sandy-status.wav --keep ~/Downloads/sandy-pieces
  python3 scripts/make_status_clips.py --check
  python3 scripts/make_status_clips.py --list

The firmware build embeds main/clips/status_clips.bin when it exists (main/CMakeLists.txt);
without it she shows each status on her face and says nothing.
"""

from __future__ import annotations

import argparse
import math
import re
import struct
import sys
import wave
from io import BytesIO
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "firmware" / "brain-core" / "main"
STATUS_C = MAIN / "sandy_status.c"
PACK = MAIN / "clips" / "status_clips.bin"

# Never spoken (sandy_say_rules.c, say_rules_wanted): OK is no news, BOOTING is every normal
# start, and VOICE_OFF means the speaker itself did not start.
SILENT = ("ok", "booting", "voice_off")

RATE = 16000
MAGIC = b"SCLP"
VERSION = 1
NAME_LEN = 16
HEAD = struct.Struct("<4sHHHH")
ENTRY = struct.Struct("<16sII")
CLIP_HEAD = struct.Struct("<hBB")

# The level every clip is brought to, so one is never much louder than the next.
TARGET_RMS_DBFS = -20.0
PEAK_DBFS = -1.0
# Lead and tail quieter than this are cut: TTS pads both ends.
SILENCE_DBFS = -45.0

_ROW = re.compile(
    r"\[SANDY_ST_\w+\]\s*=\s*\{\s*"
    r"\w+\s*,\s*\w+\s*,\s*"          # mood, led
    r'"[^"]*"\s*,\s*'                # banner
    r'"(?P<say>[^"]*)"\s*,\s*'       # the sentence
    r"\d+\s*,\s*"                    # rank
    r'"(?P<id>\w+)"',                # the heartbeat id
)


def status_lines(source: str | None = None) -> list[tuple[str, str]]:
    """Every (id, sentence) in the status table, in its order, the silent ones left out."""
    text = source if source is not None else STATUS_C.read_text(encoding="utf-8")
    rows = [(m["id"], m["say"]) for m in _ROW.finditer(text)]
    if len(rows) != len(re.findall(r"^\s*\[SANDY_ST_\w+\]\s*=", text, re.M)):
        raise SystemExit("sandy_status.c: a table row did not parse; fix _ROW before making clips")
    return [(i, s) for i, s in rows if i not in SILENT]


# ── Audio ────────────────────────────────────────────────────────────────────────

def read_wav(data: bytes) -> tuple[np.ndarray, int]:
    with wave.open(BytesIO(data), "rb") as w:
        if w.getsampwidth() != 2:
            raise ValueError("16-bit WAV only")
        raw = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float64)
        ch = w.getnchannels()
        if ch > 1:
            raw = raw.reshape(-1, ch).mean(axis=1)
        return raw, w.getframerate()


def resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    """Polyphase by zero-stuffing: up by L, a windowed-sinc low-pass, down by M."""
    if src == dst:
        return x.copy()
    g = math.gcd(src, dst)
    up, down = dst // g, src // g
    cutoff = 0.45 / max(up, down)       # of the upsampled rate, under both Nyquists
    taps = 64 * max(up, down) + 1
    n = np.arange(taps) - (taps - 1) / 2
    h = 2 * cutoff * np.sinc(2 * cutoff * n) * np.kaiser(taps, 8.0) * up
    stuffed = np.zeros(len(x) * up)
    stuffed[::up] = x
    y = np.convolve(stuffed, h, mode="same")
    return y[::down]


def level(x: np.ndarray) -> np.ndarray:
    """Cut the quiet ends, bring the speech to one loudness, keep the peaks under the top."""
    if not len(x):
        return x
    floor = 32768 * 10 ** (SILENCE_DBFS / 20)
    loud = np.flatnonzero(np.abs(x) > floor)
    if not len(loud):
        return np.zeros(0)
    pad = RATE // 20   # 50 ms either side, so a soft first consonant is not clipped off
    x = x[max(0, loud[0] - pad): loud[-1] + pad]
    rms = math.sqrt(float(np.mean(x * x))) or 1.0
    gain = 32768 * 10 ** (TARGET_RMS_DBFS / 20) / rms
    peak = float(np.max(np.abs(x))) * gain
    top = 32767 * 10 ** (PEAK_DBFS / 20)
    if peak > top:
        gain *= top / peak
    return x * gain


def to_pcm16(x: np.ndarray) -> np.ndarray:
    return np.clip(np.round(x), -32768, 32767).astype(np.int16)


# ── IMA ADPCM, the same tables as sandy_clips.c ──────────────────────────────────

STEP = (
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45,
    50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230,
    253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
    1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327,
    3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487,
    12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767,
)
INDEX_MOVE = (-1, -1, -1, -1, 2, 4, 6, 8) * 2


def _step_one(pred: int, index: int, nib: int) -> tuple[int, int]:
    """The decoder's step, shared by the encoder so the two can never drift apart."""
    step = STEP[index]
    diff = step >> 3
    if nib & 4:
        diff += step
    if nib & 2:
        diff += step >> 1
    if nib & 1:
        diff += step >> 2
    pred = max(-32768, min(32767, pred - diff if nib & 8 else pred + diff))
    return pred, max(0, min(88, index + INDEX_MOVE[nib]))


def adpcm_encode(pcm: np.ndarray) -> tuple[int, int, bytes]:
    """(first predictor, first step index, nibbles two to a byte, low first)."""
    samples = [int(v) for v in pcm]
    if len(samples) % 2:
        samples.append(samples[-1] if samples else 0)
    pred = samples[0] if samples else 0
    index = 0
    # Start the step near the first sample's slope, so the first syllable is not a ramp.
    if len(samples) > 1:
        d = abs(samples[1] - samples[0])
        while index < 88 and STEP[index] < d:
            index += 1
    start = (pred, index)
    out = bytearray()
    for a, b in zip(samples[0::2], samples[1::2], strict=True):
        byte = 0
        for shift, s in ((0, a), (4, b)):
            step = STEP[index]
            diff = s - pred
            nib = 8 if diff < 0 else 0
            diff = abs(diff)
            if diff >= step:
                nib |= 4
                diff -= step
            if diff >= step >> 1:
                nib |= 2
                diff -= step >> 1
            if diff >= step >> 2:
                nib |= 1
            pred, index = _step_one(pred, index, nib)
            byte |= nib << shift
        out.append(byte)
    return start[0], start[1], bytes(out)


def adpcm_decode(pred: int, index: int, data: bytes) -> np.ndarray:
    out = []
    for byte in data:
        for nib in (byte & 0x0F, byte >> 4):
            pred, index = _step_one(pred, index, nib)
            out.append(pred)
    return np.array(out, dtype=np.int16)


# ── The pack ─────────────────────────────────────────────────────────────────────

def build_pack(clips: dict[str, np.ndarray]) -> bytes:
    """clips: status id → 16 kHz int16 samples."""
    names = list(clips)
    body = bytearray()
    entries = []
    base = HEAD.size + ENTRY.size * len(names)
    for name in names:
        raw = name.encode("ascii")
        if not raw or len(raw) >= NAME_LEN:
            raise ValueError(f"status id {name!r} does not fit the pack's {NAME_LEN}-byte names")
        pred, index, data = adpcm_encode(clips[name])
        clip = CLIP_HEAD.pack(pred, index, 0) + data
        entries.append(ENTRY.pack(raw, base + len(body), len(clip)))
        body += clip
    return HEAD.pack(MAGIC, VERSION, len(names), RATE, 0) + b"".join(entries) + bytes(body)


def read_pack(pack: bytes) -> dict[str, tuple[int, int, bytes]]:
    magic, version, count, rate, _ = HEAD.unpack_from(pack)
    if magic != MAGIC or version != VERSION or rate != RATE:
        raise ValueError("not a status clip pack this firmware reads")
    out = {}
    for i in range(count):
        name, off, length = ENTRY.unpack_from(pack, HEAD.size + i * ENTRY.size)
        pred, index, _ = CLIP_HEAD.unpack_from(pack, off)
        out[name.rstrip(b"\0").decode("ascii")] = (pred, index, pack[off + CLIP_HEAD.size: off + length])
    return out


# ── Sources ──────────────────────────────────────────────────────────────────────

def from_gemini(lines: list[tuple[str, str]]) -> dict[str, tuple[np.ndarray, int]]:
    sys.path.insert(0, str(ROOT / "cloud"))
    from app.integrations.gemini_tts import synthesize_voice_with_gemini

    got = {}
    for sid, text in lines:
        wav = synthesize_voice_with_gemini(text, mood="calm")
        if not wav:
            raise SystemExit(f"{sid}: no audio from Gemini TTS (is GEMINI_API_KEY set?)")
        got[sid] = read_wav(wav)
        print(f"{sid}: {len(got[sid][0]) / got[sid][1]:.1f} s")
    return got


def from_wavs(lines: list[tuple[str, str]], folder: Path) -> dict[str, tuple[np.ndarray, int]]:
    missing = [sid for sid, _ in lines if not (folder / f"{sid}.wav").is_file()]
    if missing:
        raise SystemExit(f"no WAV for: {', '.join(missing)} (expected <id>.wav in {folder})")
    return {sid: read_wav((folder / f"{sid}.wav").read_bytes()) for sid, _ in lines}


# One long take of every line: cut it at the pauses between lines.
FRAME_S = 0.02
SPLIT_GAP_S = 0.8
# Quieter than this under the loud part of the take counts as a pause.
PAUSE_BELOW_DB = 30.0
# A piece's seconds per letter may be this far from the take's usual before it is refused.
LENGTH_SPREAD = (0.45, 2.2)


def _letters(text: str) -> int:
    return sum(ch.isalpha() for ch in text) or 1


def split_recording(x: np.ndarray, rate: int, lines: list[tuple[str, str]],
                    gap_s: float = SPLIT_GAP_S) -> dict[str, tuple[np.ndarray, int]]:
    """Cut one take into one piece per line, in order, at its pauses of at least gap_s."""
    hop = max(1, int(rate * FRAME_S))
    n = len(x) // hop
    if not n:
        raise SystemExit("the recording is empty")
    frames = x[: n * hop].reshape(n, hop)
    db = 20 * np.log10(np.sqrt(np.mean(frames * frames, axis=1)) / 32768 + 1e-9)
    floor = max(SILENCE_DBFS - 5, float(np.percentile(db, 95)) - PAUSE_BELOW_DB)
    loud = db > floor
    on = np.flatnonzero(loud)
    if not len(on):
        raise SystemExit("the recording is silent")
    # Every quiet run between the first and the last loud frame: (start frame, end frame).
    gaps, k = [], int(on[0])
    while k <= on[-1]:
        if loud[k]:
            k += 1
            continue
        j = k
        while not loud[j]:
            j += 1
        gaps.append((k, j))
        k = j
    cuts = [(a, b) for a, b in gaps if (b - a) * FRAME_S >= gap_s]
    if len(cuts) + 1 != len(lines):
        longest = sorted(((b - a) * FRAME_S for a, b in gaps), reverse=True)[: len(lines) + 2]
        raise SystemExit(
            f"expected {len(lines)} lines, found {len(cuts) + 1} with pauses of at least "
            f"{gap_s:g} s between them. The longest pauses are "
            f"{', '.join(f'{g:.2f}' for g in longest)} s: pick --gap between the "
            f"{len(lines) - 1}th and the {len(lines)}th of those, or record it again with "
            f"a longer pause between lines. Nothing was written."
        )
    pad = int(0.1 * rate)
    edges = [int(on[0])] + [e for a, b in cuts for e in (a, b)] + [int(on[-1]) + 1]
    pieces = []
    for (sid, text), (a, b) in zip(lines, zip(edges[::2], edges[1::2])):
        pieces.append((sid, text, x[max(0, a * hop - pad): min(len(x), b * hop + pad)],
                       (b - a) * FRAME_S))
    per_letter = np.median([secs / _letters(text) for _, text, _, secs in pieces])
    for i, (sid, text, _, secs) in enumerate(pieces, 1):
        r = secs / _letters(text) / per_letter
        if not LENGTH_SPREAD[0] <= r <= LENGTH_SPREAD[1]:
            raise SystemExit(
                f"piece {i} ({sid}) is {secs:.1f} s, too {'short' if r < 1 else 'long'} for "
                f"its line: the lines look out of order, or one is missing and another split "
                f"in two. Say them in the order `--list` prints. Nothing was written."
            )
    return {sid: (piece, rate) for sid, _, piece, _ in pieces}


def write_wav(path: Path, x: np.ndarray, rate: int) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(to_pcm16(x).tobytes())


def from_recording(lines: list[tuple[str, str]], path: Path, gap_s: float,
                   keep: Path | None) -> dict[str, tuple[np.ndarray, int]]:
    try:
        x, rate = read_wav(path.read_bytes())
    except (wave.Error, ValueError, EOFError) as e:
        raise SystemExit(
            f"{path}: not a 16-bit WAV ({e}). On a Mac: afconvert -f WAVE -d LEI16 IN OUT.wav"
        ) from e
    got = split_recording(x, rate, lines, gap_s)
    if keep:
        keep.mkdir(parents=True, exist_ok=True)
        for sid, (piece, r) in got.items():
            write_wav(keep / f"{sid}.wav", piece, r)
    for sid, (piece, r) in got.items():
        print(f"{sid}: {len(piece) / r:.1f} s")
    return got


def make(sources: dict[str, tuple[np.ndarray, int]]) -> bytes:
    clips = {sid: to_pcm16(level(resample(x, rate, RATE))) for sid, (x, rate) in sources.items()}
    return build_pack(clips)


def check(pack_path: Path) -> list[str]:
    """The spoken statuses with no clip in the pack."""
    have = read_pack(pack_path.read_bytes())
    return [sid for sid, _ in status_lines() if sid not in have]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--from-gemini", action="store_true")
    src.add_argument("--from-wavs", type=Path, metavar="DIR")
    src.add_argument("--from-recording", type=Path, metavar="WAV")
    src.add_argument("--check", action="store_true", help="name the statuses the pack has no clip for")
    src.add_argument("--list", action="store_true", help="print each status id and its sentence")
    ap.add_argument("--out", type=Path, default=PACK)
    ap.add_argument("--gap", type=float, default=SPLIT_GAP_S,
                    help="with --from-recording: the shortest pause between two lines, seconds")
    ap.add_argument("--keep", type=Path, metavar="DIR",
                    help="with --from-recording: also save each piece as DIR/<id>.wav")
    args = ap.parse_args(argv)

    lines = status_lines()
    if args.list:
        for sid, text in lines:
            print(f"{sid}\t{text}")
        return 0
    if args.check:
        if not args.out.is_file():
            print(f"no pack at {args.out}: she says nothing, the face shows each status")
            return 1
        missing = check(args.out)
        if missing:
            print(f"no clip for: {', '.join(missing)}")
            return 1
        print(f"every spoken status has a clip ({len(lines)})")
        return 0

    if args.from_gemini:
        sources = from_gemini(lines)
    elif args.from_recording:
        sources = from_recording(lines, args.from_recording, args.gap, args.keep)
    else:
        sources = from_wavs(lines, args.from_wavs)
    pack = make(sources)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_bytes(pack)
    print(f"wrote {args.out} ({len(pack) // 1024} KB, {len(sources)} clips)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
