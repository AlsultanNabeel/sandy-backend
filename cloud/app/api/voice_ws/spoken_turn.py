"""The turn under way on a call: his words and hers as they are written down, the language of them,
and a note to the live model about them."""

from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List

from app.api.voice_ws import speech_lang
from app.api.voice_ws._config import logger
from app.brain import lang

# How long a session tool waits for his words' transcript, which may come after the tool call.
_WORDS_WAIT_S = 1.5


class _Turn:
    """The turn under way: what is written of his words and of hers, and what they call for."""

    def __init__(self, session, live_state: Dict[str, Any], heard: List[str]):
        self.session, self.live_state = session, live_state
        self.user_buf: List[str] = []
        self.sandy_buf: List[str] = []
        self.heard = heard

    def spoken_in(self, heard: str) -> str:
        """The turn's language: what was heard of it, else the last turn's, else the user's.
        What was heard as a third language is no language he speaks (`speech_lang`)."""
        fallback = (self.live_state or {}).get("lang")
        if speech_lang.is_foreign(heard):
            return fallback or lang.AR
        return lang.of(heard, fallback=fallback)

    async def tell(self, text: str, reply: bool, what: str) -> bool:
        """A note to the live model: answered at once when `reply`, else kept for her next
        turn (no reply of its own, no model call). Whether it was sent."""
        from google.genai import types

        try:
            await self.session.send_client_content(
                turns=[types.Content(role="user", parts=[types.Part(text=text)])],
                turn_complete=reply)
        except Exception as exc:  # noqa: BLE001 — external call edge (Gemini)
            logger.warning("[voice_ws] %s not sent: %s", what, exc)
            return False
        return True

    def in_turn_language(self, key: str) -> str:
        with lang.using(self.spoken_in("".join(self.user_buf))):
            return lang.say(key)

    async def his_words(self) -> str:
        """His words of the turn she is answering. Their transcript may come a moment after the
        live model's call: waited for, `_WORDS_WAIT_S` at most."""
        deadline = time.monotonic() + _WORDS_WAIT_S
        while True:
            said = " ".join([*self.heard, "".join(self.user_buf)]).strip()
            if said or time.monotonic() >= deadline:
                return said
            await asyncio.sleep(0.1)
