"""She says her status out loud, from clips inside the app image (§4.2).

The decoder, the pack reader and the speaking rules are pure C, so these tests compile the
firmware's own files with the host's C compiler and call them, instead of reading the source
for a pattern. The script that makes the clips is the encoder's other half: a pack it writes
from WAVs is read back by the C reader, sample for sample.
"""

from __future__ import annotations

import ctypes
import math
import re
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

from firmware_source import face_source, voice_source

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "firmware" / "brain-core" / "main"
sys.path.insert(0, str(ROOT / "scripts"))

import make_status_clips as mk  # noqa: E402

CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


def _src(name: str) -> str:
    return (MAIN / name).read_text(encoding="utf-8")


def _fn(src: str, sig: str) -> str:
    start = src.index(sig)
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[i:j + 1]
    raise AssertionError(f"unbalanced braces after {sig}")


def _status_enum() -> dict[str, int]:
    body = _src("include/sandy_status.h")
    body = body[body.index("typedef enum {"):body.index("} sandy_status_t;")]
    names = re.findall(r"^\s*(SANDY_ST_\w+)", body, re.M)
    return {n: i for i, n in enumerate(names)}


ST = _status_enum()


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    if not CC:
        pytest.skip("no C compiler on this machine")
    out = tmp_path_factory.mktemp("clips") / "libclips.so"
    subprocess.run(
        [CC, "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
         "-I", str(MAIN / "include"),
         str(MAIN / "sandy_clips.c"), str(MAIN / "sandy_say_rules.c"), "-o", str(out)],
        check=True, capture_output=True, text=True,
    )
    lib = ctypes.CDLL(str(out))
    lib.clip_open.restype = ctypes.c_bool
    lib.clip_open.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_void_p]
    lib.clip_next.restype = ctypes.c_int
    lib.clip_next.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int16), ctypes.c_int]
    lib.say_rules_wanted.restype = ctypes.c_bool
    lib.say_rules_wanted.argtypes = [ctypes.c_int]
    lib.say_rules_speaker_free.restype = ctypes.c_bool
    lib.say_rules_speaker_free.argtypes = [ctypes.c_bool] * 5
    lib.say_rules_may_say.restype = ctypes.c_bool
    lib.say_rules_may_say.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int64, ctypes.c_int64]
    lib.say_rules_said.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int64]
    return lib


def _define(name: str) -> int:
    m = re.search(rf"#define {name}\s+\(?([\d\s\*]+)\)?", _src("include/config.h"))
    assert m, f"{name} missing from config.h"
    return int(eval(m.group(1)))  # noqa: S307 (digits and * only, matched above)


def _play(lib, pack: bytes, name: str) -> np.ndarray | None:
    player = ctypes.create_string_buffer(64)   # larger than clip_player_t on any host
    if not lib.clip_open(pack, len(pack), name.encode(), player):
        return None
    out = []
    buf = (ctypes.c_int16 * 960)()
    while True:
        n = lib.clip_next(player, buf, 960)
        if n == 0:
            return np.array(out, dtype=np.int16)
        assert n % 3 == 0 and n <= 960
        out.extend(buf[:n])


def _tone(hz: float, seconds: float, rate: int, amp: float = 8000) -> np.ndarray:
    t = np.arange(int(seconds * rate)) / rate
    return amp * np.sin(2 * math.pi * hz * t)


# ── The decoder and the player ────────────────────────────────────────────────────

def test_the_c_decoder_plays_back_exactly_what_the_script_encoded(lib):
    pcm = mk.to_pcm16(_tone(440, 0.5, 16000) + _tone(1900, 0.5, 16000, 3000))
    pack = mk.build_pack({"no_wifi": pcm})
    pred, index, data = mk.read_pack(pack)["no_wifi"]
    want16 = mk.adpcm_decode(pred, index, data)

    got24 = _play(lib, pack, "no_wifi")
    assert got24 is not None
    # Three samples at 24 kHz for every two at 16 kHz, nothing more.
    assert len(got24) == len(want16) * 3 // 2
    # The middle of each triple is the 16 kHz sample's own step; the third sits between.
    x0, x1 = want16[0::2].astype(int), want16[1::2].astype(int)
    prev = np.concatenate(([pred], x1[:-1]))
    assert np.array_equal(got24[0::3], prev)
    assert np.array_equal(got24[1::3], ((prev + 2 * x0) / 3).astype(int))
    assert np.array_equal(got24[2::3], ((2 * x0 + x1) / 3).astype(int))


