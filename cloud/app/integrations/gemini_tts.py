"""Gemini TTS (voice Aoede, style from mood) → mono WAV at the rate Gemini made it (24 kHz).

A piece Google refused for its rate limit (429) is asked once more after `RETRY_WAIT_S`; both
tries share `TOTAL_S`, the whole call's time, its answer read in it too (`http_read.whole_time_http`).
Nobody's text waits for it: the chat's reply is out before her voice is made.
"""

import base64
import os
import re
import time
import wave
from io import BytesIO
from typing import Optional

from app.config import GEMINI_TTS_VOICE
from app.utils import http_read
from app.utils.circuit_breaker import CircuitBreaker, CircuitOpenError
import logging

logger = logging.getLogger(__name__)

_cb = CircuitBreaker(name="gemini_tts", failure_threshold=3, recovery_timeout=120.0)

_GEMINI_TTS_MODEL = os.getenv("GEMINI_TTS_MODEL", "gemini-3.1-flash-tts-preview")

# Gemini rejects deadlines under 10s with a 400.
_GEMINI_TTS_MIN_TIMEOUT_MS = 10000
_GEMINI_TTS_TIMEOUT_MS = max(
    int(os.getenv("GEMINI_TTS_TIMEOUT_MS", "12000")), _GEMINI_TTS_MIN_TIMEOUT_MS
)
# One piece, both tries and the wait between them, ends in this (under a route's 25 s).
TOTAL_S = 24.0
RETRY_WAIT_S = 1.5

_genai_client = None
_genai_client_key: Optional[str] = None


def _get_genai_client(api_key: str):
    global _genai_client, _genai_client_key
    if _genai_client is None or _genai_client_key != api_key:
        from google import genai

        from google.genai import types

        _genai_client = genai.Client(api_key=api_key, http_options=types.HttpOptions(
            httpx_client=http_read.whole_time_http()))
        _genai_client_key = api_key
        logger.info("[Gemini TTS] client initialised")
    return _genai_client

# Gemini's speech is 24 kHz 16-bit PCM; the part's mime type says so (`rate=`), and that
# is what the WAV must be labelled with, or it plays slow and low.
_DEFAULT_RATE = 24000
_RATE_RE = re.compile(r"rate=(\d+)")
_CHANNELS = 1
_SAMPLE_WIDTH = 2  # 16-bit / LINEAR16

_DEFAULT_BASE = os.getenv("SANDY_TTS_STYLE_BASE", "Speak natural Palestinian Arabic dialect. ")

# كل مود قابل للتخصيص عبر SANDY_TTS_STYLE_<MOOD>.
_MOOD_INSTRUCTIONS: dict = {
    "neutral": os.getenv("SANDY_TTS_STYLE_NEUTRAL") or (_DEFAULT_BASE + "Neutral mood."),
    "calm": os.getenv("SANDY_TTS_STYLE_CALM") or (_DEFAULT_BASE + "Calm mood."),
    "happy": os.getenv("SANDY_TTS_STYLE_HAPPY") or (_DEFAULT_BASE + "Happy mood."),
    "playful": os.getenv("SANDY_TTS_STYLE_PLAYFUL") or (_DEFAULT_BASE + "Playful mood."),
    "excited": os.getenv("SANDY_TTS_STYLE_EXCITED") or (_DEFAULT_BASE + "Excited mood."),
    "sad": os.getenv("SANDY_TTS_STYLE_SAD") or (_DEFAULT_BASE + "Sad mood."),
    "stressed": os.getenv("SANDY_TTS_STYLE_STRESSED") or (_DEFAULT_BASE + "Stressed mood."),
    "angry": os.getenv("SANDY_TTS_STYLE_ANGRY") or (_DEFAULT_BASE + "Angry mood."),
    "frustrated": os.getenv("SANDY_TTS_STYLE_FRUSTRATED") or (_DEFAULT_BASE + "Frustrated mood."),
    "empathetic": os.getenv("SANDY_TTS_STYLE_EMPATHETIC") or (_DEFAULT_BASE + "Empathetic mood."),
}


