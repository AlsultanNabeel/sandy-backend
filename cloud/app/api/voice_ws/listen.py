"""Listening mode (phase eight): inside a call, on his word, she listens in silence and writes
down what is said until he is done.

**No audio reaches Gemini Live while she listens.** Our own detector (`turn_detector._device_to_live`)
still cuts the speech into sentences, but a sentence goes here (`Listening.utterance`), not
to the live model: no `activity_start`, no audio, no `activity_end`, no text. So not replying
is guaranteed by the code, not asked of the model. Sentences are sent in batches to a plain
Gemini model for a verbatim transcript (`integrations/gemini_stt`): a batch goes at
`CHUNK_S` seconds of speech or `FLUSH_GAP_S` after the last sentence, at most `PARALLEL`
at a time per call, each tried twice, a batch that fails both times written as
`listen_segment_lost`. Each batch's lines are kept at once (`listen_store.append`), so a
dropped call or a restart loses nothing written. The audio is never kept.

The states (`phase`): `arming` (she was asked, her one word is still to come), `listening`,
`asking_more` (two hours: she asks whether to go on), `asked` (over, she asks what to keep).
Talking is no `Listening` on the call, or one past listening.
Leaving it is the last sentence of a batch being an exit phrase (`is_exit`), the board's wake
word or the app's button (`{"type":"listen_end"}`), the window's end, the day's cap, or ten
minutes with nothing said (`IDLE_S`: a cue, the note kept, the call closed, `listen_idle`).

One trace row per session (`thread_id="listen"`, `routed_by="listen"`): each transcription as
a model call, its counts in the log; not a word of what was said.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from pymongo.errors import PyMongoError

from app.api.voice_ws import noise
from app.brain import lang

logger = logging.getLogger(__name__)

ARMING, LISTENING, ASKING_MORE, ASKED = "arming", "listening", "asking_more", "asked"

# Speech in one transcription request, and the quiet after the last sentence that sends it.
CHUNK_S = 30.0
FLUSH_GAP_S = 2.0
# Transcriptions running at once for one call; tries for each batch.
PARALLEL = 2
TRIES = 2
# How long, at most, leaving waits for the last batches.
DRAIN_S = 20.0
# Writes tried at the end for lines the database refused before.
KEEP_TRIES = 4
# Her one word after `listen_start`: if no reply ever finishes, listening starts anyway.
ARM_MAX_S = 10.0
# The window, and the quiet that ends it with the note kept.
MAX_S = float(os.getenv("SANDY_LISTEN_MAX_MIN", "120")) * 60
IDLE_S = float(os.getenv("SANDY_LISTEN_IDLE_MIN", "10")) * 60
# Between the cue and closing the call, so the cue is heard.
CUE_S = 2.0

# What ends it, said alone, normalised (`noise._norm`); «ساندي»/«Sandy» may come first.
_EXITS = (
    "خلصت", "خلصنا", "خلصنا يا ساندي", "خلصت يا ساندي", "ساندي خلصنا", "ساندي خلصت",
    "i'm done", "im done", "i am done", "we're done", "were done", "we are done",
    "done listening", "you can stop listening", "stop listening", "وقفي الاستماع",
    "وقفي استماع", "بس هيك", "هيك خلصنا", "that's it", "that's all", "that is all",
)
_NAMES = ("ساندي", "يا ساندي", "sandy", "hey sandy")
# A sentence of these words only, one of them a done word, ends it too: said again, with «خلاص»,
# «تمام», «يلا», «شكراً» around it («خلصت خلصت», «طيب خلصنا يا ساندي», «okay, I'm done, thanks»).
# «خلاص» alone does not («خلاص ماشي» is talk), nor «خلص», the same word as it is mostly written;
# said with her name it does («خلص يا ساندي»). Nor does a sentence with any other word.
_DONE_WORDS = ("خلصت", "خلصنا", "انتهيت", "انتهينا", "done", "finished")
_FILLER_WORDS = ("خلاص", "خلص", "ساندي", "يا", "هيك", "بس", "طيب", "تمام", "اوكي", "اوك", "يلا", "هلق", "شكرا", "ok",
                 "okay", "alright", "so", "now", "thanks", "im", "i", "am", "were",
                 "we", "are", "all", "sandy", "hey")


def _norm(text: str) -> str:
    # The apostrophe of «I'm» goes with the rest of the punctuation.
    return noise._norm(re.sub(r"[’']", "", text or ""))


_EXIT_SET = frozenset(_norm(p) for p in _EXITS)
_DONE_SET = frozenset(_norm(w) for w in _DONE_WORDS)
_KHALAS = _norm("خلص")
_HER = frozenset({_norm("ساندي"), "sandy"})
_ALL_WORDS = _DONE_SET | frozenset(_norm(w) for w in _FILLER_WORDS)


def is_exit(text: str) -> bool:
    """The whole sentence is one of the exit phrases, alone or after her name. «خلصت الشغل
    امبارح» is not: precision over recall, the wake word and the button are there too."""
    t = _norm(text)
    if t in _EXIT_SET:
        return True
    for name in sorted((_norm(n) for n in _NAMES), key=len, reverse=True):
        if t.startswith(name + " ") and t[len(name) + 1:] in _EXIT_SET:
            return True
    words = t.split()
    if words and all(w in _ALL_WORDS for w in words):
        if any(w in _DONE_SET for w in words) or (_KHALAS in words and _HER & set(words)):
            return True
    return any(t == " ".join([p] * k) for p in _EXIT_SET for k in (2, 3))


def last_said(lines: List[str]) -> str:
    """The batch's last line with words: an empty line (a piece with no clear speech, a noise
    phrase taken out) after his «خلصت» is not what he said last."""
    said = [x for x in lines if x.strip()]
    return said[-1] if said else ""


# What asks her to listen in silence, in his words (`asks_to_listen`): a part of a word, normalised.
_LISTEN_WORDS = ("سمع", "ساكت", "سكت", "سكوت", "ترد", "تجاوب", "اكتب", "دون", "سجل", "ملاحظ",
                 "listen", "quiet", "silent", "reply", "answer", "write", "note", "transcri",
                 "record")
# «Go on» to her question after two hours (`continue`).
_GO_ON_WORDS = ("كمل", "اه", "ايوه", "ايوا", "اكيد", "نعم", "يس", "تابع", "yes", "yeah", "sure",
                "go on", "keep", "continue", "carry on")


def asks_to_listen(said: str, go_on: bool = False) -> bool:
    """His words ask for listening mode (or, `go_on`, to keep at it). The live model once called
    `listen_start` for a task he asked for, and again on its own after he tapped «done», so
    it went silent and kept starting over (10 Dec 2026): the call's tool runs only on this."""
    t = _norm(said)
    if not t:
        return False
    words = _LISTEN_WORDS + (_GO_ON_WORDS if go_on else ())
    return any(_norm(w) in t for w in words)


