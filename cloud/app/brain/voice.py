"""The brain's tools on the live voice session (Gemini Live calls them directly).

Voice has no text turn of his for the server to read a yes from, so it declares one
extra tool, ``confirm``: the live model calls it once he has answered, and the answer is read
from his own words heard since the question (the session's transcript, ``heard``), by the
same yes/no resolver as chat, never from anything the live model says for him. Held actions
wait on the pending store's "voice" thread, each with the words heard when it was asked.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, NamedTuple, Optional

from app.blocks import changes
from app.blocks._base import new_id
from app.brain import confirm, essentials, lang, tools
from app.brain import pending as P
from app.brain.ctx import TurnCtx
from app.brain.tools_skills import MAX_OPENED
from app.db import get_db

logger = logging.getLogger(__name__)

VOICE_THREAD = "voice"

CONFIRM_TOOL = {
    "name": "confirm",
    "description": ("ناديها بس بعد ما هو جاوب بصوته على سؤال سألتيه: تأكيد (اه/لأ) أو أي وحدة "
                    "من القائمة («الأولى»، «التنتين»). النظام بيقرا جوابه من كلامه هو؛ قبل ما "
                    "يحكي ما تناديها، وما تعيدي الأداة الناطرة."),
    "parameters": {"type": "object", "properties": {}},
}


# Ends the call itself, not a brain tool: the session handles it (`voice_ws/tool_rounds`) and
# hangs up once her goodbye has played. Every call has it: the robot's closes its socket, the
# app's is told `ended` first (a closed socket alone reads there as a lost line, dialled again).
# When she may use it is her channel's line (`voice_ws/memory._END_CALL_*`).
END_CALL = "end_call"
END_CALL_TOOL = {
    "name": END_CALL,
    "description": ("سكّري المكالمة هلّق. لما يطلب ينهيها («سكّري» لحالها، «سكّري المكالمة»، "
                    "«خلصنا»، «باي»). المكالمة بتسكّر بعد جملة الوداع."),
    "parameters": {"type": "object", "properties": {}},
}


# Listening mode (phase eight), the session's own too: after her one word nothing he says
# reaches the live model until he is done (voice_ws/listen.py). Offered only on a call that can
# hold it (`session._listen_allowed`: the `listen` switch, the app or a board that says so).
LISTEN_START = "listen_start"
LISTEN_STOP = "listen_stop"
LISTEN_START_TOOL = {
    "name": LISTEN_START,
    "description": ("اسمعي وانتي ساكتة لحد ما يخلص: لما يطلب تسمعي بلا ما تردي («اسمعي وانتي ساكتة»، "
                    "«اسمعي بلا ما تردي»، «بدي أحكي مع حدا اسمعي»، «listen without replying», "
                    "«just listen»). مش لـ«سامعتيني؟» ولا «اسمعي هالأغنية». continue=true لما "
                    "بدّه تكمّلي نفس الجلسة («كمّلي»، «اه كمّلي اسمعي»)."),
    "parameters": {"type": "object", "properties": {
        "continue": {"type": "boolean", "description": "true: كمّلي آخر جلسة بدل وحدة جديدة"}}},
}
LISTEN_STOP_TOOL = {
    "name": LISTEN_STOP,
    "description": "وقّفي الاستماع لما سألتيه «بدك كمّل أسمع؟» وقال لا.",
    "parameters": {"type": "object", "properties": {}},
}


def declarations(robot: bool = False, user_id: str = "", listen: bool = False,
                 few: bool = False) -> List[Dict[str, Any]]:
    """The call's tools: the brain's (the task tools with their switch on), `confirm`,
    `end_call`, `face_show` (with its switch) on the robot, and listening mode's two where the
    call can hold it. ``few``: the brain's are only those kept past the month's allowance."""
    from app.brain import tools_face
    brain = tools.declarations(user_id)
    return ((essentials.kept(brain) if few else brain) + [CONFIRM_TOOL, END_CALL_TOOL]
            + ([*tools_face.SCHEMAS] if robot and tools_face.offered(user_id) else [])
            + ([LISTEN_START_TOOL, LISTEN_STOP_TOOL] if listen else []))


def _tagged(result: Dict[str, Any]) -> Dict[str, Any]:
    """Everything that did not happen is marked (C10): Gemini must not confirm it."""
    text = str(result.get("reply") or "").strip()
    if result.get("ok"):
        out = {"handled": True, "ok": True, "reply": text or _brief(result)}
        if result.get("radio"):
            # What the device does (`tool_rounds._ToolRounds.radio_to_device`), never for the model.
            out["radio"] = result["radio"]
        if result.get("did"):
            # What the reading says she did before (`honesty.with_past`), taken by the call too.
            out["did"] = result["did"]
        return out
    if result.get("broke"):
        return {"handled": False, "ok": False,
                "reply": lang.say("voice_failed",
                                  text=text or result.get("error") or lang.say("voice_tool_broke"))}
    out = {"handled": True, "ok": False,
           "reply": lang.say("voice_not_done", text=text or _brief(result))}
    if result.get("unsure"):
        # It may have been done, all or part (`tool_rounds._ToolRounds.one_tool`): not to be sent twice.
        out["unsure"] = True
    return out


# What the live model is handed of a result with no sentence of its own: an opened skill whole
# (`tools_skills.MAX_OPENED` already bounds it by whole steps), anything longer cut by whole
# items and marked `cut`, never in the middle of one.
BRIEF_MAX = MAX_OPENED


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def _brief(result: Dict[str, Any]) -> str:
    keep = {k: v for k, v in result.items() if k not in ("ok", "reply", "broke", "did")}
    text = _dumps(keep)
    while len(text) > BRIEF_MAX:
        lists = [k for k, v in keep.items() if isinstance(v, list) and v]
        if not lists:
            # One value too long on its own: what fits is handed, and said to be part of it.
            return _dumps({"cut": True, "part": text[:BRIEF_MAX]})
        longest = max(lists, key=lambda k: len(_dumps(keep[k])))
        keep = {**keep, longest: keep[longest][:-1], "cut": True}
        text = _dumps(keep)
    return text


def _words(text: str) -> str:
    return " ".join(str(text or "").split())


class Heard(NamedTuple):
    """His words of the turn so far, and which of the call's turns it is."""
    words: str = ""
    turn: str = ""