def _rate_of(mime: str) -> int:
    m = _RATE_RE.search(mime or "")
    return int(m.group(1)) if m else _DEFAULT_RATE


def _pcm_to_wav(pcm_bytes: bytes, rate: int) -> bytes:
    buf = BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(_CHANNELS)
        wf.setsampwidth(_SAMPLE_WIDTH)
        wf.setframerate(rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _rate_limited(exc: Exception) -> bool:
    return getattr(exc, "code", None) == 429


def _do_synthesize(text: str, mood: str, api_key: str) -> Optional[bytes]:
    """The piece, asked once more after a 429 when the time left still takes a try."""
    until = time.monotonic() + TOTAL_S
    try:
        return _ask(text, mood, api_key, _GEMINI_TTS_TIMEOUT_MS)
    except Exception as exc:  # noqa: BLE001  the breaker reads it
        if not _rate_limited(exc):
            raise
        left_ms = (until - time.monotonic() - RETRY_WAIT_S) * 1000
        if left_ms < _GEMINI_TTS_MIN_TIMEOUT_MS:
            raise
        logger.info("[Gemini TTS] rate limited, one more try in %.1f s", RETRY_WAIT_S)
        time.sleep(RETRY_WAIT_S)
        return _ask(text, mood, api_key, int(min(_GEMINI_TTS_TIMEOUT_MS, left_ms)))


def _ask(text: str, mood: str, api_key: str, timeout_ms: int) -> Optional[bytes]:
    from google.genai import types

    style = _MOOD_INSTRUCTIONS.get(mood) or _MOOD_INSTRUCTIONS["neutral"]
    client = _get_genai_client(api_key)

    # TTS models don't support system_instruction.
    styled_text = f"{style}\n\n{text}"

    response = client.models.generate_content(
        model=_GEMINI_TTS_MODEL,
        contents=styled_text,
        config=types.GenerateContentConfig(
            http_options=types.HttpOptions(timeout=timeout_ms),
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=GEMINI_TTS_VOICE,
                    )
                ),
            ),
        ),
    )

    used = getattr(response, "usage_metadata", None)
    if used is not None:
        from app.features import trace_store
        trace_store.note_model_call("gemini", _GEMINI_TTS_MODEL,
                                    tokens_in=getattr(used, "prompt_token_count", 0) or 0,
                                    tokens_out=(getattr(used, "candidates_token_count", 0) or 0)
                                    + (getattr(used, "thoughts_token_count", 0) or 0))

    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return None
    content = getattr(candidates[0], "content", None)
    parts = getattr(content, "parts", None) or []
    if not parts:
        return None
    inline = getattr(parts[0], "inline_data", None)
    raw = getattr(inline, "data", None) if inline else None
    if not raw:
        return None
    if isinstance(raw, str):
        raw = base64.b64decode(raw)

    return _pcm_to_wav(raw, _rate_of(str(getattr(inline, "mime_type", "") or "")))


# Emoji belong in the chat bubble, not in the voice reading it.
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+")


def synthesize_voice_with_gemini(
    text: str,
    mood: str = "neutral",
    api_key: str = "",
) -> Optional[bytes]:
    """WAV bytes or None on failure."""
    text = _EMOJI.sub("", text or "").strip()
    if not text:
        return None

    _api_key = api_key or os.getenv("GEMINI_API_KEY", "")
    if not _api_key:
        logger.info("[Gemini TTS] no API key configured")
        return None

    try:
        result = _cb.call(_do_synthesize, text, mood, _api_key)
        if result:
            logger.info(f"[Gemini TTS] {len(result)} bytes, mood={mood}")
        return result
    except CircuitOpenError:
        logger.info("[Gemini TTS] circuit open, skipping to fallback")
        return None
    except Exception as e:
        logger.info(f"[Gemini TTS] {e}")
        return None