class Listening:
    """One listening session of a call: its batches, its clock and how it ends."""

    def __init__(self, user_id: str, listen_id: str, language: str, *, now: float,
                 allowed_s: float = MAX_S):
        from app.features import trace_store
        self.user_id, self.listen_id, self.language = user_id, listen_id, language
        self.phase = ARMING
        self.armed_at = now
        self.started_at = now
        self.heard_at = now
        self.window_until = now + MAX_S
        self.allowed_s = allowed_s
        self.capped = False
        self.exit_by = ""
        # (why, whether to ask to go on, the window's seconds) from the moment the window closes
        # until he is asked what to keep: a connection lost in between is finished by the next.
        self.leaving: Optional[Tuple[str, bool, float]] = None
        self.batch: List[bytes] = []
        self.batch_s = 0.0
        self.last_utter_at = 0.0
        self.n = 0
        self.failed = 0
        self.heard_any = False
        self.listened_s = 0.0
        self._sem: Optional[asyncio.Semaphore] = None
        self._tasks: Set[asyncio.Task] = set()
        # The batches whose turn to be transcribed has not come, and the lines not kept yet.
        self._queued: Set[int] = set()
        self._unkept: Dict[int, List[str]] = {}
        self._keeping = threading.Lock()
        self.trace = trace_store.Trace(user_id, "voice", thread_id="listen", turn_id=listen_id)

    @property
    def listening(self) -> bool:
        return self.phase == LISTENING

    def begin(self, now: float) -> None:
        """Her word is said: from here nothing reaches the live model."""
        self.phase = LISTENING
        self.started_at = self.heard_at = now
        self.exit_by = ""
        room = min(MAX_S, max(0.0, self.allowed_s))
        self.capped = room < MAX_S
        self.window_until = now + room

    def rearm(self, now: float, allowed_s: float) -> None:
        """«Go on» after two hours or a wrong exit: the same session, a new window."""
        self.phase, self.armed_at, self.allowed_s = ARMING, now, allowed_s

    def close_window(self, now: float) -> float:
        """Out of listening: the seconds this window lasted."""
        took = max(0.0, now - self.started_at) if self.phase == LISTENING else 0.0
        self.listened_s += took
        return took

    def utterance(self, pcm: bytes, speech_ms: float, now: float) -> None:
        """A sentence our detector closed: into the batch, which goes when long enough."""
        if not pcm:
            return
        self.batch.append(pcm)
        self.batch_s += speech_ms / 1000
        self.heard_at = self.last_utter_at = now
        if self.batch_s >= CHUNK_S:
            self.flush()

    def tick(self, now: float) -> None:
        if self.batch and now - self.last_utter_at >= FLUSH_GAP_S:
            self.flush()

    def flush(self) -> None:
        if not self.batch:
            return
        parts, n = self.batch, self.n
        self.batch, self.batch_s, self.n = [], 0.0, self.n + 1
        task = asyncio.ensure_future(self._write(n, parts))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _write(self, n: int, parts: List[bytes]) -> None:
        if self._sem is None:
            self._sem = asyncio.Semaphore(PARALLEL)
        self._queued.add(n)
        async with self._sem:
            if n not in self._queued:       # the end did not wait for it (`drain`)
                return
            self._queued.discard(n)
            lines = await asyncio.get_running_loop().run_in_executor(
                None, self._transcribe_and_keep, n, parts)
        if self.phase == LISTENING and is_exit(last_said(lines)):
            self.exit_by = "phrase"

    def _transcribe_and_keep(self, n: int, parts: List[bytes]) -> List[str]:
        """In a pool thread: the batch's lines (tried twice), kept under its owner."""
        import httpx
        from google.genai.errors import APIError

        from app.features import trace_store
        from app.integrations import gemini_stt

        lines: List[str] = []
        with trace_store.using(self.trace):
            for attempt in range(TRIES):
                try:
                    lines, _ = gemini_stt.transcribe(parts, self.language)
                    break
                except (gemini_stt.TranscribeError, APIError, httpx.HTTPError, OSError,
                        ValueError) as exc:   # retried, then a line says so
                    logger.warning("[listen] batch %d of %s failed (try %d): %s",
                                   n, self.listen_id, attempt + 1, exc)
            else:
                self.failed += 1
                with lang.using(self.language):
                    lines = [lang.say("listen_segment_lost")]
        if any(x.strip() for x in lines):
            self.heard_any = True
        self._unkept[n] = lines
        self.keep_lines()
        return lines

    def keep_lines(self, tries: int = 1) -> bool:
        """In a pool thread: every batch's lines the database has not taken yet, under their
        owner; one it refuses stays here for the next batch, or the end, to write. False when
        some are still not kept."""
        from app.features import listen_store
        from app.utils.user_profiles import active_user_profile_context, as_user
        with self._keeping, active_user_profile_context(as_user(self.user_id)):
            for attempt in range(tries):
                if attempt:
                    time.sleep(0.5 * attempt)
                try:
                    for n in sorted(self._unkept):
                        listen_store.append(self.listen_id, n, self._unkept[n])
                        del self._unkept[n]
                    return True
                except PyMongoError as exc:
                    logger.warning("[listen] %d batches of %s not kept yet: %s",
                                   len(self._unkept), self.listen_id, exc)
        return False

    async def drain(self, timeout: float = DRAIN_S) -> None:
        """The batch still open sent, and every transcription waited for, `timeout` at most."""
        self.flush()
        if self._tasks:
            done, pending = await asyncio.wait(set(self._tasks), timeout=timeout)
            if pending:
                logger.warning("[listen] %d batches of %s still out after %.0fs",
                               len(pending), self.listen_id, timeout)
        # One whose turn never came is told as a part that was not written, never left out.
        left, self._queued = self._queued, set()
        for n in left:
            self.failed += 1
            with lang.using(self.language):
                self._unkept[n] = [lang.say("listen_segment_lost")]

    def end_in_store(self, seconds: float) -> None:
        """In a pool thread: what is written kept, and the session ended in the store, this
        window's seconds added. A database that takes neither never holds the call: a session
        left open is saved later (`listen_store.finish_stale`)."""
        from app.features import listen_store
        from app.utils.user_profiles import active_user_profile_context, as_user
        self.keep_lines(KEEP_TRIES)
        with active_user_profile_context(as_user(self.user_id)):
            try:
                listen_store.end(self.listen_id, seconds)
            except PyMongoError as exc:
                logger.warning("[listen] session %s not ended in the store: %s", self.listen_id, exc)

    def finish(self, seconds: float) -> None:
        """In the background, the call having left it: what is written kept, then the note."""
        from app.features import listen_store
        self.keep_lines(KEEP_TRIES)
        listen_store.finish(self.user_id, self.listen_id, seconds)

    def reopen_in_store(self) -> bool:
        from app.features import listen_store
        from app.utils.user_profiles import active_user_profile_context, as_user
        with active_user_profile_context(as_user(self.user_id)):
            return listen_store.reopen(self.listen_id)

    def finish_trace(self, reason: str) -> None:
        logger.info("[listen] session %s ended (%s): %d batches, %d failed, %.0f min",
                    self.listen_id, reason, self.n, self.failed, self.listened_s / 60)
        error = f"listen: {self.failed} of {self.n} batches not written" if self.failed else None
        from app.utils.thread_pool import submit_background
        submit_background(self.trace.finish, request="", reply="", routed_by="listen", error=error,
                          _label="listen-trace")


def listened_now(state: Dict[str, Any], now: float) -> float:
    """The call's seconds in listening mode so far, the open window included."""
    lis: Optional[Listening] = state.get("listen")
    open_s = max(0.0, now - lis.started_at) if lis is not None and lis.listening else 0.0
    return float(state.get("listened_s") or 0.0) + open_s


async def wrap_up(state: Dict[str, Any]) -> None:
    """The call is over: a session still listening has its last batches written and is kept as
    a note in the background, as is one that ended and was neither saved nor dropped."""
    from app.utils.thread_pool import submit_background

    lis: Optional[Listening] = state.get("listen")
    if lis is not None:
        took = lis.close_window(time.monotonic())
        await lis.drain()
        lis.finish_trace("call_over")
        submit_background(lis.finish, took, _label="listen-finish")
    for old in state.get("listen_ended") or []:
        if old is not lis:
            submit_background(old.finish, 0.0, _label="listen-finish")


def _is_listening(state: Dict[str, Any]) -> bool:
    """The call is in listening mode now: nothing of his reaches the live model."""
    lis = state.get("listen")
    return lis is not None and lis.listening
