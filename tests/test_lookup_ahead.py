"""H4: a chat request starts his memory's lookup (the embedding and both searches) while it
still reads what the turn needs, not after, and the turn's prompt takes that lookup."""
from __future__ import annotations

import threading
import uuid

import mongomock  # noqa: F401

from brain_fakes import A, ScriptedModel, brain_db, system_of, text_reply  # noqa: F401

from app.blocks import entries
from app.brain import context, context_memory
from app.utils.user_profiles import active_user_profile_context

ASKED = "شو بتذكري عن رحلة البحر"


def test_the_lookup_starts_while_the_request_still_reads(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    from app.brain import loop, pending
    from app.features import usage_store

    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    embedded = threading.Event()
    calls, during_reads = [], []

    def embed(text):
        calls.append(text)
        embedded.set()
        return [1.0, 0.0]

    monkeypatch.setattr(entries, "embed_text", embed)
    real_load = pending.load

    def slow_load(*a, **k):
        # A slow read of the request: the lookup has started before it is over.
        during_reads.append(embedded.wait(1.0))
        return real_load(*a, **k)

    monkeypatch.setattr(pending, "load", slow_load)
    model = ScriptedModel(text_reply("رحتوا عالبحر مع صحابك"))
    real_turn = loop.run_turn
    monkeypatch.setattr(loop, "run_turn", lambda message, **kw: real_turn(message, **{**kw, "complete": model}))
    with active_user_profile_context(A):
        entries.add("journal", "رحت عالبحر مع صحابي", embed=False)
    c = create_app(mongo_db=brain_db).test_client()
    h = {"Authorization": f"Bearer {make_token('user', user_id='userA')}"}
    resp = c.post("/api/agent", json={"message": ASKED, "client_msg_id": uuid.uuid4().hex}, headers=h)
    assert resp.status_code == 200
    assert during_reads == [True]
    # One embedding: the prompt took the lookup the request started, it did not look again.
    assert calls == [ASKED]
    assert "رحت عالبحر مع صحابي" in system_of(model.seen[0])


def test_the_prompt_takes_the_lookup_only_for_its_own_message(brain_db, monkeypatch):  # noqa: F811
    calls = []
    monkeypatch.setattr(entries, "embed_text", lambda text: calls.append(text) or [1.0, 0.0])
    with active_user_profile_context(A), context_memory.lookup_ahead(ASKED, "t1"):
        context.build_system("userA", ASKED, thread_id="t1")
        context.build_system("userA", "رسالة تانية خالص هون", thread_id="t1")
        context.build_system("userA", ASKED, thread_id="t2")
    assert sorted(calls) == sorted([ASKED, "رسالة تانية خالص هون", ASKED])
    # Outside the request nothing is ahead.
    assert context_memory.looked_up_ahead(ASKED, "t1") is None
