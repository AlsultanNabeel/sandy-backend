"""A conversation's title: its first line at once, then a short one the model gives it in the
background (`api/conversations_api.keep_line`)."""

from __future__ import annotations

import logging

from app.brain import lang

logger = logging.getLogger(__name__)


def first_title(text: str) -> str:
    """Fallback title from the first user message, until the LLM title lands."""
    t = " ".join((text or "").split())
    return t[:40] if t else lang.say("new_chat")


# What of the first exchange the title model reads: the topic is in the opening words.
_TITLE_INPUT_CHARS = 500


def make_title(coll, cid: str, uid: str, user_msg: str, reply: str) -> None:
    """Small LLM title from the first exchange; runs in the background."""
    from app.brain import background

    try:
        resp = background.call("title", [
            {"role": "system", "content": (
                "اكتب عنوانًا قصيرًا جدًا (كلمتين لأربع كلمات) يلخّص موضوع المحادثة. "
                "بنفس لغة المستخدم، بدون علامات اقتباس وبدون نقطة في الآخر."
            )},
            {"role": "user", "content": f"المستخدم: {user_msg[:_TITLE_INPUT_CHARS]}\n"
                                        f"ساندي: {reply[:_TITLE_INPUT_CHARS]}"},
        ], priority=background.BACKGROUND, user_id=uid, max_tokens=20)
        title = (resp.choices[0].message.content or "").strip().strip('"').strip("«»").strip()
        if title:
            coll.update_one({"_id": cid, "user_id": uid, "title_generated": {"$ne": True}},
                            {"$set": {"title": title[:60], "title_generated": True}})
    except Exception:  # noqa: BLE001 — a title is an extra: without it the first line stays its title
        logger.debug("[conversations] title generation failed", exc_info=True)


def title_later(coll, cid: str, uid: str, user_msg: str, reply: str) -> None:
    from app.utils.thread_pool import submit_background

    submit_background(make_title, coll, cid, uid, user_msg, reply,
                      _label="conversation-title")
