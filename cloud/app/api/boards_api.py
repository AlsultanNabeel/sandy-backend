"""His pages in the app, behind the `boards` switch (404 without it, like no such screen).

  GET    /api/boards                          {boards: [{id, title, icon, pieces, version, updated_at}]}
  GET    /api/boards/deleted                  {boards: [{id, title, icon, pieces, deleted_at, until}]}:
                                               those that can still come back, newest first
  POST   /api/boards/<id>/undelete            {board: its line in the list}: back as it was; the same
                                               again changes nothing; 409 when its title was taken since
  GET    /api/boards/<id>                     {board}: its description by names, each piece's
                                               `data` or `error`, and its `stamp`, also the ETag;
                                               `If-None-Match` with the same stamp is 304, no row read
  PATCH  /api/boards/<id>                     {title?, icon?, order?: [piece ids], drop?: [piece ids]}:
                                               a new version (`screen`), {board, undo}
  DELETE /api/boards/<id>                     soft, seven days: {ok, undo}
  GET    /api/boards/<id>/versions            {versions: [{version, at, reason, restored_from, pieces}]}
  GET    /api/boards/<id>/versions/<n>        {board}: that version, read only, with today's data
  POST   /api/boards/<id>/restore             {version}: a new version copied from it, {board, undo}
  POST   /api/boards/<id>/press               {press, piece, row?, version}: the button's tool
                                               through `tools.execute` (`board_press.press`)
  POST   /api/boards/<id>/press/<press>/yes   his yes to a held press; `/no` his no

There is no POST /api/boards: a page is made by talk only, so a description never comes from
outside the server except through a tool that goes through `clean_spec`. A refusal is
{error: its code, message: its sentence in his language}; another user's page or press is 404.
"""

from __future__ import annotations

import functools
import re
from typing import Any, Dict, Mapping, Optional

from flask import Response, jsonify, request

from app.api._common import flagged
from app.api.tables_api import _json
from app.blocks import _base, board_press, board_spec, board_view, boards, changes
from app.blocks.boards import BoardError
from app.brain import lang

_CLIENT_ID = re.compile(r"^[0-9a-f]{32}$")
_STATUS = {"not_found": 404, "busy": 503, "exists": 409, "changed": 409}


def _switched(view):
    """Runs in the caller's tenant, only for an account with the switch on."""
    @functools.wraps(view)
    def wrapped(*args, claims, **kwargs):
        try:
            return view(*args, claims=claims, **kwargs)
        except BoardError as exc:
            out: Dict[str, Any] = {"error": exc.code, "message": exc.message()}
            if exc.code == "changed":
                board = boards.get(kwargs.get("board_id", ""))
                if board is not None:
                    out["board"] = shown(board, claims["user_id"])
            return jsonify(out), _STATUS.get(exc.kind, 400)
    return flagged(boards.SWITCH)(wrapped)


def _app_piece(p: Mapping[str, Any]) -> Dict[str, Any]:
    """A piece as the app draws it: its button's label and look, never the call behind it."""
    out = {k: v for k, v in p.items() if k not in ("args", "tool")}
    if p.get("type") == "button":
        out["tool"] = p.get("tool")
    if isinstance(p.get("row_button"), Mapping):
        out["row_button"] = {k: v for k, v in p["row_button"].items() if k != "args"}
    return out


def shown(board: Mapping[str, Any], user_id: str, spec: Optional[Mapping[str, Any]] = None,
          stamp: Optional[str] = None) -> Dict[str, Any]:
    """A page for the app: by his names now, each piece with its data or error, and its stamp."""
    spec = spec or board["spec"]
    data = {d["id"]: d for d in board_view.resolve(board, user_id, spec)}
    pieces = [{**_app_piece(p), **{k: v for k, v in data.get(p["id"], {}).items() if k != "id"}}
              for p in board_spec.named(spec)["pieces"]]
    return _json({"id": board["id"], "title": spec.get("title"), "icon": spec.get("icon"),
                  "schema": spec.get("schema"), "version": board.get("current"),
                  "updated_at": board.get("updated_at"), "pieces": pieces,
                  "stamp": stamp or board_view.stamp(board, user_id, lang.current())})


def _line(b: Mapping[str, Any]) -> Dict[str, Any]:
    """A page in the list."""
    return _json({"id": b["id"], "title": b["title"], "icon": b["icon"], "pieces": len(b["spec"]["pieces"]),
                  "version": b["current"], "updated_at": b["updated_at"]})


def _board(board_id: str) -> Dict[str, Any]:
    b = boards.get(board_id)
    if b is None:
        raise BoardError("missing", said="", boards="")
    return b


def _body() -> Dict[str, Any]:
    body = request.get_json(silent=True)
    return body if isinstance(body, dict) else {}


def _recorded(label: str, fn):
    """``fn()`` kept under a turn of its own, so the app's «undo» (`POST /api/undo`) takes it back."""
    turn = _base.new_id()
    with changes.recording(turn):
        out = fn()
    return out, {"turn": turn, "label": f"«{label}»"}


def _ids(raw: Any) -> list:
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(x, str) for x in raw):
        raise BoardError("bad_value", part="pieces", piece=lang.say("board_piece_page"))
    return raw


