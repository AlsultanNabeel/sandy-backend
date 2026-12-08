"""The brain's tools on the live voice session (Gemini Live calls them directly).

Voice has no text turn for the server to read a yes from, so it declares one
extra tool, ``confirm``: the model passes the user's own words and the same
yes/no resolver as chat decides. Held actions wait on the pending store's "voice"
thread.
"""

from __future__ import annotations

import json
import logging
from typing import Any, Dict, List, Optional

from app.blocks import changes
from app.blocks._base import new_id
from app.brain import confirm, lang, tools
from app.brain import pending as P
from app.brain.ctx import TurnCtx
from app.db import get_db

logger = logging.getLogger(__name__)

VOICE_THREAD = "voice"

CONFIRM_TOOL = {
    "name": "confirm",
    "description": ("جواب المستخدم على سؤال سألتيه: تأكيد (اه/لأ) أو أي وحدة من القائمة "
                    "(«الأولى»، «التنتين»). مرّري كلامه زي ما قاله بالضبط."),
    "parameters": {"type": "object",
                   "properties": {"answer": {"type": "string"}},
                   "required": ["answer"]},
}


# Ends the call itself, not a brain tool: the session handles it (voice_ws/session.py) and
# hangs up once her goodbye has played. Only the robot gets it: the app has its own end
# button, and a socket the server closes reads there as a lost connection.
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


def declarations(end_call: bool = False, user_id: str = "",
                 listen: bool = False) -> List[Dict[str, Any]]:
    """The call's tools: the brain's (the task tools with their switch on), `confirm`,
    `end_call` on the robot, and listening mode's two where the call can hold it."""
    return (tools.declarations(user_id) + [CONFIRM_TOOL]
            + ([END_CALL_TOOL] if end_call else [])
            + ([LISTEN_START_TOOL, LISTEN_STOP_TOOL] if listen else []))


def _tagged(result: Dict[str, Any]) -> Dict[str, Any]:
    """Everything that did not happen is marked (C10): Gemini must not confirm it."""
    text = str(result.get("reply") or "").strip()
    if result.get("ok"):
        return {"handled": True, "ok": True, "reply": text or _brief(result)}
    if result.get("broke"):
        return {"handled": False, "ok": False,
                "reply": lang.say("voice_failed",
                                  text=text or result.get("error") or lang.say("voice_tool_broke"))}
    return {"handled": True, "ok": False,
            "reply": lang.say("voice_not_done", text=text or _brief(result))}


def _brief(result: Dict[str, Any]) -> str:
    keep = {k: v for k, v in result.items() if k not in ("ok", "reply", "broke")}
    return json.dumps(keep, ensure_ascii=False, default=str)[:1500]


def _answer_held(answer: str, chat_id: str) -> Dict[str, Any]:
    db = get_db()
    held = confirm.live(P.load(VOICE_THREAD, chat_id, db))
    if held is None:
        return {"handled": True, "reply": lang.say("voice_nothing_held")}
    if held.get("action") == confirm.CHOOSE:
        return _answer_choice(answer, held, chat_id)
    said, rest = confirm.read(answer, held)
    if said == "other":
        # Asked once more, as in chat; a second unclear answer lets it go (C10: say so).
        again = confirm.asked_again(held)
        if again is None:
            confirm.let_go(held)
            return _ask_next(held, chat_id, {
                "handled": True, "ok": False,
                "reply": lang.say("voice_unclear_twice", summary=held["summary"])})
        P.save(VOICE_THREAD, chat_id, db, again)
        return {"handled": True,
                "reply": lang.say("voice_ask_again", question=confirm.question(held["summary"]))}
    if said in ("no", "drop"):
        confirm.let_go(held)
    if said == "no":
        out = {"handled": True, "reply": lang.say("cancelled")}
    elif said == "drop":
        out = {"handled": True, "ok": False,
               "reply": lang.say("voice_not_done", text=confirm.dropped(held["summary"]))}
    else:
        result = confirm.run_held(held, TurnCtx(user_id=chat_id, source="voice"))
        out = _tagged({k: v for k, v in result.items() if k != "opened"})
        if result.get("opened"):
            # A skill opened on his yes: the live model gets its steps whole, to go on with,
            # after what the other held steps said (a failure still marked).
            lead = str(result.get("reply") or "") if result.get("ok") else out["reply"]
            out["reply"] = "\n".join(t for t in (lead, *(json.dumps(o, ensure_ascii=False, default=str)
                                                         for o in result["opened"])) if t)
    if rest:
        out["reply"] += "\n" + lang.say("voice_said_more")
    return _ask_next(held, chat_id, out)


def _ask_next(held: Dict[str, Any], chat_id: str, out: Dict[str, Any],
              waiting: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """``held`` is answered or let go: ``waiting`` (what the answer still waits for), then
    what waited behind it, is saved and asked; nothing left clears the hold."""
    nxt = confirm.then(waiting, confirm.following(held))
    P.save(VOICE_THREAD, chat_id, get_db(), nxt)
    if nxt is not None:
        out["reply"] += "\n" + lang.say("voice_still_waiting", question=confirm.ask(nxt))
    return out


def _answer_choice(answer: str, held: Dict[str, Any], chat_id: str) -> Dict[str, Any]:
    """«الأولى» after «أي وحدة؟», as in chat: each chosen row is acted on, and what still
    needs a yes waits as one question."""
    if confirm.answer(answer) == "no":
        return _ask_next(held, chat_id, {"handled": True, "reply": lang.say("cancelled")})
    ids, rest = confirm.pick(answer, held.get("candidates") or [])
    if ids is None:
        again = confirm.asked_again(held)
        if again is None:
            return _ask_next(held, chat_id, {
                "handled": True, "ok": False,
                "reply": lang.say("voice_unclear_pick_twice")})
        P.save(VOICE_THREAD, chat_id, get_db(), again)
        return {"handled": True,
                "reply": lang.say("voice_ask_pick_again",
                                  question=confirm.choice_question(held["candidates"]))}
    name, args = confirm.picked_call(held, ids)
    # The chosen rows are one call: more than five of them is a bulk change and asks.
    result = tools.execute(name, args, TurnCtx(user_id=chat_id, source="voice"))
    waiting = None
    if result.get("needs_confirmation"):
        waiting = confirm.with_step(None, name, args, result["summary"], result.get("ids"))
    results = [] if waiting else [_tagged(result)["reply"]]
    if rest:
        results.append(lang.say("voice_said_more_pick"))
    return _ask_next(held, chat_id, {"handled": True, "reply": "\n".join(results)}, waiting)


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
        return _answer_held(str((args or {}).get("answer") or ""), chat_id)
    ctx = TurnCtx(user_id=chat_id, source="voice", turn_id=turn, heard=heard)
    if browsed is not None:
        ctx.artifacts["browsed"] = browsed
    result = tools.execute(name, args or {}, ctx)
    if result.get("needs_confirmation") or result.get("needs_choice"):
        db = get_db()
        # Two bulk changes in one breath wait as one: the question names both, one yes runs both.
        # A «which one?» waits behind what is already asked, as in chat.
        held = confirm.add(confirm.live(P.load(VOICE_THREAD, chat_id, db)),
                           name, args or {}, result)
        P.save(VOICE_THREAD, chat_id, db, held)
        logger.info("[voice_ws] brain %s is waiting for the user", name)
        # Not done yet and not refused: the pending is live (C10); `confirm` takes the answer.
        return {"handled": True, "reply": lang.say("voice_still_waiting", question=confirm.ask(held))}
    return _tagged(result)
