"""Daily nudge: alternates a get-to-know-you question with an LLM agenda line, cached per day.

  GET  /api/daily-nudge         today's nudge
  POST /api/daily-nudge/answer  {qid, answer}
  POST /api/daily-nudge/skip    {qid}: not today, on any of his devices; it is asked again only
                                after the others

Her questions stop altogether with the `question` switch (`features/notify_prefs`): the agenda
line comes every day instead.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from flask import jsonify, request

from app.brain import lang
from app.api.auth_handlers import require_auth, require_tenant
from app.brain.persona import build_effective_persona, dialect_line, dialect_of
from app.brain.stm import recent_turns_for_user
from app.utils.tenant_db import scoped
from app.utils.time_awareness import parse_ts
from app.utils.time import USER_TZ
from app.utils.user_profiles import (
    active_user_profile_context,
    address_instruction,
    build_user_profile,
    current_user_id,
)

logger = logging.getLogger(__name__)

_COLL = "sandy_daily_nudge"

# Asked in order, every other day; each one's words are `lang` phrase `nudge_q_<id>`.
_QUESTIONS = ("unwind", "peak", "procrastinate", "important_person", "one_reminder", "hobby")

_AGENDA_INSTRUCTION = (
    "\n\nاكتبي إشعاراً يومياً واحداً قصيراً (جملة أو جملتين) بصوتك، ذكياً وغير "
    "مكرر أبداً. لو يوم المستخدم مضغوط (مهام كثيرة أو متأخرة) نبّهيه بلطف إنه ما "
    "يتقاعس وحمّسيه يبلّش؛ لو خفيف طمّنيه وشجّعيه ياخد نفَس. "
    "بلا قوائم ولا رموز نقطية — جملة طبيعية دافئة."
)
# The address line is added per call from the active profile (address_instruction).


def _today() -> str:
    return datetime.now(USER_TZ).strftime("%Y-%m-%d")


def _is_question_day() -> bool:
    """A question every other day; an agenda line on the days in between."""
    return datetime.now(USER_TZ).toordinal() % 2 == 0


def _wants_questions(uid: str) -> bool:
    from app.features import notify_prefs
    return bool(notify_prefs.get(uid)["question"])


def _next_question(uid: str) -> Optional[Dict[str, str]]:
    """The first he has neither answered nor skipped; then those he skipped, the oldest skip
    first. None once he skipped one today: another is not asked in its place."""
    from app.features import users_store
    answered, skipped = users_store.get_nudge_answers(uid), users_store.get_nudge_skips(uid)
    if _today() in skipped.values():
        return None
    left = sorted((q for q in _QUESTIONS if q not in answered), key=lambda q: skipped.get(q, ""))
    return {"id": left[0], "text": lang.say(f"nudge_q_{left[0]}")} if left else None


def _settled(uid: str, nudge: Dict[str, Any]) -> bool:
    """Whether today's question is done with, from any of his phones: answered, skipped, or
    her questions switched off."""
    from app.features import users_store
    if nudge.get("kind") != "question":
        return False
    qid = nudge.get("qid")
    return (qid in users_store.get_nudge_answers(uid)
            or users_store.get_nudge_skips(uid).get(qid) == _today() or not _wants_questions(uid))


def skip_today(mongo_db, uid: str) -> bool:
    """Skips the question she asks today, by talk; False when there is none to skip."""
    from app.features import users_store
    if not (_is_question_day() and _wants_questions(uid) and _next_question(uid)):
        return False            # asked first: today's nudge would be written by a model otherwise
    nudge = get_daily_nudge(mongo_db, uid)
    return nudge["kind"] == "question" and users_store.record_nudge_skip(uid, nudge["qid"], _today())


def _was_up_late(uid: str) -> bool:
    """True if the user's last message, on any channel, was 00:00–04:59 local and recent."""
    last = recent_turns_for_user(uid, limit=1)
    at = parse_ts(last[-1].get("timestamp")) if last else None
    if at is None:
        return False
    local = at.astimezone(USER_TZ)
    return local.hour < 5 and (datetime.now(USER_TZ) - local).total_seconds() < 18 * 3600


def _load_summary(uid: str) -> Dict[str, Any]:
    """Today's load (`day_brief.load`), and whether he was up late."""
    from app.features import day_brief
    return {**day_brief.load(), "late": _was_up_late(uid)}