def _asked(held: Optional[Dict[str, Any]], heard: Heard) -> Optional[Dict[str, Any]]:
    """``held`` marked with his words heard as it is asked: only what he says after it answers."""
    return None if held is None else {**held, "heard": _words(heard.words), "turn": heard.turn}


def _later(held: Dict[str, Any], heard: Heard) -> bool:
    """She has answered since ``held`` was asked: every word heard now is new, «آه» again too."""
    return bool(heard.turn and held.get("turn")) and heard.turn != held["turn"]


def _since(held: Dict[str, Any], heard: Heard) -> str:
    """His words heard since ``held`` was asked. The session's transcript grows until she answers
    and starts again after: words that still open with those of the question's time are the same
    turn, and only what follows them is new."""
    before, now = str(held.get("heard") or "").split(), _words(heard.words).split()
    if before and not _later(held, heard) and now[:len(before)] == before:
        return " ".join(now[len(before):])
    return " ".join(now)


def _answer_held(heard: Heard, chat_id: str) -> Dict[str, Any]:
    db = get_db()
    held = confirm.live(P.load(VOICE_THREAD, chat_id, db))
    if held is None:
        return {"handled": True, "reply": lang.say("voice_nothing_held")}
    answer = _since(held, heard)
    if not answer:
        # Not a word of his since the question (the live model answered for him, or called the
        # held tool again): nothing runs, and the question still waits for him.
        return {"handled": True, "ok": False,
                "reply": lang.say("voice_not_answered", question=confirm.ask(held))}
    if held.get("action") == confirm.CHOOSE:
        return _answer_choice(answer, held, chat_id, heard)
    said, rest = confirm.read(answer, held)
    if said == "other":
        # Asked once more, as in chat; a second unclear answer lets it go (C10: say so).
        again = confirm.asked_again(held)
        if again is None:
            confirm.let_go(held)
            return _ask_next(held, chat_id, {
                "handled": True, "ok": False,
                "reply": lang.say("voice_unclear_twice", summary=confirm.named(held["summary"]))}, heard=heard)
        P.save(VOICE_THREAD, chat_id, db, _asked(again, heard), held)
        return {"handled": True,
                "reply": lang.say("voice_ask_again", question=confirm.question(held["summary"]))}
    if said == "no":
        confirm.refused(held, answer)
    if said in ("no", "drop"):
        confirm.let_go(held)
    if said == "no":
        out = {"handled": True, "reply": lang.say("cancelled")}
    elif said == "drop":
        out = {"handled": True, "ok": False,
               "reply": lang.say("voice_not_done", text=confirm.dropped(held["summary"]))}
    elif P.claim(VOICE_THREAD, chat_id, db, str(held.get("nonce") or "")) is None:
        # Taken by another call or the hub since it was read: it runs once.
        return {"handled": True, "reply": lang.say("already_answered")}
    else:
        result = confirm.run_held(held, TurnCtx(user_id=chat_id, source="voice"))
        out = _tagged({k: v for k, v in result.items() if k != "opened"})
        if result.get("opened"):
            # A skill opened on his yes: the live model gets its steps whole, to go on with,
            # after what the other held steps said (a failure still marked).
            lead = str(result.get("reply") or "") if result.get("ok") else out["reply"]
            out["reply"] = "\n".join(t for t in (lead, *(json.dumps(o, ensure_ascii=False, default=str)
                                                         for o in result["opened"])) if t)
        elif result.get("ok") and not rest and not any(
                s.get("tool") in ("page_fill", "suggestion_accept") for s in held.get("steps") or []):
            # What his request waited on is done: the live model goes on with the rest of it.
            out["reply"] += "\n" + lang.say("voice_go_on")
        if result.get("again"):
            # The service asks him something of its own before it does it (`tools_connections`).
            return _ask_next(held, chat_id, {"handled": True, "reply": str(result.get("reply") or "")},
                             result["again"], heard)
    if rest:
        out["reply"] += "\n" + lang.say("voice_said_more")
    return _ask_next(held, chat_id, out, heard=heard)


