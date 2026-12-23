"""A station's stream, opened by us and turned into her voice's own format (phase six, the radio).

Opened with a plain request, every hop checked (`web_page.check_url`, `_public`: no address
inside a network, no odd port) and every link refused that `radio_store.allowed_url` refuses
(YouTube, the paid services). A `.pls` or `.m3u` playlist is read for its first link; an HLS
one (`.m3u8`, `#EXT-X-`) is refused: no station of ours needs it.

Decoded with PyAV (its wheel carries ffmpeg) and resampled to what the robot plays: 24 kHz,
16-bit, mono, cut in `CHUNK_BYTES` (40 ms, the board's `SPK_CHUNK_BYTES`). The health check
(`radio_health`) decodes a real second with this same code, so a station the server cannot
decode is a failing one before it ever reaches a robot.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, Iterator, Optional
from urllib.parse import urljoin, urlsplit

import requests
import urllib3.exceptions

logger = logging.getLogger(__name__)

OUT_RATE = 24000
BYTES_PER_S = 2 * OUT_RATE
CHUNK_BYTES = 1920
CONNECT_S = 5
READ_S = 6
MAX_REDIRECTS = 5
MAX_PLAYLIST = 64_000
HEADERS = {"User-Agent": "SandyRadio/1.0", "Accept": "*/*"}
_PLAYLIST_TYPES = ("audio/x-scpls", "audio/scpls", "application/pls+xml", "audio/x-mpegurl",
                   "audio/mpegurl", "application/x-mpegurl", "application/vnd.apple.mpegurl")
_AUDIO_TYPES = ("application/ogg",)


# What a station's read can raise: the network's, the socket's, a bad byte.
READ_ERRORS = (requests.RequestException, urllib3.exceptions.HTTPError, OSError, ValueError)


class StreamError(Exception):
    """``code``: blocked, bad_url, private, unreachable, refused, hls, not_audio, decode, dead."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _checked(url: str) -> str:
    from app.features import radio_store
    from app.features.web_page import PageError, _public, check_url
    if not radio_store.allowed_url(url):
        raise StreamError("blocked")
    try:
        url = check_url(url)
        _public(urlsplit(url).hostname or "")
    except PageError as exc:
        raise StreamError("private" if exc.args and exc.args[0] == "private" else "bad_url") from None
    return url


def _kind(resp) -> str:
    return (resp.headers.get("content-type") or "").split(";")[0].strip().lower()


def _playlist_link(url: str, body: bytes) -> str:
    text = body.decode("utf-8", "replace")
    if "#EXT-X-" in text:
        raise StreamError("hls")
    for raw in text.splitlines():
        line = raw.strip()
        if line.lower().startswith("file") and "=" in line:
            line = line.split("=", 1)[1].strip()
        if line.startswith(("http://", "https://")):
            return line
        if line and not line.startswith(("#", "[")) and "=" not in line:
            return urljoin(url, line)
    raise StreamError("not_audio")


def _small_body(resp) -> bytes:
    """A playlist's text, what came of it within `READ_S`."""
    until, body = time.monotonic() + READ_S, b""
    while len(body) < MAX_PLAYLIST and time.monotonic() < until:
        got = resp.raw.read1(MAX_PLAYLIST - len(body), decode_content=True)
        if not got:
            break
        body += got
    return body


def open_stream(url: str, _depth: int = 0):
    """``(response, final url)``: the audio, its body not read yet. StreamError otherwise."""
    for _ in range(MAX_REDIRECTS + 1):
        url = _checked(url)
        if urlsplit(url).path.lower().endswith(".m3u8"):
            raise StreamError("hls")
        try:
            resp = requests.get(url, headers=HEADERS, timeout=(CONNECT_S, READ_S),
                                allow_redirects=False, stream=True)
        except requests.RequestException:
            raise StreamError("unreachable") from None
        if resp.is_redirect and resp.headers.get("location"):
            resp.close()
            url = urljoin(url, resp.headers["location"])
            continue
        if resp.status_code >= 400:
            resp.close()
            raise StreamError("refused")
        kind = _kind(resp)
        path = urlsplit(url).path.lower()
        if kind in _PLAYLIST_TYPES or path.endswith((".pls", ".m3u")):
            try:
                body = _small_body(resp)
            except READ_ERRORS:  # a playlist that would not come is a dead link
                raise StreamError("unreachable") from None
            finally:
                resp.close()
            if _depth >= 1:
                raise StreamError("not_audio")
            return open_stream(_playlist_link(url, body), _depth + 1)
        if not (kind.startswith("audio/") or kind in _AUDIO_TYPES):
            resp.close()
            raise StreamError("not_audio")
        return resp, url
    raise StreamError("unreachable")