def _generate_agenda(uid: str, summary: Dict[str, Any]) -> str:
    """LLM agenda line in the user's persona, with a template fallback."""
    load_line = (
        f"مهام نشطة: {summary['tasks']}، متأخرة: {summary['overdue']}، "
        f"تذكيرات: {summary['reminders']}."
    )
    titles = summary.get("titles") or []
    heavy = summary["overdue"] > 0 or (summary["tasks"] + summary["overdue"]) >= 4
    late = bool(summary.get("late"))
    try:
        from app.features.rules_store import rules_block
        system = (build_effective_persona(uid) + _AGENDA_INSTRUCTION + " " + lang.say("nudge_write_in")
                  + "\n" + address_instruction() + "\n" + rules_block(uid)
                  + "\n" + dialect_line(uid))
        user = load_line + (" أبرز العناوين: " + "؛ ".join(titles) if titles else "")
        if late:
            user += (
                " (ملاحظة: كان ساهر لوقت متأخر مبارح — ابدئي بصباح دافئ واسأليه "
                "بلطف كيف نام وكيف حاله بعد السهر قبل ما تحكي عن المهام.)"
            )
        from app.brain import background

        result = background.call("daily_nudge", [{"role": "system", "content": system},
                                                 {"role": "user", "content": user}],
                                 priority=background.BACKGROUND, user_id=uid,
                                 max_tokens=120)
        text = result if isinstance(result, str) else result.choices[0].message.content
        text = (text or "").strip()
        if text:
            return text
    except Exception as exc:  # noqa: BLE001
        logger.debug("[daily_nudge] LLM agenda failed, using fallback: %s", exc)

    greet = lang.say("nudge_greet_late" if late else "nudge_greet")
    if summary["tasks"] == 0 and summary["overdue"] == 0:
        return lang.say("nudge_free_day", greet=greet)
    lead = titles[0] if titles else lang.say("nudge_your_tasks")
    tone = lang.say("nudge_heavy" if heavy else "nudge_light")
    return lang.say("nudge_day", greet=greet, tone=tone, tasks=summary["tasks"],
                    reminders=summary["reminders"], lead=lead)


def get_daily_nudge(mongo_db, uid: str) -> Dict[str, Any]:
    """Today's nudge, generated once per day in the user's own language; needs the user's
    profile context. Shared with the push scheduler."""
    with lang.using(lang.for_user(uid)):
        return _daily_nudge(mongo_db, uid)


def _daily_nudge(mongo_db, uid: str) -> Dict[str, Any]:
    # bump=False: the nudge feeds nothing the persona cache is built from.
    coll = scoped(mongo_db, _COLL, bump=False)
    # Per language and dialect too: one changed today gets today's nudge in it.
    key = f"{uid}:{_today()}:{lang.current()}:{dialect_of(uid)}"
    if coll is not None:
        cached = coll.find_one({"_id": key})
        if cached and cached.get("nudge"):
            return {"kind": "none"} if _settled(uid, cached["nudge"]) else cached["nudge"]

    q = _next_question(uid) if _is_question_day() and _wants_questions(uid) else None
    if q is not None:
        nudge: Dict[str, Any] = {"kind": "question", "qid": q["id"], "text": q["text"]}
    else:
        nudge = {"kind": "agenda", "text": _generate_agenda(uid, _load_summary(uid))}

    if coll is not None:
        try:
            coll.update_one(
                {"_id": key},
                {"$set": {"nudge": nudge, "created_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("[daily_nudge] cache write failed: %s", exc)
    return nudge


def register_daily_nudge_api(app, mongo_db=None):
    if mongo_db is not None:
        try:
            mongo_db[_COLL].create_index(
                "created_at", expireAfterSeconds=60 * 60 * 24 * 3, background=True
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("[daily_nudge] index skipped: %s", exc)

    @app.route("/api/daily-nudge", methods=["GET"])
    @require_auth
    def api_daily_nudge(claims):
        with active_user_profile_context(build_user_profile(claims)):
            uid = current_user_id()
            if not uid:
                return jsonify({"kind": "none"}), 200
            return jsonify(get_daily_nudge(mongo_db, uid)), 200

    @app.route("/api/daily-nudge/answer", methods=["POST"])
    @require_tenant
    def api_daily_nudge_answer(claims):
        body = request.get_json(silent=True) or {}
        qid = str(body.get("qid") or "").strip()
        answer = str(body.get("answer") or "").strip()
        if not qid or not answer:
            return jsonify({"error": "bad_request"}), 400
        # Only a question she asks: the id becomes a field path in the profile.
        if qid not in _QUESTIONS:
            return jsonify({"error": "unknown_question"}), 400
        from app.features import users_store
        uid = current_user_id()
        ok = users_store.record_nudge_answer(uid, qid, answer) if uid else False
        return (jsonify({"ok": True}), 200) if ok else (jsonify({"error": "save_failed"}), 400)

    @app.route("/api/daily-nudge/skip", methods=["POST"])
    @require_tenant
    def api_daily_nudge_skip(claims):
        qid = str((request.get_json(silent=True) or {}).get("qid") or "").strip()
        if qid not in _QUESTIONS:       # the id becomes a field path in the profile
            return jsonify({"error": "unknown_question"}), 400
        from app.features import users_store
        if not users_store.record_nudge_skip(current_user_id(), qid, _today()):
            return jsonify({"error": "save_failed"}), 400
        return jsonify({"ok": True}), 200
