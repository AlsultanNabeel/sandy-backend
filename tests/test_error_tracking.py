"""Error tracking must not become a data leak.

This backend holds conversations, journals, memories and voiceprints. An error
tracker configured carelessly attaches request bodies and headers to every
report, which would ship exactly that material to a third party — and it would do
it quietly, because nobody reads their own error reports looking for other
people's diaries.

So the scrubber is tested harder than the reporting is.
"""

import os

import pytest

os.environ.setdefault("JWT_SECRET", "test-secret-for-errors")

from app.integrations import error_tracking as et  # noqa: E402


# ── The scrubber ─────────────────────────────────────────────────────────────

def test_secrets_are_scrubbed_by_name():
    dirty = {
        "Authorization": "Bearer abc.def.ghi",
        "cookie": "session=xyz",
        "X-Api-Key": "sk-live-123",
        "MONGODB_URI": "mongodb+srv://user:pw@host",
        "user_agent": "Sandy/1.0",
    }
    clean = et._scrub(dirty)
    assert clean["Authorization"] == "[scrubbed]"
    assert clean["cookie"] == "[scrubbed]"
    assert clean["X-Api-Key"] == "[scrubbed]"
    assert clean["MONGODB_URI"] == "[scrubbed]"
    # Harmless keys survive, or the reports become useless.
    assert clean["user_agent"] == "Sandy/1.0"


def test_the_same_secret_is_caught_however_it_is_spelled():
    """`X-Api-Key` slipped through the first version of the scrubber.

    One idea gets four spellings depending on whether it is a header, a form
    field or a variable, and matching only one of them leaks the other three.
    """
    for spelling in ("api_key", "api-key", "apiKey", "X-Api-Key", "API KEY",
                     "access_token", "accessToken", "X-Auth-Token"):
        assert et._scrub({spelling: "secret-value"})[spelling] == "[scrubbed]", spelling


def test_scrubbing_reaches_nested_values():
    clean = et._scrub({"ctx": {"headers": {"authorization": "Bearer x"}, "path": "/api/tasks"}})
    assert clean["ctx"]["headers"]["authorization"] == "[scrubbed]"
    assert clean["ctx"]["path"] == "/api/tasks"


def test_scrubbing_survives_a_cycle():
    # Events come from a library we do not control. A hang here would turn error
    # reporting into an outage of its own.
    loop = {"a": 1}
    loop["self"] = loop
    et._scrub(loop)   # must return, not recurse forever


def test_request_body_is_never_sent():
    """A body on this backend is somebody's journal entry or what they just said."""
    event = {
        "request": {
            "data": {"text": "today I felt awful about the interview"},
            "cookies": {"session": "abc"},
            "query_string": "user_id=12345",
            "headers": {"Authorization": "Bearer secret", "Accept": "application/json"},
            "url": "/api/life/journal",
        }
    }
    out = et._before_send(event, None)
    assert "data" not in out["request"]
    assert "cookies" not in out["request"]
    assert "query_string" not in out["request"]
    assert out["request"]["headers"]["Authorization"] == "[scrubbed]"
    # The path stays — it is what locates the bug and it carries nothing personal.
    assert out["request"]["url"] == "/api/life/journal"


def test_breadcrumbs_keep_the_tag_not_the_words():
    """INFO lines name task text and search queries; they ride along as crumbs."""
    event = {
        "breadcrumbs": {"values": [
            {"message": "[TasksStore] added: اشتري هدية لسارة", "data": {"q": "x"}},
            {"message": "plain line with a secret"},
        ]},
        "logentry": {"message": "[x] failed for %s", "params": ["sara@example.com"],
                     "formatted": "[x] failed for sara@example.com"},
    }
    out = et._before_send(event, None)
    crumbs = out["breadcrumbs"]["values"]
    assert crumbs[0]["message"] == "[TasksStore]" and "data" not in crumbs[0]
    assert crumbs[1]["message"] == "[redacted]"
    assert "params" not in out["logentry"] and "formatted" not in out["logentry"]
    assert out["logentry"]["message"] == "[x] failed for %s"


def test_a_failing_scrubber_drops_the_event(monkeypatch):
    """Better to lose a report than to send an unscrubbed one."""
    def explode(*_a, **_k):
        raise RuntimeError("boom")

    monkeypatch.setattr(et, "_scrub", explode)
    assert et._before_send({"extra": {"x": 1}}, None) is None


# ── Startup ──────────────────────────────────────────────────────────────────

