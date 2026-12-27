"""Background work's brain tools (phase nine): `work_later` begins a job and answers at once in
the code's own words, `job_stop` stops one («وقّفي المقارنة»). In the chat and on the call.

A job only reads (`features/jobs`), so it asks no question. Offered only with the ``jobs``
switch on (`tools._switched`); `prompt_rules.JOBS_RULE` says when to use it.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.features import jobs

logger = logging.getLogger(__name__)

_S = {"type": "string"}

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "work_later",
     "description": ("اشتغلي بالخلفية على طلب طويل بدّه كذا مصدر أو كذا صفحة («قارنيلي بين…»، «لخّصيلي "
                     "هالمواقع»، «خبّريني لما تخلصي»، «compare … and let me know»). بترجع فوراً، والنتيجة "
                     "بتوصله لحالها. مش لسؤال سريع (الطقس، بحث واحد). request: طلبه كامل بكلامه؛ title: "
                     "اسم قصير بلغته."),
     "parameters": {"type": "object", "properties": {
         "request": {**_S, "description": "طلبه كامل، بكلامه"},
         "title": {**_S, "description": "اسم قصير للشغلة بلغته («مقارنة الأسعار»)"}},
         "required": ["request", "title"]}},
    {"name": "job_stop",
     "description": "وقّفي شغل بالخلفية («وقّفي المقارنة»، «stop the comparison»): بالرقم أو بالاسم.",
     "parameters": {"type": "object", "properties": {
         "id": {**_S, "description": "رقم الشغلة من «وضعه هلأ»"},
         "match_text": {**_S, "description": "اسمها بكلامه"}}, "required": []}},
]
NAMES = tuple(s["name"] for s in SCHEMAS)


def offered(user_id: str) -> bool:
    return jobs.offered(user_id)


def work_later(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    from app.features import stop_all
    if not offered(ctx.user_id):
        return refused("background work is not on for this account", reply=lang.say("job_off"))
    request = str(args.get("request") or "").strip() or ctx.message.strip()
    if not request:
        return refused("no request", reply=lang.say("job_empty"))
    if stop_all.stopped(ctx.user_id):
        return refused("stopped", reply=lang.say("browser_stopped"))
    title = str(args.get("title") or "").strip() or request
    try:
        job_id = jobs.start(request, title, user_id=ctx.user_id, thread_id=ctx.thread_id,
                            source=ctx.source, language=lang.current())
    except jobs.Busy as busy:
        return refused(busy.code, reply=lang.say(f"job_{busy.code}"))
    begun = ctx.artifacts.setdefault("jobs", [])
    if job_id not in begun:   # the same request again is the same job
        begun.append(job_id)
    return {"ok": True, "job": job_id, "reply": lang.say("job_started")}


def job_stop(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    from app.brain.matching import match_rows
    if not offered(ctx.user_id):
        return refused("background work is not on for this account", reply=lang.say("job_off"))
    open_rows = jobs.open_jobs()
    if not open_rows:
        return refused("no job is running", reply=lang.say("job_none_open"))
    wanted = str(args.get("id") or "").strip()
    said = str(args.get("match_text") or "").strip()
    if wanted:
        row = next((r for r in open_rows if r["id"] == wanted), None)
    elif said:
        found = match_rows(said, [{**r, "text": r.get("title") or ""} for r in open_rows])
        row = found["row"] if found["status"] == "matched" and found.get("tier") != "fuzzy" else None
    else:
        row = open_rows[0] if len(open_rows) == 1 else None
    if row is None:
        return refused("no such job", reply=lang.say(
            "job_not_found", said=said or wanted,
            titles=lang.say("sep").join(r.get("title") or "" for r in open_rows)))
    stopped = jobs.stop(row["id"])
    if stopped is None:
        return refused("it had already ended", reply=lang.say("job_none_open"))
    return {"ok": True, "id": row["id"], "reply": lang.say("job_stopped", title=row.get("title") or "")}


HANDLERS = {"work_later": work_later, "job_stop": job_stop}
