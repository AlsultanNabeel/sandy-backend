"""A call's opening context is read side by side, not one read after another, and how long each
read took is logged: the robot waited three to four seconds here before Gemini was even dialled."""
from __future__ import annotations

import logging
import time

from app.api.voice_ws import memory


def _slow(text, wait=0.3):
    def read(*_a, **_k):
        time.sleep(wait)
        return text
    return read


def test_the_context_reads_run_together_and_are_timed(monkeypatch, caplog):
    from app.brain import context
    from app.features import day_brief, rules_store

    monkeypatch.setattr(memory, "get_voice_identity", lambda: "userA")
    monkeypatch.setattr(context, "devices_line", _slow("DEVICES"))
    monkeypatch.setattr(context, "skills_block", _slow("SKILLS"))
    monkeypatch.setattr(rules_store, "rules_block", _slow("RULES"))
    monkeypatch.setattr(day_brief, "call_brief", _slow({"x": 1}))
    monkeypatch.setattr(day_brief, "call_block", lambda brief: "BRIEF" if brief else "")
    monkeypatch.setattr(memory, "_people_names", _slow("PEOPLE"))
    monkeypatch.setattr(memory, "_load_stm_context", _slow("\nSTM"))

    caplog.set_level(logging.INFO, logger=memory.logger.name)
    t = time.monotonic()
    out = memory.session_context(history=[], live={})
    took = time.monotonic() - t

    for piece in ("DEVICES", "SKILLS", "RULES", "BRIEF", "PEOPLE", "STM"):
        assert piece in out
    assert took < 1.0, f"six 0.3 s reads took {took:.2f} s: still one after another"
    assert any("call context:" in r.getMessage() for r in caplog.records)


def test_the_context_keeps_its_order(monkeypatch):
    from app.brain import context
    from app.features import day_brief, rules_store

    monkeypatch.setattr(memory, "get_voice_identity", lambda: "userA")
    monkeypatch.setattr(context, "devices_line", lambda: "DEVICES")
    monkeypatch.setattr(context, "skills_block", lambda who: "SKILLS")
    monkeypatch.setattr(rules_store, "rules_block", lambda who: "RULES")
    monkeypatch.setattr(day_brief, "call_brief", lambda who: {"x": 1})
    monkeypatch.setattr(day_brief, "call_block", lambda brief: "BRIEF")
    monkeypatch.setattr(memory, "_people_names", lambda who: "PEOPLE")
    monkeypatch.setattr(memory, "_load_stm_context", lambda history: "\nSTM")

    out = memory.session_context(history=[], live={})
    order = [out.index(p) for p in ("DEVICES", "SKILLS", "RULES", "BRIEF", "PEOPLE", "STM")]
    assert order == sorted(order)