def test_no_dsn_means_no_reporting(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setattr(et, "_started", False)
    assert et.init_error_tracking() is False


def test_startup_failure_never_breaks_boot(monkeypatch):
    """Reporting is a convenience. It may not be why the backend is down."""
    monkeypatch.setenv("SENTRY_DSN", "https://bad@example.invalid/1")
    monkeypatch.setattr(et, "_started", False)
    assert et.init_error_tracking() in (True, False)   # returns either way, never raises


# ── What a crash carries ─────────────────────────────────────────────────────

def test_frame_variables_never_leave():
    """A stack frame's variables are the message, the photo, the transcript being
    worked on when it broke."""
    event = {"exception": {"values": [{"stacktrace": {"frames": [
        {"function": "run_turn", "vars": {"message": "مصروفي على الدكتور النفسي"}},
        {"function": "save"},
    ]}}]}, "threads": {"values": [{"stacktrace": {"frames": [
        {"function": "worker", "vars": {"text": "سرّي"}}]}}]}}
    out = et._before_send(event, None)
    frames = out["exception"]["values"][0]["stacktrace"]["frames"]
    assert all("vars" not in f for f in frames)
    assert "vars" not in out["threads"]["values"][0]["stacktrace"]["frames"][0]


def test_reporting_starts_without_locals_and_scrubs_traces(monkeypatch):
    """Locals are off at the source, and a performance trace (which never passes
    `before_send`) goes through the same scrubber, so its query string is dropped."""
    import sys
    import types

    seen = {}
    fake = types.ModuleType("sentry_sdk")
    fake.init = lambda **kw: seen.update(kw)
    integrations = types.ModuleType("sentry_sdk.integrations")
    flask = types.ModuleType("sentry_sdk.integrations.flask")
    flask.FlaskIntegration = lambda: None
    logging_mod = types.ModuleType("sentry_sdk.integrations.logging")
    logging_mod.LoggingIntegration = lambda **_k: None
    logging_mod.ignore_logger = lambda _name: None
    for name, mod in (("sentry_sdk", fake), ("sentry_sdk.integrations", integrations),
                      ("sentry_sdk.integrations.flask", flask),
                      ("sentry_sdk.integrations.logging", logging_mod)):
        monkeypatch.setitem(sys.modules, name, mod)
    from app import config
    monkeypatch.setattr(config, "SENTRY_DSN", "https://k@example.invalid/1")
    monkeypatch.setattr(et, "_started", False)

    assert et.init_error_tracking() is True
    assert seen["include_local_variables"] is False
    trace = seen["before_send_transaction"](
        {"type": "transaction", "request": {"url": "https://x/api/entries",
                                             "query_string": "q=مصروفي"}}, None)
    assert "query_string" not in trace["request"]


# ── What is not a fault is not reported as one (25 Dec 2026: 1,439 events in two weeks) ──

@pytest.fixture
def sent(monkeypatch):
    """What reaches Sentry, through the real SDK set up as the server sets it up."""
    import sentry_sdk
    from sentry_sdk.transport import Transport

    from app import config
    events = []

    class _Kept(Transport):
        def capture_envelope(self, envelope):
            events.extend(i.payload.json for i in envelope.items if i.type == "event")

    real = sentry_sdk.init
    monkeypatch.setattr(sentry_sdk, "init", lambda **kw: real(**kw, transport=_Kept))
    monkeypatch.setattr(config, "SENTRY_DSN", "https://k@example.invalid/1")
    monkeypatch.setattr(et, "_started", False)
    assert et.init_error_tracking() is True
    yield events
    real()   # no DSN: nothing is sent after this test


def test_a_socket_that_ended_well_is_not_an_error(sent, monkeypatch):
    """flask-sock ends each socket under gunicorn with a StopIteration: every call and robot
    link was an «unhandled» error."""
    import flask_sock
    from flask import Flask
    from werkzeug.test import EnvironBuilder

    class _Ws:
        mode = "gunicorn"

        def close(self, *_a):
            pass

    monkeypatch.setattr(flask_sock.Server, "accept", staticmethod(lambda *_a, **_k: _Ws()))
    app = Flask(__name__)

    @app.route("/broken")
    def broken():
        return next(iter(()))   # a StopIteration of our own is still a fault

    said = []
    flask_sock.Sock(app).route("/voice")(said.append)
    env = EnvironBuilder("/voice", base_url="http://x",
                         headers={"Upgrade": "websocket", "Connection": "Upgrade"}).get_environ()
    env["wsgi.url_scheme"] = "ws"
    with pytest.raises(StopIteration):
        app(env, lambda *_a: None)
    assert said and sent == []

    app.test_client().get("/broken")
    assert [e["exception"]["values"][-1]["type"] for e in sent] == ["StopIteration"]


def test_the_browser_librarys_own_lines_stay_in_the_log(sent):
    import logging
    logging.getLogger("browser_use.Agent🅰 9e18 ⇢ 🅑 ed65").warning("Step 4 timed out")
    logging.getLogger("bubus").warning("slow handler")
    logging.getLogger("cdp_use.client").warning("duplicate response")
    assert sent == []
    logging.getLogger("app.features.browser_job").warning("[browser] ours")
    assert len(sent) == 1


def _provider_event(text):
    return {"exception": {"values": [{"type": "BadRequestError", "value": text,
                                      "mechanism": {"type": "openai", "handled": False}}]}}


def test_what_a_content_filter_said_of_a_person_never_leaves():
    """Its text names what they wrote about (self-harm and how severe)."""
    said = "Error code: 400 - {'code': 'content_filter', 'self_harm': {'filtered': True}}"
    assert et._before_send(_provider_event(said), None) is None


def test_a_providers_failure_is_reported_as_the_handled_one_it_is():
    out = et._before_send(_provider_event("Error code: 429 - insufficient_quota"), None)
    assert out["exception"]["values"][0]["mechanism"]["handled"] is True


@pytest.mark.parametrize("leaves", ["before its hello", "as it is answered"])
@pytest.mark.parametrize("hello", ["a robot's", "the app's"])
def test_a_device_that_left_during_its_hello_is_no_failure_of_ours(monkeypatch, caplog, leaves, hello):
    """27 Dec: one gone while it was answered was logged as our own failure, an error a time."""
    from simple_websocket import ConnectionClosed

    from app.api.voice_ws import handshake

    class Gone:
        def receive(self, timeout=None):
            if leaves == "before its hello":
                raise ConnectionClosed()
            if hello == "the app's":
                return '{"type": "hello", "token": "x"}'
            return '{"type": "hello", "device_id": "sandy-1", "ts": 1, "hmac": "x"}'

        def send(self, _data):
            raise ConnectionClosed()
    monkeypatch.setattr(handshake, "_HMAC_KEY", b"k" * 32)
    with caplog.at_level("INFO"):
        assert handshake._authenticate(Gone(), "1.2.3.4") is False
    assert "left before its hello" in caplog.text
    assert not [r for r in caplog.records if r.levelname == "ERROR"]
