"""Shared fakes for the tests/test_brain_*.py suites: a db, tenants, a scripted model."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import mongomock
import pytest

from app import db as appdb
from app.blocks import entries, init_blocks
from app.brain.model import Reply, ToolCall

A = {"chat_id": "userA", "relation": "user", "permissions": "all"}
B = {"chat_id": "userB", "relation": "user", "permissions": "all"}


@pytest.fixture
def brain_db(monkeypatch):
    d = mongomock.MongoClient().db
    appdb.configure(d)
    init_blocks(d)
    monkeypatch.setattr(entries, "embed_text", lambda text: None)
    # No model for time parsing in tests: words fall to the deterministic parser.
    monkeypatch.setattr("app.brain.when._parse_with_model", lambda text: None)
    yield d
    appdb.reset()


def chat_lines(db, cid: str) -> List[Dict[str, Any]]:
    """A conversation's lines as kept (`conversation_messages`), oldest first."""
    return list(db["conversation_messages"].find({"conversation_id": cid}).sort("seq", 1))


def call(name: str, cid: str = "c1", **args: Any) -> ToolCall:
    return ToolCall(id=cid, name=name, args=args)


class ScriptedModel:
    """Returns the scripted replies in order and records what it was sent."""

    def __init__(self, *replies: Reply):
        self.replies: List[Reply] = list(replies)
        self.seen: List[List[Dict[str, Any]]] = []
        # The names of the tools each step was sent (`tool_groups`).
        self.tool_names: List[List[str]] = []

    def __call__(self, messages, tools, on_text=None) -> Optional[Reply]:
        self.seen.append([dict(m) for m in messages])
        self.tool_names.append([t["function"]["name"] for t in tools])
        reply = self.replies.pop(0) if self.replies else Reply(text="خلصت")
        if on_text and reply.text:
            on_text(reply.text)
        return reply


def system_of(messages: List[Dict[str, Any]]) -> str:
    """The turn's whole prompt: its steady part first and its changing part, the system message
    right before his own (`context.build_system`)."""
    return "\n\n".join(m["content"] for m in messages if m["role"] == "system")


def tools_reply(*calls: ToolCall) -> Reply:
    return Reply(tool_calls=list(calls))


def text_reply(text: str) -> Reply:
    return Reply(text=text)


def on_node(output: str, node_id: str = "n1") -> Dict[str, Any]:
    """A device transport: ``output`` on a node the active tenant paired, paired here if it
    is not yet. Every device is a node output."""
    from app.utils.user_profiles import current_user_id

    appdb.get_db()["sandy_nodes"].update_one(
        {"node_id": node_id}, {"$setOnInsert": {"user_id": current_user_id(), "telemetry": {}}},
        upsert=True)
    return {"kind": "node", "node_id": node_id, "output": output}
