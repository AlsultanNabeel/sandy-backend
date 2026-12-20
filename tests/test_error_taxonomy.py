"""Error taxonomy: the typed errors carry the right status/code, the Flask app
wires the handler, and the broad-`except Exception` count only ratchets down."""

import os
import pathlib
import re

os.environ.setdefault("JWT_SECRET", "test-secret-for-errors")

from app.errors import ConfigError, SandyError, ValidationError  # noqa: E402

APP_DIR = pathlib.Path(__file__).resolve().parents[1] / "cloud" / "app"

# Frozen count of broad `except Exception` in app/. Broad catches are fine at
# true edges (optional integrations, background jobs, index creation); this only
# stops the count from *growing*. Lower it as sites adopt typed exceptions, and
# raising it should always cost a sentence explaining why — that is the
# difference between a considered exception and quiet drift.
#
# 417 -> 169 on 30 Sep 2026: phase 5 deleted the old agent and stores.
# 169 -> 170 on 28 Oct 2026: the turn trace's one write (`trace_store.Trace.finish`) — a
# trace must never break the turn it records, whatever the database or the encoder raise.
# 170 -> 171 on 9 Dec 2026: a background job's run (`brain/job_runner.run`) — its thread must
# end the job and tell him whatever its model, tools or database raise, never die silently.
# 171 -> 173 on 15 Dec 2026: the chat's writes after its reply (`loop._each`, and the stream's
# worker in `api/server.py`) — the reply is out by then, so a failed write is logged, never a
# broken turn or a ledger left saving.
# 173 -> 171 on 20 Dec 2026: the chat's metering catches the database's errors only
# (`usage_store.check_and_record`, its two counts written at once).
BROAD_EXCEPT_BASELINE = 171


def test_subtypes_have_expected_status_and_code():
    assert (ValidationError().http_status, ValidationError().code) == (400, "invalid_request")
    assert (ConfigError().http_status, ConfigError().code) == (503, "not_configured")


def test_all_subtypes_are_sandy_errors():
    for cls in (ValidationError, ConfigError):
        assert issubclass(cls, SandyError)


def test_per_raise_override():
    err = ValidationError("bad id", code="bad_task_id", http_status=422)
    assert err.code == "bad_task_id"
    assert err.http_status == 422
    assert str(err) == "bad id"


def test_create_app_registers_the_handler():
    from app.api.server import create_app

    app = create_app(mongo_db=None)
    client = app.test_client()

    @app.route("/__raise_test")
    def _raise():
        raise SandyError("no", code="forbidden", http_status=403)

    resp = client.get("/__raise_test")
    assert resp.status_code == 403
    assert resp.get_json() == {"error": "forbidden"}


def test_broad_except_count_does_not_grow():
    total = 0
    for path in APP_DIR.rglob("*.py"):
        total += len(re.findall(r"except Exception", path.read_text(encoding="utf-8")))
    assert total <= BROAD_EXCEPT_BASELINE, (
        f"Broad `except Exception` rose to {total} (baseline {BROAD_EXCEPT_BASELINE}). "
        "Prefer a typed app.errors.SandyError on request paths; broad catches are "
        "for true edges (optional integrations, background jobs)."
    )
