"""The app's People screen (phase nine, `features/people_store`), behind the ``people`` switch
(404 without it, like no such screen):

  GET    /api/people          {people: [person], max}
  POST   /api/people          {name, relation?, work?, note?}: 201 {person}; 400 empty | too_long;
                              409 full | ambiguous (two of that name: edit the one he means)
  GET    /api/people/<id>     {person}
  PATCH  /api/people/<id>     {name?, relation?, work?, notes?: [..]}: {person}
  DELETE /api/people/<id>     204

person = {id, name, relation, work, notes, last: {at, about, via} | null, mentions, updated_at}.
The screen is his own: what he writes there needs no other yes. Every route is the caller's own
tenant; another account's person is 404. A refusal's message is `lang.say`, in his language.
"""
from __future__ import annotations

import functools
from datetime import datetime, timezone
from typing import Any, Dict

from flask import jsonify, request

from app.api.auth_handlers import require_tenant
from app.brain import lang
from app.features import people_store as P

_ERRORS = {"empty": 400, "too_long": 400, "full": 409, "ambiguous": 409, "busy": 503}


def _switched(view):
    @functools.wraps(view)
    def wrapped(*args, claims, **kwargs):
        if not P.offered(claims.get("user_id") or ""):
            return jsonify({"error": "not_found"}), 404
        return view(*args, claims=claims, **kwargs)
    return require_tenant(wrapped)


def _iso(value: Any) -> str:
    if not isinstance(value, datetime):
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _person(p: Dict[str, Any]) -> Dict[str, Any]:
    last = p.get("last")
    return {"id": p["id"], "name": p["name"], "relation": p["relation"], "work": p["work"],
            "notes": p["notes"], "mentions": p["mentions"], "updated_at": _iso(p.get("updated_at")),
            "last": {"at": _iso(last.get("at")), "about": last.get("about") or "",
                     "via": last.get("via") or ""} if last else None}


def _refused(exc: P.Refused):
    slots = {"n": lang.number(P.MAX_PEOPLE)} if exc.code == "full" else {
        k: v for k, v in exc.slots.items() if k != "candidates"}
    message = lang.say(f"person_{exc.code}", **slots) if exc.code != "ambiguous" else lang.say("choice_question")
    return jsonify({"error": exc.code, "message": message}), _ERRORS.get(exc.code, 400)


def _missing():
    return jsonify({"error": "not_found"}), 404


def register_people_api(app):
    @app.route("/api/people", methods=["GET"])
    @_switched
    def api_people(claims):
        return jsonify({"people": [_person(p) for p in P.listed()], "max": P.MAX_PEOPLE}), 200

    @app.route("/api/people", methods=["POST"])
    @_switched
    def api_person_add(claims):
        body = request.get_json(silent=True) or {}
        try:
            person = P.note(str(body.get("name") or ""), relation=str(body.get("relation") or ""),
                            work=str(body.get("work") or ""), note_text=str(body.get("note") or ""),
                            via="app")
        except P.Refused as exc:
            return _refused(exc)
        return jsonify({"person": _person(person)}), 201

    @app.route("/api/people/<person_id>", methods=["GET"])
    @_switched
    def api_person(claims, person_id):
        person = P.get(person_id)
        return (jsonify({"person": _person(person)}), 200) if person else _missing()

    @app.route("/api/people/<person_id>", methods=["PATCH"])
    @_switched
    def api_person_edit(claims, person_id):
        body = request.get_json(silent=True) or {}
        fields = {k: body[k] for k in ("name", "relation", "work", "notes") if k in body}
        if "notes" in fields and not isinstance(fields["notes"], list):
            return jsonify({"error": "bad_notes"}), 400
        try:
            person = P.edit(person_id, fields)
        except P.Refused as exc:
            return _refused(exc)
        return (jsonify({"person": _person(person)}), 200) if person else _missing()

    @app.route("/api/people/<person_id>", methods=["DELETE"])
    @_switched
    def api_person_delete(claims, person_id):
        return ("", 204) if P.forget(person_id) else _missing()
