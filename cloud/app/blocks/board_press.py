"""A button on a page pressed (`press`) and answered (`answer`): the tool it calls, run as the chat
runs it, and his yes when it asks one. Split from `boards`."""

from __future__ import annotations

from datetime import timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Tuple

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.blocks import _base, table_query, tables
from app.blocks.board_spec import buttons
from app.blocks.board_view import _button_state, _Reads
from app.blocks.boards import HOLD_S, PRESS_DAYS, PRESSES, ROW, BoardError, _coll, _say, get, version
from app.blocks.table_fields import TableError

# ── pressing a button ────────────────────────────────────────────────────────

def _button_of(spec: Mapping[str, Any], piece_id: str) -> Optional[Dict[str, Any]]:
    return next((b["button"] for b in buttons(spec) if b["piece"] == piece_id), None)


def _call(button: Mapping[str, Any], row_id: Optional[str]) -> Tuple[str, Dict[str, Any]]:
    args = {a["name"]: (row_id if a["value"] == ROW else a["value"]) for a in button.get("args") or []}
    return button["tool"], args


def _run(user_id: str, label: str, tool: str, args: Dict[str, Any], *, confirmed: bool = False,
         held_ids: Optional[List[str]] = None) -> Tuple[Dict[str, Any], str]:
    """The button's call through `tools.execute`, the chat's own path, as the app: every guard of
    the tool (its switch, its limits, its question) runs as it does there. One trace row, no model."""
    from app.blocks import changes
    from app.brain import lang, tools
    from app.brain.ctx import TurnCtx
    from app.features import trace_store
    turn = _base.new_id()
    ctx = TurnCtx(user_id=user_id, message=label, turn_id=turn, source="app", confirmed=confirmed,
                  held_ids=held_ids)
    trace = trace_store.Trace(user_id, "board", turn_id=turn)
    with trace_store.using(trace), changes.recording(turn):
        result = tools.execute(tool, dict(args), ctx)
    reply = str(result.get("reply") or result.get("summary") or "")
    if not result.get("ok") and not result.get("needs_confirmation") and not reply:
        reply = lang.say("board_press_failed")
    trace.finish(request=label, reply=reply, routed_by="board",
                 error=None if result.get("ok") or result.get("needs_confirmation") else str(result.get("error") or ""))
    return result, turn


def _offer(turn: str, label: str) -> Optional[Dict[str, Any]]:
    """The «undo» under a done press: what the press wrote, by its turn."""
    from app.blocks import changes
    return {"turn": turn, "label": f"«{label}»"} if changes.of_turn(turn) else None


def _outcome(result: Mapping[str, Any], turn: str, label: str) -> Dict[str, Any]:
    from app.brain import lang
    if result.get("ok"):
        return {"done": True, "reply": str(result.get("reply") or lang.say("board_press_done")),
                **({"undo": _offer(turn, label)} if _offer(turn, label) else {})}
    return {"done": False, "reply": str(result.get("reply") or lang.say("board_press_failed"))}


