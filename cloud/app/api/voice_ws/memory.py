"""Voice session memory: identity/channel context vars and the STM history."""
from __future__ import annotations

import contextvars
from typing import Any, Dict, List, Optional

from pymongo.errors import PyMongoError

from app.api.voice_ws._config import logger
from app.brain import stm
from app.brain.context import RECENT_TURNS

# Session identity, channel (robot vs app call) and speaker name live in context
# variables: per async task, safe across concurrent sessions. They don't reach
# pool threads, so pool functions take the identity as an explicit argument.
_identity: contextvars.ContextVar[str] = contextvars.ContextVar(
    "sandy_voice_user", default="")
_channel_name: contextvars.ContextVar[str] = contextvars.ContextVar(
    "sandy_voice_channel", default="")
# Resolved once per session so nothing on the audio path pays a Mongo read.
_speaker_name: contextvars.ContextVar[str] = contextvars.ContextVar(
    "sandy_voice_speaker_name", default="")


def set_voice_channel(name: str) -> None:
    _channel_name.set(name or "")


def get_voice_channel() -> str:
    return _channel_name.get() or "الصوت"


def set_voice_identity(user_id: str) -> None:
    """مين بيحكي بهالجلسة — بالمصافحة، وبأول كل دالة بتشتغل ع خيط مجمّع."""
    _identity.set((user_id or "").strip())
    _speaker_name.set("")   # re-resolved lazily


def get_voice_identity() -> str:
    return _identity.get() or ""


def voice_speaker_label() -> str:
    """The session owner's display name, resolved once (runs on the audio loop; no per-sentence DB read)."""
    cached = _speaker_name.get()
    if cached:
        return cached
    name = resolve_speaker_label(get_voice_identity() or None)
    _speaker_name.set(name)
    return name


def resolve_speaker_label(user_id: str = "") -> str:
    """The blocking half — a Mongo read. Never call this on the audio loop."""
    from app.utils.user_profiles import speaker_label

    return speaker_label(user_id or get_voice_identity() or None)


def set_voice_speaker_label(name: str) -> None:
    """Store a name resolved on a pool thread into this context."""
    _speaker_name.set(name or "")


def _stm_chat_id() -> str:
    """Whose memory this session talks to: the connection's identity, set at the handshake."""
    ident = get_voice_identity()
    if ident:
        return ident

    # No fallback: unidentified means no memory, never someone else's.
    logger.warning("[voice_ws] unidentified session — starting with no memory")
    return ""


def _load_stm_history() -> List[Dict[str, Any]]:
    """Recent turns from every channel (voice, app chat), not just the voice thread."""
    chat_id = _stm_chat_id()
    if not chat_id:
        return []
    # Falls back to the voice thread itself for docs written before `user_id` was stored.
    return stm.recent_turns_for_user(chat_id, limit=RECENT_TURNS) or stm.load(chat_id, chat_id)


def _load_stm_context(history: Optional[List[Dict[str, Any]]] = None) -> str:
    """آخر المحادثات من كل القنوات، وكل جملة موسومة بقناتها ووقتها."""
    # بيتمرّر من فوق لمّا يكون محمّل، عشان ما تنقرا مرّتين.
    history = _load_stm_history() if history is None else history
    if not history:
        return ""
    from app.utils.time_awareness import turn_stamp

    user_label = voice_speaker_label()
    turns = []
    for m in history[-10:]:
        role_label = user_label if m.get("role") == "user" else "Sandy"
        content = m.get("content", "")
        if not content:
            continue
        via = str(m.get("via") or "").strip()
        line = (f"[{via}] {role_label}: {content}" if via
                else f"{role_label}: {content}")
        ago = turn_stamp({"timestamp": m.get("timestamp")})
        turns.append(f"({ago}) {line}" if ago else line)
    if turns:
        return "\nآخر المحادثات عبر كل القنوات:\n" + "\n".join(turns)
    return ""


def session_context(history: Optional[List[Dict[str, Any]]] = None,
                    live: Optional[Dict[str, Any]] = None) -> str:
    """Fresh per-session context: the clock, time since the last message, his devices, the
    tasks', the browser's, the skills', the tables', the pages' and background work's rules with
    their switches on (and his skills, and his day's brief), and recent turns (never cached). The devices are here, not in the cached instruction: a
    device added or renamed moves no tenant version, and «شغّلي الضو» must land on its name.
    ``live``, the call's live state, keeps the brief composed here (``brief``), so his greeting
    marks seen what it held and nothing that came after (`brief_told`)."""
    from app.brain import (tools_boards, tools_browser, tools_jobs, tools_learning, tools_people,
                           tools_radio, tools_skills, tools_tables, tools_tasks)
    from app.brain.context import (BOARDS_RULE, BROWSER_RULE, JOBS_RULE, LEARNING_RULE, PEOPLE_RULE,
                                   RADIO_RULE, SKILLS_RULE, TABLES_RULE, TASKS_RULE, devices_line,
                                   skills_block)
    from app.features import day_brief
    from app.features.rules_store import rules_block
    from app.utils.time_awareness import time_awareness_block

    history = _load_stm_history() if history is None else history
    devices = devices_line()
    # Here, not in the cached instruction: turning the switch moves no tenant version, nor does
    # a rule he saves.
    who = get_voice_identity()
    switched = ((TASKS_RULE, tools_tasks.offered), (BROWSER_RULE, tools_browser.offered),
                (SKILLS_RULE, tools_skills.offered), (LEARNING_RULE, tools_learning.offered),
                (TABLES_RULE, tools_tables.offered), (BOARDS_RULE, tools_boards.offered),
                (JOBS_RULE, tools_jobs.offered), (PEOPLE_RULE, tools_people.offered),
                (RADIO_RULE, tools_radio.offered))
    mine = rules_block(who) if who else ""
    # His skills too: a skill changed moves no tenant version either.
    # His day's brief, said only when he greets her or asks about his day (`day_brief.call_block`).
    brief = day_brief.call_brief(who) if who else None
    if live is not None:
        live["brief"] = brief
    rule = "\n".join([*(r.strip() for r, on in switched if who and on(who)),
                       *(t for t in (skills_block(who) if who else "", mine,
                                     day_brief.call_block(brief),
                                     _people_names(who)) if t)])
    return ("\n" + _channel_line() + "\n" + time_awareness_block(history)
            + "\n(هاد وقت بداية المكالمة.)" + (f"\n{devices}" if devices else "")
            + (f"\n{rule}" if rule else "") + _load_stm_context(history))