def test_adpcm_keeps_speech_clear(lib):
    pcm = mk.to_pcm16(_tone(300, 0.4, 16000) + _tone(2500, 0.4, 16000, 2000))
    pred, index, data = mk.adpcm_encode(pcm)
    back = mk.adpcm_decode(pred, index, data).astype(float)
    err = back - pcm.astype(float)
    snr = 10 * math.log10(float(np.mean(pcm.astype(float) ** 2)) / float(np.mean(err ** 2)))
    assert snr > 20, f"ADPCM round trip at {snr:.1f} dB"
    # Four bits a sample: a quarter of 16-bit PCM.
    assert len(data) == len(pcm) // 2


def test_a_tone_keeps_its_pitch_at_the_speakers_rate(lib):
    pack = mk.build_pack({"no_server": mk.to_pcm16(_tone(1000, 1.0, 16000))})
    out = _play(lib, pack, "no_server").astype(float)
    spectrum = np.abs(np.fft.rfft(out * np.hanning(len(out))))
    peak_hz = np.argmax(spectrum) * 24000 / len(out)
    assert abs(peak_hz - 1000) < 5


# ── The pack reader ──────────────────────────────────────────────────────────────

def test_a_clip_is_found_by_its_whole_name_only(lib):
    pack = mk.build_pack({
        "link_stall": mk.to_pcm16(_tone(500, 0.1, 16000)),
        "link_dropped": mk.to_pcm16(_tone(700, 0.2, 16000)),
    })
    assert _play(lib, pack, "link_dropped") is not None
    assert len(_play(lib, pack, "link_dropped")) > len(_play(lib, pack, "link_stall"))
    assert _play(lib, pack, "link") is None
    assert _play(lib, pack, "no_wifi") is None


def test_a_missing_or_damaged_pack_says_nothing_and_never_reads_past_its_end(lib):
    good = mk.build_pack({"no_wifi": mk.to_pcm16(_tone(500, 0.1, 16000))})
    player = ctypes.create_string_buffer(64)
    assert not lib.clip_open(None, 0, b"no_wifi", player)
    assert not lib.clip_open(b"", 0, b"no_wifi", player)

    bad_magic = b"XCLP" + good[4:]
    bad_version = good[:4] + struct.pack("<H", 2) + good[6:]
    bad_rate = good[:8] + struct.pack("<H", 24000) + good[10:]
    many = good[:6] + struct.pack("<H", 999) + good[8:]
    truncated = good[:-10]
    off_past = bytearray(good)
    struct.pack_into("<I", off_past, mk.HEAD.size + mk.NAME_LEN, len(good) + 1)
    bad_index = bytearray(good)
    first = struct.unpack_from("<I", good, mk.HEAD.size + mk.NAME_LEN)[0]
    bad_index[first + 2] = 89
    for pack in (bad_magic, bad_version, bad_rate, many, truncated, bytes(off_past), bytes(bad_index)):
        assert not lib.clip_open(pack, len(pack), b"no_wifi", player)
    assert lib.clip_open(good, len(good), b"no_wifi", player)


# ── When she speaks ──────────────────────────────────────────────────────────────

def test_she_never_says_ok_booting_or_that_her_voice_is_off(lib):
    silent = {"SANDY_ST_OK", "SANDY_ST_BOOTING", "SANDY_ST_VOICE_OFF"}
    for name, v in ST.items():
        if name == "SANDY_ST_COUNT":
            assert not lib.say_rules_wanted(v)
            continue
        assert lib.say_rules_wanted(v) == (name not in silent), name
    # The script makes no clip for what is never said.
    assert set(mk.SILENT) == {"ok", "booting", "voice_off"}


