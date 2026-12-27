"""Voice session memory: identity/channel context vars and the STM history."""
from __future__ import annotations

import contextvars
from typing import Any, Dict, List, Optional

from pymongo.errors import PyMongoError

from app.api.voice_ws._config import logger
from app.brain import essentials, said_with, stm
from app.brain.context import RECENT_TURNS
from app.features import allowance
from app.utils import request_cache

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
        sent = said_with.sent_note(m) if m.get("role") == "assistant" else ""
        turns.extend([sent] if sent else [])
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
    from app.brain import (tools_boards, tools_browser, tools_connections, tools_jobs, tools_learning, tools_people,
                           tools_radio, tools_skills, tools_tables, tools_tasks)
    from app.brain.context import skills_block
    from app.brain.context_state import devices_line
    from app.brain.prompt_rules import (BOARDS_RULE, BROWSER_RULE, JOBS_RULE, LEARNING_RULE, PEOPLE_RULE,
                                        RADIO_RULE, SKILLS_RULE, TABLES_RULE, TASKS_RULE)
    from app.features import day_brief
    from app.features.rules_store import rules_block
    from app.utils.time_awareness import time_awareness_block

    history = _load_stm_history() if history is None else history
    # Here, not in the cached instruction: turning the switch moves no tenant version, nor does
    # a rule he saves.
    who = get_voice_identity()
    switched = ((TASKS_RULE, tools_tasks.offered), (BROWSER_RULE, tools_browser.offered),
                (SKILLS_RULE, tools_skills.offered), (LEARNING_RULE, tools_learning.offered),
                (TABLES_RULE, tools_tables.offered), (BOARDS_RULE, tools_boards.offered),
                (JOBS_RULE, tools_jobs.offered), (PEOPLE_RULE, tools_people.offered),
                (RADIO_RULE, tools_radio.offered))
    # His skills too: a skill changed moves no tenant version either.
    # His day's brief, said only when he greets her or asks about his day (`day_brief.call_block`).
    # The robot waits on these before Gemini is dialled: read side by side, each one timed.
    got = _timed_at_once({
        "devices": devices_line,
        "switches": lambda: [r.strip() for r, on in switched if who and on(who)],
        "skills": lambda: skills_block(who) if who else "",
        "rules": lambda: rules_block(who) if who else "",
        "services": lambda: tools_connections.block(who) if who else "",
        "brief": lambda: day_brief.call_brief(who) if who else None,
        "people": lambda: _people_names(who),
        "allowance": lambda: _allowance_lines(who),
        "turns": lambda: _load_stm_context(history),
    })
    devices, brief = got["devices"], got["brief"]
    if live is not None:
        live["brief"] = brief
        live["few_tools"] = essentials.NOTE in got["allowance"]
    rule = "\n".join([*got["switches"],
                      *(t for t in (got["skills"], got["rules"], got["services"], day_brief.call_block(brief),
                                    got["people"], got["allowance"]) if t)])
    return ("\n" + _channel_line() + "\n" + time_awareness_block(history)
            + "\n(هاد وقت بداية المكالمة.)" + (f"\n{devices}" if devices else "")
            + (f"\n{rule}" if rule else "") + got["turns"])


def _timed_at_once(reads: Dict[str, Any]) -> Dict[str, Any]:
    """Run the reads side by side (`thread_pool.at_once`), log how long each took in one
    line, and return their results by name. A read that raises raises here, as before."""
    import time

    from app.utils.thread_pool import at_once

    took: Dict[str, float] = {}

    def timed(name, fn):
        def run():
            t = time.monotonic()
            try:
                return fn()
            finally:
                took[name] = (time.monotonic() - t) * 1000
        return run

    t0 = time.monotonic()
    futures = at_once(*(timed(n, f) for n, f in reads.items()))
    out = {n: f.result() for n, f in zip(reads, futures)}
    logger.info("[voice_ws] call context: %.0fms (%s)", (time.monotonic() - t0) * 1000,
                " ".join(f"{n}={ms:.0f}" for n, ms in took.items()))
    return out


