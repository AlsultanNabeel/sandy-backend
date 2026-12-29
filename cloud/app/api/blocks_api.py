"""REST over the three blocks and the kinds table (rebuild phase 3; §2.9, §2.12).

  GET/POST /api/entries     PATCH/DELETE /api/entries/<id>     the log
  GET/POST /api/items       PATCH/DELETE /api/items/<id>       the lists
  GET/POST /api/schedules   PATCH/DELETE /api/schedules/<id>   anything that fires
  GET  /api/kinds           the kinds table, so the app builds its screens from it
  POST /api/summary         {period, focus?} -> {text}
  GET  /api/stats           My Life's numbers: entries per day (30), this month's totals
  POST /api/budget          {amount}: the monthly spending limit (0 removes it)
  POST /api/currency        {currency}: what his spending is counted in (ISO code; "" is none)

A POST may carry its own ``id`` (32 hex): the app makes rows offline and sends them
later, so the id it already uses must stay, and a resent POST must not double the row.

Every route runs in the caller's tenant (`require_tenant`); the block stores'
tenant-scoped handles do the isolation. A bad input is 400 with error + message.
"""

from __future__ import annotations

import functools
import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Mapping, Optional

from flask import jsonify, request
from pymongo.errors import DuplicateKeyError

from app.api import answer_places
from app.api._common import iso
from app.utils.ltm_crypto import decrypt_field, encrypt_field
from app.api.auth_handlers import require_auth, require_tenant
from app.api.metering import limit_response, paid_extra_or_error
from app.blocks import _base, changes, entries, habits, items, schedules, tasks
from app.blocks.kinds import KINDS, LIST, LOG, SCHEDULE, KindError, get_kind
from app.blocks.table_fields import TableError
from app.brain import summary
from app.brain.lang import say
from app.config import ROUTE_BUDGET_S
from app.brain.categorize import categorize_later
from app.brain import when as W
from app.brain.repeats import recurrence_rule
from app.features import money, trace_store, users_store
from app.utils.thread_pool import at_once
from app.utils.user_profiles import current_user_id

MAX_TEXT_CHARS = 2000
MAX_DATA_CHARS = 8000
DEFAULT_LIMIT = 100
# The runner owns sent/failed; the app may only re-arm or cancel.
APP_STATUSES = ("pending", "cancelled")
MAX_SNOOZE_MIN = 24 * 60
MAX_ARMED = 500

_TYPE_NAMES = {str: "string", int: "int", float: "number", bool: "bool",
               list: "list", dict: "object", datetime: "datetime"}


class _Invalid(Exception):
    def __init__(self, code: str, status: int = 400):
        super().__init__(code)
        self.code, self.status = code, status


def _refuse(code: str, status: int = 400):
    return jsonify({"error": code, "message": say(f"blocks_{code}")}), status