def _people_names(who: str) -> str:
    """The names of the people he talks about, for a call: their details are `person_recall`'s."""
    from app.features import people_store
    if not who or not people_store.offered(who):
        return ""
    found = people_store.names()
    return ("ناس بيعرفهم (تفاصيلهم بـ person_recall): " + "، ".join(found)) if found else ""


def session_context_for(user_id: str, channel: str, label: str,
                        history: Optional[List[Dict[str, Any]]] = None,
                        live: Optional[Dict[str, Any]] = None) -> str:
    """`session_context` on a pool thread, in the caller's own profile, so the clock and
    the day are read in their zone (with no user active it falls back to the default).

    Identity, channel and name come in as arguments: the session's context is not here.
    """
    from app.api.voice_ws.tools import _voice_profile
    from app.utils.user_profiles import active_user_profile_context

    set_voice_identity(user_id)
    set_voice_channel(channel)
    set_voice_speaker_label(label)
    with active_user_profile_context(_voice_profile(user_id) if user_id else None):
        return session_context(history, live)


def brief_told(user_id: str, brief: Optional[Dict[str, Any]]) -> None:
    """He greeted her on the call, which carries his day's brief: it is told, and what it held
    seen (`day_brief`), in his own profile (a pool thread). ``brief`` is the one composed when the
    call opened, so a result that came after it stays unseen; None, the call had none."""
    from app.api.voice_ws.tools import _voice_profile
    from app.features import day_brief
    from app.utils.user_profiles import active_user_profile_context

    if not user_id or brief is None:
        return
    with active_user_profile_context(_voice_profile(user_id)):
        try:
            day_brief.seen(brief)
            day_brief.told(user_id)
        except PyMongoError:  # a pool thread: logged, never raised
            logger.exception("[brief] the call's brief was not marked told")


# Ending the call: only a tool hangs up, so she never says it is done unless it ran.
_END_CALL_ROBOT = (
    "إنهاء المكالمة بيصير بأداة end_call بس. «سكّري» لحالها، أو «سكّري المكالمة» أو «خلصنا» "
    "أو «باي»، معناها سكّري المكالمة: ودّعيه بكلمة قصيرة واستعملي الأداة. «سكّري» مع غرض من "
    "قوائمه («سكّر» بقائمة الأغراض) هي للقائمة. إذا مش واضح أي وحدة بده، اسأليه. "
    "ممنوع تقولي «سكّرت» إلا لما الأداة تشتغل.")
_END_CALL_APP = (
    "ما عندك طريقة تسكّري فيها المكالمة: إذا طلب يسكّرها، قوليله يكبس زر الإنهاء. "
    "ممنوع تقولي «سكّرت».")


def _channel_line() -> str:
    """Where this call is happening, so she knows she is heard, not read."""
    robot = get_voice_channel() == "الروبوت"
    where = ("بتحكي معه بالصوت من خلال جسمك، الروبوت اللي بالغرفة" if robot else
             "بمكالمة صوتية مباشرة معه من التطبيق، بيسمعك وبتسمعيه")
    return (f"هلأ إنتِ {where}. ردّك بينسمع: جمل قصيرة، بدون إيموجي ولا رموز. "
            "ردّي بلغة آخر جملة حكاها، عربي أو إنجليزي، بدون ما تخلطي بينهم.\n"
            + (_END_CALL_ROBOT if robot else _END_CALL_APP))


def _save_voice_turn(user_text: str, sandy_text: str,
                     user_id: str = "", channel: str = "") -> None:
    """Save a voice turn to STM, in the caller's tenant (the overflow summary is scoped).

    Identity and channel come in as arguments (this runs on a pool thread).
    """
    from app.api.voice_ws.tools import _voice_profile
    from app.utils.user_profiles import active_user_profile_context

    # Always set, even empty: pool threads keep context between jobs.
    set_voice_identity(user_id)
    set_voice_channel(channel)
    chat_id = _stm_chat_id()
    if not chat_id or not user_text or not sandy_text:
        return
    with active_user_profile_context(_voice_profile(chat_id)):
        stm.save(chat_id, chat_id, user_text, sandy_text, via=get_voice_channel(),
                 source="voice")


def load_recent_turns(user_id: str) -> List[Dict[str, Any]]:
    """_load_stm_history for a pool thread (identity as an argument)."""
    set_voice_identity(user_id)
    return _load_stm_history()