def _allowance_lines(who: str) -> str:
    """This month's allowance used: she has few tools on this call (`essentials.NOTE`). Near its
    end or just reached, she tells him once, never when he is upset. A call is never refused
    for it nor cut: its minutes a day bound it as always."""
    state = allowance.state(who)
    told = allowance.notice(who, "voice", state)
    lines = [essentials.NOTE] if state == allowance.OVER else []
    if told is not None:
        lines.append(f"[خبّريه مرة وحدة بهالمكالمة، لما يكون الوقت مناسب وبلطف: «{told['text']}». "
                     "إذا متضايق، ولا كلمة عنه.]")
    return "\n".join(lines)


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
    from app.utils.user_profiles import active_user_profile_context, as_user

    set_voice_identity(user_id)
    set_voice_channel(channel)
    set_voice_speaker_label(label)
    # His account row, which most of these reads start from, is read once for them all.
    with request_cache.scope(), active_user_profile_context(as_user(user_id) if user_id else None):
        return session_context(history, live)


def brief_told(user_id: str, brief: Optional[Dict[str, Any]]) -> None:
    """He greeted her on the call, which carries his day's brief: it is told, and what it held
    seen (`day_brief`), in his own profile (a pool thread). ``brief`` is the one composed when the
    call opened, so a result that came after it stays unseen; None, the call had none."""
    from app.features import day_brief
    from app.utils.user_profiles import active_user_profile_context, as_user

    if not user_id or brief is None:
        return
    with active_user_profile_context(as_user(user_id)):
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
    "إنهاء المكالمة بيصير بأداة end_call بس، ولما يطلب بوضوح يسكّر المكالمة نفسها: «خلص سكّري، باي»، "
    "«سكّري المكالمة»، «ok bye, hang up»، «end the call». «باي» لحالها مش طلب تسكير، ولا «سكّري» "
    "عن إشي تاني (الضو، الباب، قائمة). إذا مش واضح، كمّلي أو اسأليه. لما يطلب: ودّعيه بكلمة قصيرة "
    "واستعملي الأداة. ممنوع تقولي «سكّرت» إلا لما الأداة تشتغل.")


# Said out loud, so with no link: the chat's reply has it (`hard_talk`).
_HARD_TALK = ("إذا قال إنه ما بده يعيش أو بفكر يأذي حاله، بأي لغة: خدي كلامه بجد وبلطف وبلا مزح ولا أدوات، "
              "قوليله يتصل برقم الطوارئ ببلده أو يحكي مع حدا قريب يضل معه، وإنه في خطوط بتسمعه ببلاش "
              "وبيلاقيها بموقع find a helpline، واسأليه: إنت بأمان هلّق؟")


def _channel_line() -> str:
    """Where this call is happening, so she knows she is heard, not read."""
    robot = get_voice_channel() == "الروبوت"
    where = ("بتحكي معه بالصوت من خلال جسمك، الروبوت اللي بالغرفة" if robot else
             "بمكالمة صوتية مباشرة معه من التطبيق، بيسمعك وبتسمعيه")
    return (f"هلأ إنتِ {where}. ردّك بينسمع: بدون إيموجي ولا رموز. "
            "ردّي بلغة آخر جملة حكاها، عربي أو إنجليزي، بدون ما تخلطي بينهم.\n"
            + (_END_CALL_ROBOT if robot else _END_CALL_APP) + "\n" + _HARD_TALK)


def _save_voice_turn(user_text: str, sandy_text: str,
                     user_id: str = "", channel: str = "") -> None:
    """Save a voice turn to STM, in the caller's tenant (the overflow summary is scoped).

    Identity and channel come in as arguments (this runs on a pool thread).
    """
    from app.utils.user_profiles import active_user_profile_context, as_user

    # Always set, even empty: pool threads keep context between jobs.
    set_voice_identity(user_id)
    set_voice_channel(channel)
    chat_id = _stm_chat_id()
    if not chat_id or not user_text or not sandy_text:
        return
    with active_user_profile_context(as_user(chat_id)):
        stm.save(chat_id, chat_id, user_text, sandy_text, via=get_voice_channel(),
                 source="voice")


def load_recent_turns(user_id: str) -> List[Dict[str, Any]]:
    """_load_stm_history for a pool thread (identity as an argument)."""
    set_voice_identity(user_id)
    return _load_stm_history()