def test_a_status_is_said_once_it_settles_and_not_again_within_the_gap(lib):
    settle, gap = _define("STATUS_SAY_SETTLE_MS"), _define("STATUS_SAY_GAP_MS")
    assert 500 <= settle <= 5000 and gap >= 60_000
    rules = ctypes.create_string_buffer(1024)
    no_wifi = ST["SANDY_ST_NO_WIFI"]
    shown = 10_000
    # A link that flaps says nothing.
    assert not lib.say_rules_may_say(rules, no_wifi, shown, shown + settle - 1)
    assert lib.say_rules_may_say(rules, no_wifi, shown, shown + settle)
    lib.say_rules_said(rules, no_wifi, shown + settle)
    # Shown again a minute later: not said again until the gap has passed.
    again = shown + 60_000
    assert not lib.say_rules_may_say(rules, no_wifi, again, again + settle)
    assert lib.say_rules_may_say(rules, no_wifi, again, shown + settle + gap)
    # Another status has its own count.
    assert lib.say_rules_may_say(rules, ST["SANDY_ST_NO_SERVER"], again, again + settle)
    assert not lib.say_rules_may_say(rules, ST["SANDY_ST_OK"], 0, 10 ** 9)


def test_she_never_speaks_over_a_call_her_reply_or_the_radio(lib):
    assert lib.say_rules_speaker_free(False, False, False, False, False)
    for i in range(5):
        busy = [False] * 5
        busy[i] = True
        assert not lib.say_rules_speaker_free(*busy)


# ── The firmware is wired to them ────────────────────────────────────────────────

def test_a_change_of_the_shown_status_asks_her_to_say_it():
    show = _fn(_src("sandy_status.c"), "static void show(")
    assert "voice_say_status();" in show
    assert '#include "config.h"' in _src("sandy_status.c"), "ENABLE_VOICE would read as 0"


def test_the_speaker_says_a_line_only_where_silence_would_go():
    voice = voice_source()
    spk = _fn(voice, "void spk_task(")
    assert "if (!say_chunk(&spk_fails)) spk_quiet(&spk_fails);" in spk
    say = _fn(voice, "static bool say_chunk(")
    free = say.index("say_rules_speaker_free(")
    assert "s_session_active, wake, s_playing" in say[free:] and "wake = s_wake_req;" in say
    assert "s_radio_active" in say and "spk_apply(" in say
    # The status shown when it is said, not the one that asked.
    assert say.index("status_get()") < say.index("say_rules_may_say(")
    assert "STATUS_SAY_SETTLE_MS" in say


def test_the_build_works_without_a_pack_and_embeds_one_when_it_is_there():
    cmake = _src("CMakeLists.txt")
    for f in ("sandy_clips.c", "sandy_say_rules.c"):
        assert f'"{f}"' in cmake
    assert "if(status_clips_size GREATER 0)" in cmake
    assert "SANDY_STATUS_CLIPS=1" in cmake
    voice = voice_source()
    assert "#define SANDY_STATUS_CLIPS 0" in voice
    assert "_binary_status_clips_bin_start" in voice


# ── The script ───────────────────────────────────────────────────────────────────

def test_the_script_reads_every_spoken_line_and_every_id_fits_a_pack_name():
    lines = mk.status_lines()
    table = len(re.findall(r"^\s*\[SANDY_ST_\w+\]\s*=", _src("sandy_status.c"), re.M))
    assert len(lines) == table - len(mk.SILENT) == len(ST) - 1 - len(mk.SILENT)
    for sid, text in lines:
        assert 0 < len(sid.encode()) < mk.NAME_LEN
        assert text.strip(), f"{sid} has no sentence"