def press(user_id: str, board_id: str, press_id: str, piece_id: str, row_id: Optional[str],
          seen_version: Optional[int]) -> Dict[str, Any]:
    """A button pressed in the app: once per press id (the same id again answers what the first
    did). A button whose meaning changed since the version he saw is refused with the page. A call
    the tool holds for a yes keeps the press `held`, its question for the app to ask."""
    from app.brain import confirm
    presses = _coll(PRESSES)
    if presses is None:
        raise BoardError("busy")
    again = presses.find_one({"_id": press_id})
    if again is not None:
        return _answered(again)
    board = get(board_id)
    if board is None:
        raise BoardError("missing", said="", boards="")
    button = _button_of(board["spec"], piece_id)
    if seen_version is not None and int(seen_version) != int(board["current"]):
        old = version(board_id, int(seen_version))
        was = _button_of(old["spec"], piece_id) if old else None
        if button is None or was is None or (was.get("tool"), was.get("args")) != (button.get("tool"), button.get("args")):
            raise BoardError("changed")
    if button is None:
        raise BoardError("not_a_button")
    piece = next(p for p in board["spec"]["pieces"] if p["id"] == piece_id)
    reads = _Reads()
    from app.utils import flags
    state = _button_state(button, reads, flags.on(tables.SWITCH, user_id))
    if not state["enabled"]:
        raise BoardError("button_off", why=state["why"])
    if any(a["value"] == ROW for a in button.get("args") or []):
        if not row_id or not _row_on(piece, str(row_id), reads):
            raise BoardError("row_gone")
    tool, args = _call(button, str(row_id) if row_id else None)
    now = _base.now()
    try:
        presses.insert_one({"_id": press_id, "board": board_id, "version": board["current"], "piece": piece_id,
                            "row": row_id, "state": "running", "tool": tool, "args": args, "at": now,
                            "expire_at": now + timedelta(days=PRESS_DAYS)})
    except DuplicateKeyError:
        mine = presses.find_one({"_id": press_id})
        if mine is None:            # another account's id: never his, never run
            raise BoardError("busy") from None
        return _answered(mine)
    result, turn = _run(user_id, button["label"], tool, args)
    if result.get("needs_confirmation"):
        question = confirm.question(str(result.get("summary") or ""))
        presses.update_one({"_id": press_id}, {"$set": {
            "state": "held", "summary": question, "ids": list(result.get("ids") or []), "turn": turn,
            "outcome": {"held": True, "press": press_id, "question": question}}})
        return {"held": True, "press": press_id, "question": question}
    outcome = _outcome(result, turn, button["label"])
    presses.update_one({"_id": press_id}, {"$set": {"state": "done" if result.get("ok") else "refused",
                                                    "turn": turn, "outcome": outcome}})
    return outcome


def _row_on(piece: Mapping[str, Any], row_id: str, reads: _Reads) -> bool:
    """The row is his, of the piece's table, and still inside the piece's conditions."""
    src = piece.get("source") or {}
    t = reads.table(src.get("table") or "")
    if t is None:
        return False
    try:
        found = table_query.select(t, table_query.clean_query(t, {"where": src.get("where") or []}), clean=True,
                              rows=reads.rows_of(t))
    except TableError:
        return False
    return any(r["id"] == row_id for r in found["rows"])


def _answered(row: Mapping[str, Any]) -> Dict[str, Any]:
    if row.get("state") == "running":
        return {"done": False, "running": True, "reply": _say("board_press_running")}
    return dict(row.get("outcome") or {})


def answer(user_id: str, board_id: str, press_id: str, yes: bool) -> Dict[str, Any]:
    """His yes or no to a held press: the yes runs the very call that was asked about, once, with
    the rows its question named; a no, or a yes past `HOLD_S`, lets it go and nothing runs. A
    second answer gives back the first one's outcome. Another user's press is not found."""
    presses = _coll(PRESSES)
    row = presses.find_one({"_id": press_id, "board": board_id}) if presses is not None else None
    if row is None:
        raise BoardError("missing", said="", boards="")
    if row.get("state") != "held":
        return _answered(row)
    at = row["at"] if row["at"].tzinfo else row["at"].replace(tzinfo=timezone.utc)
    late = _base.now() - at > timedelta(seconds=HOLD_S)
    state = "running" if yes and not late else "let_go" if yes else "no"
    # Its question goes with the claim: a yes sent twice hears «still on it», never the question again.
    claimed = presses.find_one_and_update({"_id": press_id, "state": "held"},
                                          {"$set": {"state": state}, "$unset": {"outcome": ""}},
                                          return_document=ReturnDocument.AFTER)
    if claimed is None:
        return _answered(presses.find_one({"_id": press_id}) or {})
    if state != "running":
        outcome = {"done": False, "reply": _say("board_press_late" if late else "board_press_no")}
    else:
        board = get(board_id) or {}
        label = next((b["button"]["label"] for b in buttons(board.get("spec") or {}) if b["piece"] == row["piece"]),
                     row.get("tool", ""))
        result, turn = _run(user_id, label, row["tool"], row.get("args") or {}, confirmed=True,
                            held_ids=list(row.get("ids") or []) or None)
        outcome = _outcome(result, turn, label)
        state = "yes"
        presses.update_one({"_id": press_id}, {"$set": {"turn": turn}})
    presses.update_one({"_id": press_id}, {"$set": {"state": state, "outcome": outcome}})
    return outcome
