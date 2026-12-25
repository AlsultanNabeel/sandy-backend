"""The hub (phase nine, `ARCHITECTURE_MAP.md` §2.4e): one screen of what came in, what is drafted,
and everything that waits for his answer, read from the stores that already hold them, each
section only with its own switch on. Nothing new is kept here.

- results: his tasks' results he has not seen (`notify.unseen`), his background jobs that ended
  unseen (`features/jobs`), what is new on his robot after it updated itself (`robot_news`).
- drafts: his draft skills (`skill_store`), a form filled and waiting (`browser_job`).
- waiting: every live held question of his conversations (`pending.waiting`), and his routine
  suggestions not yet answered (`suggestions_store`), and a service she offered on a call
  (`connections.left`).

Each item: {kind, id, title, line, at, actions, thread?, nonce?, expires_at?, parts?}, its words in his
language, at most `SECTION_MAX` a section. A held question is answered with `answer` (the app's
yes or no): the same way as his answer in the chat (`loop.run_turn(answer=…)`), once.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List

from pymongo.errors import PyMongoError

from app.utils import flags

logger = logging.getLogger(__name__)

SWITCH = "hub"
SECTION_MAX = 20


class Gone(RuntimeError):
    """The question is no longer there to answer (expired, answered, or never his)."""


def offered(user_id: str) -> bool:
    return bool(user_id) and flags.on(SWITCH, user_id)


def _iso(value: Any) -> str:
    if isinstance(value, str):
        return value
    if not isinstance(value, datetime):
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _item(kind: str, item_id: str, title: str, line: str, at: Any, actions: List[str],
          **more: Any) -> Dict[str, Any]:
    return {"kind": kind, "id": str(item_id), "title": " ".join(str(title or "").split())[:120],
            "line": " ".join(str(line or "").split())[:300], "at": _iso(at), "actions": actions,
            **{k: v for k, v in more.items() if v}}


def _results(user_id: str) -> List[Dict[str, Any]]:
    from app import notify
    from app.blocks import tasks
    from app.brain import lang
    from app.features import jobs, robot_news
    out: List[Dict[str, Any]] = []
    news = robot_news.current()
    if news:
        out.append(_item("robot_news", news["version"], lang.say("hub_robot_news", version=news["version"]),
                         news["text"], news["at"], ["open", "seen"]))
    if flags.on(tasks.SWITCH, user_id):
        out += [_item("result", r["id"], lang.say("hub_result", title=r.get("title") or ""),
                      r.get("body") or "", r.get("at"), ["open", "seen"], task=r.get("task_id"))
                for r in notify.unseen(limit=SECTION_MAX)]
    if jobs.offered(user_id):
        for j in jobs.unseen(limit=SECTION_MAX):
            done = j.get("status") == jobs.DONE
            out.append(_item("job", j["id"], lang.say("hub_job_done" if done else "hub_job_failed",
                                                      title=j.get("title") or ""),
                             j.get("result") or "" if done else jobs.told_text(j), j.get("ended_at"),
                             ["open", "seen"], thread=j.get("thread_id"),
                             # Its comparison and links, as the chat shows them (`chat_parts`).
                             parts=jobs.parts_of(user_id, j)))
    return sorted(out, key=lambda i: i["at"], reverse=True)[:SECTION_MAX]


def _drafts(user_id: str) -> List[Dict[str, Any]]:
    from app.brain import lang, tools_browser, tools_skills
    from app.features import browser_store, skill_store
    out: List[Dict[str, Any]] = []
    if tools_skills.offered(user_id):
        for row in skill_store.all_skills():
            if row.get("status") != skill_store.DRAFT:
                continue
            skill = skill_store.get(row["_id"]) or {}
            out.append(_item("skill", row["_id"], lang.say("hub_skill_draft", name=skill.get("name") or ""),
                             skill.get("description") or "", row.get("created_at"), ["activate", "delete"]))
    if tools_browser.offered(user_id):
        for row in browser_store.waiting():
            key = {browser_store.HELD: "hub_fill_held", browser_store.HANDED: "hub_fill_handed"}.get(
                row.get("status"), "hub_fill_needs")
            out.append(_item("fill", row["id"], lang.say(key, site=row.get("site") or ""), "",
                             row.get("updated_at"), ["open"], thread=row.get("thread_id")))
    return out[:SECTION_MAX]


def _waiting(user_id: str) -> List[Dict[str, Any]]:
    from app.brain import confirm, lang, pending
    from app.db import get_db
    from app.features import connections, connections_list, suggestions_store
    out: List[Dict[str, Any]] = []
    for thread, held in pending.waiting(user_id, get_db()):
        choose = held.get("action") == confirm.CHOOSE
        out.append(_item("question", thread, lang.say("hub_question"), confirm.ask(held),
                         held.get("created_at"), ["open"] if choose else ["yes", "no"],
                         thread=thread, nonce=held.get("nonce"), expires_at=held.get("expires_at"),
                         destructive=_destructive(held)))
    if suggestions_store.offered_to(user_id):
        for row in suggestions_store.listed():
            if row.get("status") in (suggestions_store.NEW, suggestions_store.OFFERED):
                out.append(_item("suggestion", row["id"], lang.say("hub_suggestion"),
                                 suggestions_store.text(row), row.get("created_at"), ["accept", "refuse"]))
    if connections.offered(user_id):
        out += [_item("connect", row["key"], lang.say("hub_connect", service=connections_list.name(row["key"])),
                      connections_list.line(row["key"]), row.get("offered_at"), ["open", "refuse"])
                for row in connections.left()]
    return out[:SECTION_MAX]


def _destructive(held: Dict[str, Any]) -> bool:
    """Whether a yes to it takes something away or sends it out, as its tool said
    (`ctx.needs_confirmation`): the app asks once more first."""
    return any(s.get("destructive", True) for s in held.get("steps") or [])


def read(user_id: str) -> Dict[str, Any]:
    """The hub as the app shows it, in the caller's tenant and language."""
    sections = {"results": [], "drafts": [], "waiting": []}
    for name, reader in (("results", _results), ("drafts", _drafts), ("waiting", _waiting)):
        try:
            sections[name] = reader(user_id)
        except PyMongoError:
            logger.warning("[hub] the %s could not be read", name, exc_info=True)
    return {**sections, "count": sum(len(v) for v in sections.values())}


def answer(user_id: str, thread: str, nonce: str, said: str) -> Dict[str, Any]:
    """His yes or no to a held question, from the hub: claimed once by its nonce, then run as
    his answer in that chat (`loop.run_turn(answer=…)`), his line and her reply kept in the
    conversation. Raises Gone when it is no longer there."""
    from app.api.conversations_api import say_in
    from app.brain import lang, loop, pending
    from app.db import get_db
    db = get_db()
    held = pending.claim(thread, user_id, db, nonce)
    if held is None:
        raise Gone(thread)
    line = lang.say("hub_said_yes" if said == "yes" else "hub_said_no")
    state = loop.run_turn(line, user_id=user_id, chat_id=user_id,
                          conversation_id=None if thread == user_id else thread,
                          pending_state=held, answer=said)
    pending.save(thread, user_id, db, state.get("pending_state"), held)
    reply = state.get("final_response") or ""
    if thread != user_id:
        say_in(db, user_id, thread, line, role="user")
        say_in(db, user_id, thread, reply)
    from app.services import schedule_sync
    schedule_sync.changed("hub")
    return {"reply": reply, "pending": bool(state.get("pending_state"))}

