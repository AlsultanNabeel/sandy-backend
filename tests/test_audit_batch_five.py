"""Regressions for batch five: the project following its own rules.

`CONVENTIONS.md` C3 — fire-and-forget goes through `submit_background`, raw
`threading.Thread` is not allowed. Five sites used one, all per request, and a
raw thread does not carry the tenant.
"""
from __future__ import annotations

import ast
import pathlib


ROOT = pathlib.Path(__file__).resolve().parent.parent
CLOUD = ROOT / "cloud" / "app"

# ── C3: no raw threads for fire-and-forget ───────────────────────────────────

def test_fire_and_forget_work_uses_the_shared_pool():
    """Three shapes are exempt and each says so where it sits — a long-lived
    singleton, and work the request itself waits on (`CONVENTIONS.md` C3b).
    Everything else creates a thread per request, unbounded under load, and
    does it without carrying the tenant."""
    exempt = {
        "features/speaker_id.py",       # one-shot model warm-up
        "utils/stopping.py",            # /api/agent's turns — the request waits (moved from api/server.py)
        "api/voice_ws/radio_relay.py",  # a robot's radio decoder — its socket waits, RADIO_MAX bounds it
        "integrations/driver_page.py",  # a page's way back to its machine; its socket waits, three fills at most
        "brain/stops.py",               # a running turn's stop watch — one per turn, ends with it
        "utils/thread_pool.py",         # the pool's one waiting thread for `submit_later`
    }
    offenders = []
    for path in sorted(CLOUD.rglob("*.py")):
        rel = str(path.relative_to(CLOUD))
        if rel in exempt:
            continue
        for node in ast.walk(ast.parse(path.read_text(), rel)):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "Thread"):
                offenders.append(f"{rel}:{node.lineno}")

    assert not offenders, f"raw threads against C3: {offenders}"