def register_boards_api(app):
    @app.route("/api/boards", methods=["GET"])
    @_switched
    def api_boards_list(claims):
        return jsonify({"boards": [_line(b) for b in boards.all_boards()]}), 200

    @app.route("/api/boards/deleted", methods=["GET"])
    @_switched
    def api_boards_deleted(claims):
        return jsonify({"boards": [{**_line(b), **_json({"deleted_at": b["deleted_at"], "until": b["expire_at"]})}
                                   for b in boards.deleted()]}), 200

    @app.route("/api/boards/<board_id>/undelete", methods=["POST"])
    @_switched
    def api_board_undelete(board_id, claims):
        return jsonify({"board": _line(boards.get(board_id) or boards.undelete(board_id))}), 200

    @app.route("/api/boards/<board_id>", methods=["GET"])
    @_switched
    def api_board_get(board_id, claims):
        b = _board(board_id)
        stamp = board_view.stamp(b, claims["user_id"], lang.current())
        etag = f'"{stamp}"'
        if request.headers.get("If-None-Match") == etag:
            return Response(status=304, headers={"ETag": etag})
        out = jsonify({"board": shown(b, claims["user_id"], stamp=stamp)})
        out.headers["ETag"] = etag
        return out, 200

    @app.route("/api/boards/<board_id>", methods=["PATCH"])
    @_switched
    def api_board_patch(board_id, claims):
        b = _board(board_id)
        body = _body()
        spec = dict(b["spec"])
        pieces = [p for p in spec["pieces"] if p["id"] not in set(_ids(body.get("drop")))]
        order = _ids(body.get("order"))
        if order:
            rank = {pid: n for n, pid in enumerate(order)}
            pieces.sort(key=lambda p: rank.get(p["id"], len(rank)))
        new = {**spec, "pieces": pieces,
               **({"title": body["title"]} if "title" in body else {}),
               **({"icon": body["icon"]} if "icon" in body else {})}
        (after, _), undo = _recorded(b["title"], lambda: boards.save(board_id, new, reason="screen"))
        return jsonify({"board": shown(after, claims["user_id"]), "undo": undo}), 200

    @app.route("/api/boards/<board_id>", methods=["DELETE"])
    @_switched
    def api_board_delete(board_id, claims):
        b = _board(board_id)
        _, undo = _recorded(b["title"], lambda: boards.remove(board_id))
        return jsonify({"ok": True, "undo": undo}), 200

    @app.route("/api/boards/<board_id>/versions", methods=["GET"])
    @_switched
    def api_board_versions(board_id, claims):
        _board(board_id)
        return jsonify({"versions": _json(boards.versions(board_id))}), 200

    @app.route("/api/boards/<board_id>/versions/<int:n>", methods=["GET"])
    @_switched
    def api_board_version(board_id, n, claims):
        b = _board(board_id)
        old = boards.version(board_id, n)
        if old is None:
            raise BoardError("no_old_version", n=n)
        return jsonify({"board": {**shown(b, claims["user_id"], spec=old["spec"]), "version": n,
                                  "reason": old.get("reason"), "at": _json(old.get("at"))}}), 200

    @app.route("/api/boards/<board_id>/restore", methods=["POST"])
    @_switched
    def api_board_restore(board_id, claims):
        b = _board(board_id)
        version = _body().get("version")
        if isinstance(version, bool) or not isinstance(version, int):
            raise BoardError("bad_value", part="version", piece=lang.say("board_piece_page"))
        (after, _, _), undo = _recorded(b["title"], lambda: boards.restore(board_id, to_version=version))
        return jsonify({"board": shown(after, claims["user_id"]), "undo": undo}), 200

    @app.route("/api/boards/<board_id>/press", methods=["POST"])
    @_switched
    def api_board_press(board_id, claims):
        body = _body()
        press_id, piece = body.get("press"), body.get("piece")
        row, version = body.get("row"), body.get("version")
        if not isinstance(press_id, str) or not _CLIENT_ID.match(press_id) or not isinstance(piece, str) \
                or (row is not None and not isinstance(row, str)) \
                or (version is not None and (isinstance(version, bool) or not isinstance(version, int))):
            raise BoardError("bad_value", part="press", piece=lang.say("board_piece_button"))
        outcome = board_press.press(claims["user_id"], board_id, press_id, piece, row, version)
        return _answered(board_id, outcome, claims)

    @app.route("/api/boards/<board_id>/press/<press_id>/<answer>", methods=["POST"])
    @_switched
    def api_board_press_answer(board_id, press_id, answer, claims):
        if answer not in ("yes", "no"):
            return jsonify({"error": "not_found"}), 404
        outcome = board_press.answer(claims["user_id"], board_id, press_id, answer == "yes")
        return _answered(board_id, outcome, claims)


def _answered(board_id: str, outcome: Dict[str, Any], claims) -> Any:
    out = dict(outcome)
    board = boards.get(board_id)
    if board is not None and not out.get("held"):
        out["board"] = shown(board, claims["user_id"])
    return jsonify(_json(out)), 200