def test_a_pack_made_from_wavs_has_a_clip_for_every_spoken_status(lib, tmp_path):
    wavs = tmp_path / "wavs"
    wavs.mkdir()
    lines = mk.status_lines()
    for k, (sid, _) in enumerate(lines):
        x = mk.to_pcm16(np.concatenate([np.zeros(2400), _tone(300 + 40 * k, 0.6, 24000), np.zeros(2400)]))
        with wave.open(str(wavs / f"{sid}.wav"), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(24000)
            w.writeframes(x.tobytes())
    out = tmp_path / "status_clips.bin"
    assert mk.main(["--from-wavs", str(wavs), "--out", str(out)]) == 0
    assert mk.check(out) == []
    pack = out.read_bytes()
    for sid, _ in lines:
        played = _play(lib, pack, sid)
        assert played is not None, sid
        # The quiet ends are cut: about 0.6 s of tone plus two 50 ms margins, at 24 kHz.
        assert 0.6 * 24000 <= len(played) <= 0.75 * 24000, sid
    # Twenty-one 0.6 s clips at 8 KB a second.
    assert len(pack) < 21 * 0.75 * 8000 + 2048


def test_the_check_names_a_status_with_no_clip(tmp_path):
    out = tmp_path / "status_clips.bin"
    out.write_bytes(mk.build_pack({"no_wifi": mk.to_pcm16(_tone(500, 0.1, 16000))}))
    missing = mk.check(out)
    assert "no_server" in missing and "no_wifi" not in missing


def _recording(tmp_path, lines, gap=1.5, rate=24000, name="all.wav"):
    """One long take: a burst per line, as long as its words, each with a short pause inside
    (her two sentences), and `gap` seconds of quiet between lines."""
    parts = [np.zeros(int(0.4 * rate))]
    for k, (_, text) in enumerate(lines):
        secs = 0.08 * len(text)
        half = _tone(250 + 30 * k, secs / 2, rate) * 6000
        parts += [half, np.zeros(int(0.35 * rate)), half, np.zeros(int(gap * rate))]
    path = tmp_path / name
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(mk.to_pcm16(np.concatenate(parts)).tobytes())
    return path


def test_one_long_recording_is_cut_into_one_clip_per_line_in_order(lib, tmp_path):
    lines = mk.status_lines()
    rec = _recording(tmp_path, lines)
    keep = tmp_path / "pieces"
    out = tmp_path / "status_clips.bin"
    assert mk.main(["--from-recording", str(rec), "--keep", str(keep), "--out", str(out)]) == 0
    assert mk.check(out) == []
    pack = out.read_bytes()
    for sid, text in lines:
        assert (keep / f"{sid}.wav").is_file(), sid
        played = _play(lib, pack, sid)
        # Both halves and the pause inside stay in one clip.
        want = 0.08 * len(text) + 0.35
        assert want * 0.9 * 24000 <= len(played) <= (want + 0.2) * 24000, sid


def test_a_recording_with_a_line_missing_is_refused_and_writes_nothing(tmp_path):
    lines = mk.status_lines()
    rec = _recording(tmp_path, lines[:-1])
    out = tmp_path / "status_clips.bin"
    with pytest.raises(SystemExit) as e:
        mk.main(["--from-recording", str(rec), "--out", str(out)])
    assert "21" in str(e.value) and "20" in str(e.value)
    assert not out.exists()


def test_a_recording_with_lines_out_of_order_is_refused(tmp_path):
    lines = mk.status_lines()
    # The shortest line said where a long one belongs, and the long one where it was.
    short = min(range(len(lines)), key=lambda i: len(lines[i][1]))
    long_ = max(range(len(lines)), key=lambda i: len(lines[i][1]))
    swapped = list(lines)
    swapped[short], swapped[long_] = swapped[long_], swapped[short]
    rec = _recording(tmp_path, swapped)
    with pytest.raises(SystemExit) as e:
        mk.main(["--from-recording", str(rec), "--out", str(tmp_path / "p.bin")])
    assert "order" in str(e.value)


def test_every_status_banner_fits_the_screens_buffer():
    """The face copies a banner into a fixed buffer and cuts what does not fit: at 24 bytes,
    UPDATING - DO NOT UNPLUG came out as UNPLU (8379fd60)."""
    room = int(re.search(r"static char\s+s_banner_text\[(\d+)\]", face_source()).group(1))
    banners = re.findall(r'\[SANDY_ST_\w+\] = \{\s*\w+, \w+, "([^"]*)"', _src("sandy_status.c"))
    assert len(banners) == len(ST) - 1, banners             # every status but SANDY_ST_COUNT
    assert "UPDATING - DO NOT UNPLUG" in banners
    too_long = [b for b in banners if len(b.encode()) + 1 > room]
    assert not too_long, f"over the {room} bytes of s_banner_text: {too_long}"
