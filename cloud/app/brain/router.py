"""Which model takes each step of a chat turn: the light deployment for small talk, the big model
for everything else (owner's decision of 20 Dec 2026, turned round on 26 Dec).

Why a light step at all: once the database sat next to the server, a «مرحبا» spent nearly all of its
time in the model, and the big model (a reasoning model on the Responses API) thinks even when there
is nothing to do. Why only small talk: asked first on every message, the light model said it moved,
finished or saved what no tool had touched, and answered questions about his data from its head. No
list of verbs catches every such line, so a message is the light model's only when it is a greeting,
thanks, a laugh or the like and nothing more (`small_talk.only`): short, no attachment, no digit, and
nothing she asked in the turn before that it could be answering («تمام» after a question).

Even then the big model answers when the prompt holds more than the hello needs: the user's own rules
or instructions, the day's brief or a result he has not seen (`with_news`), a dialect the light model
does not speak (`BIG_DIALECTS`).

The light answer stands when it is plain text. When it calls a tool, fails, says nothing, claims a
write no tool made (`honesty.claims`) or only promises to look or do (`honesty.promises`), it is
dropped and the same step is asked of the big model, which keeps the rest of the turn. The light
model's tool calls are never run, so its stream is closed at the first tool-call delta.

The light deployment is `SANDY_LIGHT_DEPLOYMENT` on chat completions; unset, it is the chat
deployment itself (`AZURE_OPENAI_CHAT_DEPLOYMENT`), and only while the big model is the
Responses path: off it, the big step already is that deployment and asking it twice would
only cost time. Whether it is asked at all is each user's own choice (`users_store`'s
``reply_model``, from the app, the chat, the call or the robot): ``big`` sends every step to
the big model.

What the light step streamed before handing off is replaced by the big step's own text (the
stream is cumulative), so a handed-off turn shows at most a flicker, never two answers.

Once this month's allowance is used (`features/allowance`), neither: every step is the light
deployment's own, with a few tools (`brain/essentials`).

Only the chat runs here (`loop.run_turn`: the app's chat, the web hub). A voice call and the
robot talk to the live voice model, which calls the tools itself (`brain/voice.py`).
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from openai import OpenAIError
from pymongo.errors import PyMongoError

from app import config
from app.brain import essentials, honesty, lang, model, responses, self_answer, small_talk
from app.brain.model import Reply
from app.errors import ConfigError
from app.features import allowance, rules_store
from app.utils import turn_timing

logger = logging.getLogger(__name__)

Step = Callable[..., Optional[Reply]]

# The dialects the light model does not really speak: tried on 25 Dec 2026, its Moroccan was
# Palestinian and Gulf words with a «باش» in front, its Gulf was Egyptian. The big model speaks both.
BIG_DIALECTS = frozenset({"maghrebi", "gulf"})


def _big(user_id: str) -> Step:
    """The Responses path where its switch is on for this account, else chat completions.
    Looked up at the call, so a test's stand-in is."""
    from app.utils import flags

    if flags.on(responses.SWITCH, user_id):
        return lambda messages, tools, on_text=None: responses.complete(messages, tools, on_text)
    return lambda messages, tools, on_text=None: model.complete(messages, tools, on_text)


def _light(user_id: str, message: str = "") -> Optional[Dict[str, Any]]:
    """The light step's ``model_hint`` (None: the chat deployment), or None for no light step."""
    from app.features import users_store
    from app.utils import flags

    try:
        persona = users_store.get_persona(user_id)
        if persona["reply_model"] == "big" or persona["custom_instructions"]:
            return None
        if persona["dialect"] in BIG_DIALECTS and lang.of(message) == lang.AR:
            return None
    except PyMongoError as exc:
        logger.warning("[router] his choice of model was not read, auto it is: %s", exc)
    named = config.SANDY_LIGHT_DEPLOYMENT
    if named:
        return {"model_hint": named}
    return {"model_hint": None} if flags.on(responses.SWITCH, user_id) else None


def for_user(user_id: str, message: str = "") -> Step:
    """The model step for this account's turn, read at the turn. ``message`` is his own words;
    empty with an attachment, which is never small talk."""
    if allowance.over(user_id):
        return essentials.Step(config.SANDY_LIGHT_DEPLOYMENT or None)
    big = _big(user_id)
    light = _light(user_id, message) if small_talk.only(message) and not self_answer.about(message) else None
    return big if light is None else _Turn(big, light["model_hint"], message)


def with_news(step: Step) -> Step:
    """``step`` for a turn whose prompt has something of his to tell (his day's brief, a result he
    has not seen): the big model's from the first word."""
    return step.big if isinstance(step, _Turn) else step


def _hers_before(messages: List[Dict[str, Any]]) -> str:
    """What she said last in the conversation the prompt holds."""
    return next((str(m.get("content") or "") for m in reversed(messages) if m.get("role") == "assistant"), "")


def _stands(reply: Optional[Reply]) -> bool:
    """A light answer goes out as it is only when it is plain text that claims nothing done and
    promises nothing: «let me check» with no tool call would be the whole answer."""
    return reply is not None and not reply.tool_calls and bool(reply.text) \
        and not honesty.claims(reply.text) and not honesty.promises(reply.text)


class _Turn:
    """A small-talk turn's steps: the first on the light deployment, every one after it on the big
    model; the first too when his words may answer what she asked, or a rule of his is in the prompt."""

    def __init__(self, big: Step, model_hint: Optional[str], message: str) -> None:
        self.big = big
        self._model_hint = model_hint
        self._message = message
        self._first = True

    def __call__(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]],
                 on_text: Optional[Callable[[str], None]] = None) -> Optional[Reply]:
        if self._first:
            self._first = False
            ruled = any(rules_store.RULES_HEAD in str(m.get("content")) for m in messages if m.get("role") == "system")
            if not ruled and small_talk.only(self._message, _hers_before(messages)):
                reply = self._ask_light(messages, tools, on_text)
                if _stands(reply):
                    return reply
        return self.big(messages, tools, on_text)

    def _ask_light(self, messages, tools, on_text) -> Optional[Reply]:
        with turn_timing.step("model.light"):
            try:
                return model.primary(messages, tools, on_text, model_hint=self._model_hint,
                                     until_tool=True)
            # A refused or broken call (an OpenAIError, the breaker's RuntimeError, no such
            # deployment set up: ConfigError) costs the light try only.
            except (OpenAIError, RuntimeError, ValueError, ConfigError) as exc:
                logger.warning("[router] light step failed, the big model answers: %s", exc)
                return None
