"""A call's opening context is read side by side, not one read after another, and how long each
read took is logged: the robot waited three to four seconds here before Gemini was even dialled."""
from __future__ import annotations

import logging
import threading

from app.api.voice_ws import memory


# The six reads each wait for all six to have begun: read one after another, the first waits
# alone and gives up, and its piece is missing.
_TOGETHER = 6


def _slow(text, together=None):
    def read(*_a, **_k):
        together.wait()
        return text
    return read


def test_the_context_reads_run_together_and_are_timed(monkeypatch, caplog):
    from app.brain import context, context_state
    from app.features import day_brief, rules_store
    together = threading.Barrier(_TOGETHER, timeout=5)

    monkeypatch.setattr(memory, "get_voice_identity", lambda: "userA")
    monkeypatch.setattr(context_state, "devices_line", _slow("DEVICES", together))
    monkeypatch.setattr(context, "skills_block", _slow("SKILLS", together))
    monkeypatch.setattr(rules_store, "rules_block", _slow("RULES", together))
    monkeypatch.setattr(day_brief, "call_brief", _slow({"x": 1}, together))
    monkeypatch.setattr(day_brief, "call_block", lambda brief: "BRIEF" if brief else "")
    monkeypatch.setattr(memory, "_people_names", _slow("PEOPLE", together))
    monkeypatch.setattr(memory, "_load_stm_context", _slow("\nSTM", together))

    caplog.set_level(logging.INFO, logger=memory.logger.name)
    out = memory.session_context(history=[], live={})

    for piece in ("DEVICES", "SKILLS", "RULES", "BRIEF", "PEOPLE", "STM"):
        assert piece in out, f"{piece} missing: the reads still run one after another"
    assert any("call context:" in r.getMessage() for r in caplog.records)


def test_the_context_keeps_its_order(monkeypatch):
    from app.brain import context, context_state
    from app.features import day_brief, rules_store

    monkeypatch.setattr(memory, "get_voice_identity", lambda: "userA")
    monkeypatch.setattr(context_state, "devices_line", lambda: "DEVICES")
    monkeypatch.setattr(context, "skills_block", lambda who: "SKILLS")
    monkeypatch.setattr(rules_store, "rules_block", lambda who: "RULES")
    monkeypatch.setattr(day_brief, "call_brief", lambda who: {"x": 1})
    monkeypatch.setattr(day_brief, "call_block", lambda brief: "BRIEF")
    monkeypatch.setattr(memory, "_people_names", lambda who: "PEOPLE")
    monkeypatch.setattr(memory, "_load_stm_context", lambda history: "\nSTM")

    out = memory.session_context(history=[], live={})
    order = [out.index(p) for p in ("DEVICES", "SKILLS", "RULES", "BRIEF", "PEOPLE", "STM")]
    assert order == sorted(order)