def _ask_next(held: Dict[str, Any], chat_id: str, out: Dict[str, Any],
              waiting: Optional[Dict[str, Any]] = None, heard: Heard = Heard()) -> Dict[str, Any]:
    """``held`` is answered or let go: ``waiting`` (what the answer still waits for), then
    what waited behind it, is saved and asked, from his words heard now; nothing left clears
    the hold."""
    nxt = _asked(confirm.then(waiting, confirm.following(held)), heard)
    P.save(VOICE_THREAD, chat_id, get_db(), nxt, held)
    if nxt is not None:
        out["reply"] += "\n" + lang.say("voice_still_waiting", question=confirm.ask(nxt))
    return out


def _answer_choice(answer: str, held: Dict[str, Any], chat_id: str, heard: Heard) -> Dict[str, Any]:
    """«الأولى» after «أي وحدة؟», as in chat: each chosen row is acted on, and what still
    needs a yes waits as one question."""
    if confirm.answer(answer) == "no":
        return _ask_next(held, chat_id, {"handled": True, "reply": lang.say("cancelled")}, heard=heard)
    ids, rest = confirm.pick(answer, held.get("candidates") or [])
    if ids is None:
        again = confirm.asked_again(held)
        if again is None:
            return _ask_next(held, chat_id, {
                "handled": True, "ok": False,
                "reply": lang.say("voice_unclear_pick_twice")}, heard=heard)
        P.save(VOICE_THREAD, chat_id, get_db(), _asked(again, heard), held)
        return {"handled": True,
                "reply": lang.say("voice_ask_pick_again",
                                  question=confirm.choice_question(held["candidates"]))}
    if P.claim(VOICE_THREAD, chat_id, get_db(), str(held.get("nonce") or "")) is None:
        return {"handled": True, "reply": lang.say("already_answered")}
    name, args = confirm.picked_call(held, ids)
    # The chosen rows are one call: more than five of them is a bulk change and asks.
    result = tools.execute(name, args, TurnCtx(user_id=chat_id, source="voice"))
    waiting = None
    if result.get("needs_confirmation"):
        waiting = confirm.add(None, name, args, result)
    results = [] if waiting else [_tagged(result)["reply"]]
    if rest:
        results.append(lang.say("voice_said_more_pick"))
    return _ask_next(held, chat_id, {"handled": True, "reply": "\n".join(results)}, waiting, heard)


def dispatch(name: str, args: Dict[str, Any], chat_id: str, turn: str = "",
             source: str = "voice", browsed: Optional[Dict[str, Any]] = None,
             heard: str = "") -> Dict[str, Any]:
    """Run one voice tool call for ``chat_id`` (the caller sets the tenant context). What it
    writes is kept under ``turn`` (the call's turn, so «تراجعي» takes back all of it), and is
    the doing of ``source`` (the app's call, «voice», or the robot's, «robot»). ``browsed`` is
    what the call read so far, the whole call's (`tools_browser._browsed`): its model keeps
    every page and every answer of his data till it ends. ``heard`` is his words of the turn
    so far (`TurnCtx.heard`)."""
    from app.blocks import events
    with changes.recording(turn or new_id()), events.using_source(source):
        return _dispatch(name, args, chat_id, turn, browsed, heard)


def _dispatch(name: str, args: Dict[str, Any], chat_id: str, turn: str,
              browsed: Optional[Dict[str, Any]] = None, heard: str = "") -> Dict[str, Any]:
    if name == "confirm":
        # His answer is his own words heard since the question, never the live model's.
        return _answer_held(Heard(heard, turn), chat_id)
    ctx = TurnCtx(user_id=chat_id, source="voice", turn_id=turn, heard=heard)
    if browsed is not None:
        ctx.artifacts["browsed"] = browsed
    result = tools.execute(name, args or {}, ctx)
    if result.get("needs_confirmation") or result.get("needs_choice"):
        db = get_db()
        # Two bulk changes in one breath wait as one: the question names both, one yes runs both.
        # A «which one?» waits behind what is already asked, as in chat.
        seen = P.load(VOICE_THREAD, chat_id, db)
        before, now, gone = confirm.live(seen), Heard(heard, turn), ""
        held = confirm.add(before, name, args or {}, result)
        if before and _later(before, now):
            # Asked of him in an earlier turn: what he wants now takes its place, as in chat.
            alone = confirm.add(None, name, args or {}, result)
            if confirm.instead(before, alone):
                confirm.let_go(before)
                held, gone = confirm.then(alone, confirm.following(before)), confirm.gone_line(before, alone)
        P.save(VOICE_THREAD, chat_id, db, _asked(held, now), seen)
        logger.info("[voice_ws] brain %s is waiting for the user", name)
        # Not done yet and not refused: the pending is live (C10); `confirm` takes the answer.
        return {"handled": True, "reply": "\n".join(
            t for t in (gone, lang.say("voice_still_waiting", question=confirm.ask(held))) if t)}
    return _tagged(result)