def _answers_invalid(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        try:
            return view(*args, **kwargs)
        except _Invalid as exc:
            return _refuse(exc.code, exc.status)
        except KindError:
            return _refuse("invalid_kind")
        except DuplicateKeyError:
            return _refuse("id_taken", 409)
        except TableError as exc:  # an undo that would pass his tables' limits, in his language
            return jsonify({"error": exc.code, "message": exc.message()}), 409
    return wrapped


# ── input ────────────────────────────────────────────────────────────────────

def _body() -> Dict[str, Any]:
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise _Invalid("invalid_body")
    return body


def _text(value: Any, *, required: bool) -> Optional[str]:
    if value is None and not required:
        return None
    if not isinstance(value, str) or (required and not value.strip()):
        raise _Invalid("text_required")
    if len(value) > MAX_TEXT_CHARS:
        raise _Invalid("text_too_long")
    return value.strip()


def _sound(data: Mapping[str, Any]) -> None:
    if isinstance(data.get("amount"), (int, float)) and not money.sound(data["amount"]):
        raise _Invalid("invalid_amount")


def _priced(data: Optional[Dict[str, Any]], at: Optional[datetime]) -> Optional[Dict[str, Any]]:
    """An expense's data with its money worked out (`features/money`): never saved with no currency."""
    data = {k: v for k, v in (data or {}).items() if k not in ("paid", "paid_currency", "rate")}
    code = data.pop("currency", "")
    if code and not users_store.is_currency(code):
        raise _Invalid("invalid_currency")
    if data.get("amount") is None:
        return data
    _sound(data)
    uid = current_user_id()
    mine = users_store.get_currency(uid)
    if not mine:
        if not code:
            raise _Invalid("currency_needed")
        if not money.choose(uid, code):
            raise _Invalid("not_saved", 503)
        mine = code
    return {**data, **money.valued(data.pop("amount"), code or mine, mine, money.day_of(at))}


def _his_value(data: Dict[str, Any], before: Mapping[str, Any], at: Any) -> Dict[str, Any]:
    """An amount he changed on the card of an expense paid in another currency is his own word for
    its value: what he paid stays, and no rate made it. A card the phone has not refreshed since it
    was logged still holds what he paid alone."""
    mine, code = users_store.get_currency(current_user_id()), money.code(data.get("currency"))
    if mine and code not in ("", mine) and not data.get("paid_currency") and data.get("amount") is not None:
        rest = {k: v for k, v in data.items() if k not in money.FIELDS}
        return {**rest, **money.valued(data["amount"], code, mine, money.day_of(at))}
    if data.get("paid_currency") and mine and data.get("amount") not in (None, before.get("amount")):
        data = {**{k: v for k, v in data.items() if k != "rate"}, "currency": mine}
    return data


_CLIENT_ID = re.compile(r"^[0-9a-f]{32}$")


def _client_id(body: Mapping[str, Any]) -> Optional[str]:
    """The app's own id for a new row, or None to let the store make one."""
    value = body.get("id")
    if value in (None, ""):
        return None
    if not isinstance(value, str) or not _CLIENT_ID.match(value):
        raise _Invalid("invalid_id")
    return value


def _new_text(body: Mapping[str, Any]) -> Optional[str]:
    """A PATCH's text: absent leaves it, present must not be empty."""
    return _text(body["text"], required=True) if "text" in body else None


def _when(value: Any, *, end: bool = False) -> Optional[datetime]:
    """ISO date/datetime; naive counts as the user's zone. ``end``: a bare date covers its day."""
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise _Invalid("invalid_date")
    dt = W.parse_bound(value, end=end)
    if dt is None:
        raise _Invalid("invalid_date")
    return dt


def _data(block: str, name: str, value: Any) -> Optional[Dict[str, Any]]:
    """The kind's ``data``, with its datetime fields read from ISO strings."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise _Invalid("invalid_kind")
    if len(json.dumps(value, ensure_ascii=False, default=str)) > MAX_DATA_CHARS:
        raise _Invalid("data_too_big")
    row = get_kind(block, name)
    if row is None:
        raise _Invalid("invalid_kind")
    out = dict(value)
    for key, typ in row.fields.items():
        if typ is datetime and isinstance(out.get(key), str):
            out[key] = _when(out[key])
    return out


def _limit() -> int:
    raw = request.args.get("limit", "")
    if not raw:
        return DEFAULT_LIMIT
    try:
        n = int(raw)
    except ValueError:
        raise _Invalid("invalid_limit") from None
    if n < 1:
        raise _Invalid("invalid_limit")
    return n


def _cursor(raw: Optional[str]):
    """`next` from the page before → ``(created_at, id)``; a malformed one is a 400."""
    if not raw:
        return None
    at, sep, row_id = str(raw).partition("|")
    try:
        when = datetime.fromisoformat(at)
    except ValueError:
        raise _Invalid("invalid_cursor") from None
    if not sep or not row_id:
        raise _Invalid("invalid_cursor")
    return when, row_id


def _flag(value: Any) -> Optional[bool]:
    if value is None or isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("true", "1"):
        return True
    if text in ("false", "0"):
        return False
    raise _Invalid("invalid_done")


# ── output ───────────────────────────────────────────────────────────────────

def _plain(value: Any) -> Any:
    if isinstance(value, datetime):
        return W.iso(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _shown(row: Optional[Mapping[str, Any]], extra_key: str) -> Optional[Dict[str, Any]]:
    """JSON-ready row; an encrypted text (``<extra_key>.encrypted``) is decrypted for its owner."""
    if row is None:
        return None
    out = _plain(dict(row))
    if (row.get(extra_key) or {}).get("encrypted"):
        out["text"] = decrypt_field(row.get("text", ""))
    return out


def _sealed(text: str) -> tuple:
    """(stored text, encrypted?) — plaintext when no key is configured."""
    sealed = encrypt_field(text)
    return sealed, sealed != text


def _saved(new_id: str, getter, extra_key: str):
    if not new_id:
        raise _Invalid("not_saved", 503)
    return jsonify({"ok": True, "id": new_id, "item": _shown(getter(new_id), extra_key)}), 200


def _off_her_face(schedule_id: str) -> None:
    """A reminder he is done with on the phone comes off his robot's face too."""
    # Import here: the runner's robot path pulls in the device stack (C9).
    from app.services import schedule_runner
    schedule_runner.take_off_face(schedule_id)


def _found(ok: bool, row_id: str, getter, extra_key: str):
    if not ok:
        raise _Invalid("not_found", 404)
    return jsonify({"ok": True, "item": _shown(getter(row_id), extra_key)}), 200


# ── routes ───────────────────────────────────────────────────────────────────

def _kind_row(k) -> Dict[str, Any]:
    return {"name": k.name, "block": k.block, "labels": {"ar": k.ar, "en": k.en},
            "icon": k.icon, "prefix": k.name.endswith(":"),
            "fields": {f: _TYPE_NAMES.get(t, "string") for f, t in k.fields.items()}}


def register_blocks_api(app):
    @app.route("/api/kinds", methods=["GET"])
    @require_auth
    def api_kinds(claims):
        return jsonify({"kinds": [_kind_row(k) for k in KINDS]}), 200

    # ── entries (log) ────────────────────────────────────────────────────────
    @app.route("/api/entries", methods=["GET"])
    @require_tenant
    @_answers_invalid
    def api_entries_list(claims):
        rows = entries.list_entries(request.args.get("kind") or None,
                                    since=_when(request.args.get("since")),
                                    until=_when(request.args.get("until"), end=True),
                                    text=request.args.get("q", "")[:MAX_TEXT_CHARS],
                                    # Chat summaries are Sandy's memory, most of the log by
                                    # count; the user's log shows them only when asked by kind.
                                    exclude=("summary",),
                                    limit=_limit())
        return jsonify({"items": [_shown(r, "data") for r in rows]}), 200

    @app.route("/api/entries", methods=["POST"])
    @require_tenant
    @_answers_invalid
    def api_entries_add(claims):
        body = _body()
        cid = _client_id(body)
        if cid and entries.get(cid):
            return _saved(cid, entries.get, "data")  # sent twice: already here
        kind = str(body.get("kind") or "")
        text = _text(body.get("text"), required=True)
        data = _data(LOG, kind, body.get("data"))
        if kind == "expense":
            data = _priced(data, _when(body.get("at")))
        new_id = entries.add(kind, text, data, at=_when(body.get("at")), source="app", doc_id=cid)
        # The answer is the row as saved, read before the background category can land.
        out = _saved(new_id, entries.get, "data")
        categorize_later(new_id, kind, text, data)
        return out

    @app.route("/api/stats", methods=["GET"])
    @require_tenant
    @_answers_invalid
    def api_stats(claims):
        """My Life's numbers over the whole log (not the newest page the app holds): this
        month's spending in all and per category, his limit and currency, and habit progress."""
        mine = users_store.get_currency(current_user_id())
        out, kept = (f.result() for f in at_once(lambda: entries.stats(currency=mine), habits.progress))
        money.settle_later(current_user_id())
        out["budget"] = users_store.get_budget(current_user_id())
        out["currency"] = mine
        out["habit_progress"] = kept
        return jsonify(out), 200

    @app.route("/api/undo", methods=["POST"])
    @require_tenant
    @_answers_invalid
    def api_undo(claims):
        """{turn}: the «تراجع» under a reply puts back what that reply deleted or changed
        (`blocks.changes`); 404 when nothing of it is left to put back, 409 when it would
        pass his tables' limits (`table_versions.undo_room`)."""
        turn = str(_body().get("turn") or "")
        if not turn:
            raise _Invalid("invalid_turn")
        picked = changes.of_turn(turn)
        if not picked:
            raise _Invalid("nothing_to_undo", 404)
        # `said`: the line the app shows under the message, in his language: what was taken
        # out is back, or (when the turn only added) what it added is gone.
        only_added = all(c.get("op") == "created" for c in picked)
        said = say("undo_said_removed" if only_added else "undo_said_back")
        names = list(dict.fromkeys(decrypt_field(c.get("label") or "") for c in picked))
        # On the trace as her own undo is, so «شو آخر شي عملتيه؟» knows of it (`features/self_state`).
        trace = trace_store.Trace(current_user_id(), "board")
        done = changes.undo(picked)
        if not done:   # each was changed again since: nothing is back, and none is said to be
            raise _Invalid("nothing_to_undo", 404)
        trace.add_tool("undo", {}, {"ok": bool(done), "reply": f"{said}: " + "، ".join(n for n in names[:3] if n)})
        trace.finish(reply=said, routed_by="undo")
        return jsonify({"ok": True, "undone": done, "said": said}), 200

    @app.route("/api/budget", methods=["POST"])
    @require_tenant
    @_answers_invalid
    def api_budget(claims):
        """{amount}: the monthly spending limit; 0 removes it."""
        amount = _body().get("amount")
        if not money.sound(amount) and money.number(amount) != 0:
            raise _Invalid("invalid_amount")
        if not users_store.set_budget(current_user_id(), float(amount)):
            raise _Invalid("not_saved", 503)
        return jsonify({"ok": True, "budget": float(amount)}), 200

    @app.route("/api/currency", methods=["POST"])
    @require_tenant
    @_answers_invalid
    def api_currency(claims):
        """{currency}: the ISO code his spending is counted in; "" is none."""
        code = _body().get("currency")
        if not users_store.is_currency(code):
            raise _Invalid("invalid_currency")
        if not money.choose(current_user_id(), code):
            raise _Invalid("not_saved", 503)
        return jsonify({"ok": True, "currency": code}), 200

    @app.route("/api/entries/<entry_id>", methods=["PATCH"])
    @require_tenant
    @_answers_invalid
    def api_entries_update(claims, entry_id):
        body = _body()
        current = entries.get(entry_id)
        if current is None:
            raise _Invalid("not_found", 404)
        text, embed = _new_text(body), True
        if text is not None and (current.get("data") or {}).get("encrypted"):
            # Re-seal it, and never embed what is kept encrypted.
            text, embed = _sealed(text)[0], False
        data = _data(LOG, current["kind"], body.get("data"))
        if data is not None and current["kind"] == "expense":
            if data.get("amount") != (current.get("data") or {}).get("amount"):
                _sound(data)
            data = _his_value(data, current.get("data") or {}, current.get("at"))
        ok = entries.update(entry_id, text=text, data=data, at=_when(body.get("at")), embed=embed)
        out = _found(ok, entry_id, entries.get, "data")
        if data is not None:
            categorize_later(entry_id, current["kind"], text or current.get("text") or "", data)
        return out

    @app.route("/api/entries/<entry_id>", methods=["DELETE"])
    @require_tenant
    @_answers_invalid
    def api_entries_delete(claims, entry_id):
        return _found(entries.delete(entry_id), entry_id, lambda _i: None, "data")

    # ── items (lists) ────────────────────────────────────────────────────────
    @app.route("/api/items", methods=["GET"])
    @require_tenant
    @_answers_invalid
    def api_items_list(claims):
        """A page of rows: an open list oldest first, the done half newest first. `next` is
        there when more follow; pass it back as `cursor`."""
        done = _flag(request.args.get("done"))
        order = "newest" if done else "created"
        limit = _limit()
        rows = items.list_items(request.args.get("list") or None, done=done,
                                text=request.args.get("q", "")[:MAX_TEXT_CHARS],
                                order=order, limit=limit, paged=True,
                                after=_cursor(request.args.get("cursor")),
                                visible=request.args.get("all") != "1")
        out: Dict[str, Any] = {"items": [_shown(r, "data") for r in rows]}
        if len(rows) == min(limit, _base.MAX_LIMIT):
            last = rows[-1]
            out["next"] = f"{iso(last.get('created_at'))}|{last['id']}"
        return jsonify(out), 200

    @app.route("/api/items/hide-done", methods=["POST"])
    @require_tenant
    @_answers_invalid
    def api_items_hide_done(claims):
        """{list}: «فضّي اللي تمّ», its done items hidden now and kept with their dates."""
        name = str(_body().get("list") or "")
        if not name:
            raise _Invalid("list_required")
        return jsonify({"ok": True, "hidden": items.hide_done(name)}), 200

    @app.route("/api/items/lists", methods=["GET"])
    @require_tenant
    @_answers_invalid
    def api_items_lists(claims):
        """Every list the user has rows in (a list's name is not on its first page)."""
        return jsonify({"lists": items.list_names()}), 200

    @app.route("/api/items", methods=["POST"])
    @require_tenant
    @_answers_invalid
    def api_items_add(claims):
        body = _body()
        cid = _client_id(body)
        if cid and items.get(cid):
            return _saved(cid, items.get, "data")
        name = str(body.get("list") or "")
        text = _text(body.get("text"), required=True)
        new_id = items.add(name, text, _data(LIST, name, body.get("data")),
                           done=bool(_flag(body.get("done"))), due=_when(body.get("due")),
                           priority=_text(body.get("priority"), required=False) or "",
                           doc_id=cid)
        return _saved(new_id, items.get, "data")

    @app.route("/api/items/<item_id>", methods=["PATCH"])
    @require_tenant
    @_answers_invalid
    def api_items_update(claims, item_id):
        body = _body()
        current = items.get(item_id)
        if current is None:
            raise _Invalid("not_found", 404)
        extra: Dict[str, Any] = {}
        if "due" in body:
            extra["due"] = _when(body["due"])  # null clears it
        ok = items.update(item_id, text=_new_text(body),
                          done=_flag(body.get("done")),
                          priority=_text(body.get("priority"), required=False),
                          data=_data(LIST, current["list"], body.get("data")),
                          tick=_client_id({"id": body.get("tick")}) or "", **extra)
        return _found(ok, item_id, items.get, "data")

    @app.route("/api/items/<item_id>", methods=["DELETE"])
    @require_tenant
    @_answers_invalid
    def api_items_delete(claims, item_id):
        return _found(items.delete(item_id), item_id, lambda _i: None, "data")

    # ── schedules ────────────────────────────────────────────────────────────
    def _rule(value: Any) -> Optional[str]:
        if value is None:
            return None
        rule = recurrence_rule(value if isinstance(value, str) else "?")
        if rule is None:
            raise _Invalid("invalid_recurrence")
        return rule

    def _a_task_hidden(row: Optional[Dict[str, Any]]) -> bool:
        """A task's row answers here only for an account with the tasks switch on, as the
        Tasks screen does (`api/tasks_api.py`)."""
        from app.utils import flags
        return bool(row) and row.get("kind") == tasks.KIND and not flags.on(
            tasks.SWITCH, str(current_user_id() or ""))

    def _future(value: Any) -> datetime:
        if value in (None, ""):
            raise _Invalid("fire_at_required")
        fire_at = _when(value)
        if fire_at <= datetime.now(timezone.utc):
            raise _Invalid("fire_at_in_past")
        return fire_at

    @app.route("/api/schedules", methods=["GET"])
    @require_tenant
    @_answers_invalid
    def api_schedules_list(claims):
        status = request.args.get("status") or None
        if status is not None and status not in schedules.STATUSES:
            raise _Invalid("invalid_status")
        rows = schedules.list_schedules(request.args.get("kind") or None, status=status,
                                        since=_when(request.args.get("from")),
                                        until=_when(request.args.get("to"), end=True),
                                        limit=_limit())
        return jsonify({"items": [_shown(r, "payload") for r in rows]}), 200

    @app.route("/api/schedules", methods=["POST"])
    @require_tenant
    @_answers_invalid
    def api_schedules_add(claims):
        body = _body()
        cid = _client_id(body)
        if cid and schedules.get(cid):
            return _saved(cid, schedules.get, "payload")
        kind = str(body.get("kind") or "")
        if kind in ("task", "weekly_summary"):
            # Made only through its tool, after the user's yes (`blocks/tasks.py`), or its own
            # setting (`features/weekly_summary.py`).
            raise _Invalid("invalid_kind")
        text = _text(body.get("text"), required=True)
        payload = _data(SCHEDULE, kind, body.get("payload")) or {}
        fire_at = _future(body.get("fire_at"))
        rule = _rule(body.get("recurrence")) or ""
        if kind == "message_to_future_self":
            # Sealed at rest: only its owner reads it back.
            text, payload["encrypted"] = _sealed(text)
        new_id = schedules.add(kind, text, fire_at, payload, recurrence=rule, doc_id=cid)
        return _saved(new_id, schedules.get, "payload")

    @app.route("/api/schedules/<schedule_id>", methods=["PATCH"])
    @require_tenant
    @_answers_invalid
    def api_schedules_update(claims, schedule_id):
        body = _body()
        current = schedules.get(schedule_id)
        if current is None or _a_task_hidden(current):
            raise _Invalid("not_found", 404)
        status = body.get("status")
        if status is not None and status not in APP_STATUSES:
            raise _Invalid("invalid_status")
        text = _new_text(body)
        payload = _data(SCHEDULE, current["kind"], body.get("payload"))
        was_sealed = (current.get("payload") or {}).get("encrypted")
        if payload is not None and was_sealed:
            payload.setdefault("encrypted", True)
        if text is not None and was_sealed:
            text = _sealed(text)[0]
        fire_at = _future(body["fire_at"]) if "fire_at" in body else None
        ok = schedules.update(schedule_id, text=text, fire_at=fire_at,
                              recurrence=_rule(body.get("recurrence")),
                              payload=payload, status=status)
        if ok and status == "cancelled" and current["kind"] == "reminder":
            _off_her_face(schedule_id)   # done on the phone
        return _found(ok, schedule_id, schedules.get, "payload")

    @app.route("/api/schedules/armed", methods=["POST"])
    @require_tenant
    @_answers_invalid
    def api_schedules_armed(claims):
        """{token, ids, once?}: the phone with this push token has these reminders scheduled
        itself, and no others; the runner pushes it none of them, and of a repeat in `once`
        only its next ring (`schedules.arm`)."""
        body = _body()
        token, ids, once = body.get("token"), body.get("ids"), body.get("once", [])
        if (not isinstance(token, str) or not isinstance(ids, list) or len(ids) > MAX_ARMED
                or not all(isinstance(i, str) for i in ids)
                or not isinstance(once, list) or not all(isinstance(i, str) for i in once)):
            raise _Invalid("invalid_body")
        from app.features import push_tokens_store
        if token not in push_tokens_store.tokens_for_user(str(current_user_id() or "")):
            raise _Invalid("unknown_token")
        return jsonify({"ok": True, "armed": schedules.arm(token, ids, once)}), 200

    @app.route("/api/schedules/<schedule_id>/snooze", methods=["POST"])
    @require_tenant
    @_answers_invalid
    def api_schedules_snooze(claims, schedule_id):
        """{minutes} (1–1440), {id} for a repeat's copy when the phone names it (a resend
        answers the copy already made): ring it again that long from now, or at {fire_at},
        the moment the phone itself rings it (a tap sent hours late). One already past rang
        on the phone: nothing is set again. Answers the row that will ring."""
        body = _body()
        minutes = body.get("minutes")
        if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= MAX_SNOOZE_MIN:
            raise _Invalid("invalid_minutes")
        cid = _client_id(body)
        if cid and schedules.get(cid):
            return _saved(cid, schedules.get, "payload")
        current = schedules.get(schedule_id)
        if current is None or current.get("kind") != "reminder" or current.get("status") == "cancelled":
            raise _Invalid("not_found", 404)
        now = datetime.now(timezone.utc)
        at = _when(body.get("fire_at")) or now + timedelta(minutes=minutes)
        if at <= now:
            _off_her_face(schedule_id)
            return _found(True, schedule_id, schedules.get, "payload")
        if at > now + timedelta(minutes=MAX_SNOOZE_MIN):
            raise _Invalid("invalid_date")
        rings = schedules.snooze(current, at, copy_id=cid)
        if not rings:
            raise _Invalid("not_saved", 503)
        _off_her_face(schedule_id)
        return _saved(rings, schedules.get, "payload")

    @app.route("/api/schedules/<schedule_id>/seen", methods=["POST"])
    @require_tenant
    @_answers_invalid
    def api_schedules_seen(claims, schedule_id):
        """Done on a repeat's banner: the series stays, only this ring is over, so it comes
        off his robot's face (`take_off_face`) and the row is left as it is."""
        current = schedules.get(schedule_id)
        if current is None or current.get("kind") != "reminder":
            raise _Invalid("not_found", 404)
        _off_her_face(schedule_id)
        from app.features import new_look
        new_look.show("reminder_done", wall_too=True)
        return jsonify({"ok": True}), 200

    @app.route("/api/schedules/<schedule_id>", methods=["DELETE"])
    @require_tenant
    @_answers_invalid
    def api_schedules_delete(claims, schedule_id):
        current = schedules.get(schedule_id)
        if _a_task_hidden(current):
            raise _Invalid("not_found", 404)
        if current and current.get("kind") == tasks.KIND:
            # What it saw and its results go with it (`tasks.remove`).
            return _found(tasks.remove(schedule_id), schedule_id, lambda _i: None, "payload")
        ok = schedules.delete(schedule_id)
        if ok and current and current.get("kind") == "reminder":
            _off_her_face(schedule_id)
        return _found(ok, schedule_id, lambda _i: None, "payload")

    # ── summary ──────────────────────────────────────────────────────────────
    @app.route("/api/summary", methods=["POST"])
    @require_tenant
    @answer_places.made
    @_answers_invalid
    def api_summary(claims):
        body = _body()
        period = str(body.get("period") or "")
        if period not in W.PERIODS:
            raise _Invalid("invalid_period")
        focus = _text(body.get("focus"), required=False) or ""
        code = paid_extra_or_error(claims["role"], str(claims["user_id"]))
        if code:
            return jsonify(limit_response(code)), 429
        # Answered in one piece: the model's chain is kept under Heroku's 30 s (H12).
        result = summary.summarize_text(str(current_user_id() or ""), period, focus,
                                        deadline=time.monotonic() + ROUTE_BUDGET_S)
        if not result["ok"]:
            raise _Invalid("summary_failed", 503)
        return jsonify({"ok": True, "text": result["text"], "count": result["count"]}), 200