class _Body:
    """The response body as the file PyAV reads (no seek: a live stream)."""

    def __init__(self, resp, stop: Optional[threading.Event] = None, until: float = float("inf")):
        self._raw = resp.raw
        self._stop = stop
        self._until = until        # on the monotonic clock: nothing more is read past it
        self.read_bytes = 0

    def read(self, n: int = 65536) -> bytes:
        """What has come, up to ``n``: never waits for all of it, or a slow station's first
        32 KB (four seconds at 64 kbit) would look like silence."""
        if (self._stop is not None and self._stop.is_set()) or time.monotonic() >= self._until:
            return b""
        data = self._raw.read1(min(int(n), 65536)) or b""
        self.read_bytes += len(data)
        return data


def pcm_chunks(source: Any, stop: Optional[threading.Event] = None,
               info: Optional[Dict[str, Any]] = None, until: float = float("inf")) -> Iterator[bytes]:
    """24 kHz 16-bit mono in `CHUNK_BYTES` pieces, from a response or any file with ``read``.
    ``info`` is filled with the codec and bitrate once known, and ``bytes_in``. StreamError
    ``decode`` when PyAV cannot read it; network errors come through as they are."""
    import av
    body = _Body(source, stop, until) if hasattr(source, "raw") else source
    try:
        container = av.open(body, mode="r", options={"probesize": "32768", "analyzeduration": "500000"})
    except av.error.FFmpegError:
        raise StreamError("decode") from None
    try:
        audio = next((s for s in container.streams if s.type == "audio"), None)
        if audio is None:
            raise StreamError("decode")
        if info is not None:
            info["codec"] = str(audio.codec_context.name or "")
            info["bitrate"] = int((audio.bit_rate or 0) // 1000)
        resampler = av.AudioResampler(format="s16", layout="mono", rate=OUT_RATE)
        buf = bytearray()
        for packet in container.demux(audio):
            if stop is not None and stop.is_set():
                return
            try:
                frames = packet.decode()
            except av.error.FFmpegError:
                continue   # one bad packet in a live stream is skipped, not the station
            for frame in frames:
                for out in resampler.resample(frame):
                    buf += bytes(out.planes[0])[: out.samples * 2]
            if info is not None and hasattr(body, "read_bytes"):
                info["bytes_in"] = body.read_bytes
            while len(buf) >= CHUNK_BYTES:
                yield bytes(buf[:CHUNK_BYTES])
                del buf[:CHUNK_BYTES]
    except av.error.FFmpegError:
        raise StreamError("decode") from None
    finally:
        container.close()


def probe(url: str, seconds: float = 1.0, within_s: float = 6.0) -> Dict[str, Any]:
    """Open ``url`` and decode ``seconds`` of real audio within ``within_s``:
    ``{ok, url_now, ms_first_audio, codec, bitrate}`` or ``{ok: False, error}``."""
    t0 = time.monotonic()
    try:
        resp, final = open_stream(url)
    except StreamError as exc:
        return {"ok": False, "error": exc.code}
    info: Dict[str, Any] = {}
    need = int(seconds * BYTES_PER_S)
    got, first = 0, None
    try:
        with resp:
            for chunk in pcm_chunks(resp, info=info, until=t0 + within_s):
                first = first if first is not None else time.monotonic()
                got += len(chunk)
                if got >= need or time.monotonic() - t0 > within_s:
                    break
    except StreamError as exc:
        return {"ok": False, "error": exc.code}
    except READ_ERRORS as exc:  # a read that failed is a station that did not play
        logger.info("[radio] probe of a station failed: %s", type(exc).__name__)
        return {"ok": False, "error": "dead"}
    if got < need or first is None:
        return {"ok": False, "error": "dead"}
    return {"ok": True, "url_now": final, "ms_first_audio": int((first - t0) * 1000),
            "codec": info.get("codec", ""), "bitrate": info.get("bitrate", 0)}
