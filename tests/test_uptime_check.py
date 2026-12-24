"""The outside uptime check (`scripts/uptime_check.py`, `.github/workflows/uptime.yml`).

The server cannot say it is down, so this runs from outside and emails the owner. These tests
pin what makes it worth having and safe: healthy means 200 and {"ok": true}, one email when it
goes down, none while it stays down, one when it is back with how long, a failed send is a
failed run and is tried again, and nothing sent or printed carries the address, the answer or
the password. No network: the opener and smtplib are stand-ins.
"""
from __future__ import annotations

import importlib.util
import io
import json
import socket
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "uptime_check.py"
WORKFLOW = ROOT / ".github" / "workflows" / "uptime.yml"

URL = "https://secret-host-x9q.example/health"
# Made up, and built so no literal in this file looks like a secret to the gate's scan.
PASSWORD = "-".join(("uptime", "probe", "made", "up"))
BODY_MARK = "BODY-LEAK-88213"
T0 = datetime(2026, 12, 24, 10, 0, 30, tzinfo=timezone.utc)


def _load():
    spec = importlib.util.spec_from_file_location("uptime_check_x", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


uc = _load()


class _Resp(io.BytesIO):
    def __init__(self, status, body):
        super().__init__(body)
        self.status = status

    def getcode(self):
        return self.status


def opener_for(status=200, body=None, exc=None):
    calls = []

    def _open(req, timeout=None):
        calls.append(timeout)
        if exc is not None:
            raise exc
        raw = body if body is not None else json.dumps({"ok": True}).encode()
        return _Resp(status, raw)

    _open.calls = calls
    return _open


class Recorder:
    sent: list = []
    fail = False

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        if Recorder.fail:
            raise uc.smtplib.SMTPAuthenticationError(535, b"no")

    def send_message(self, mail):
        Recorder.sent.append(mail)


@pytest.fixture
def mail(monkeypatch):
    Recorder.sent = []
    Recorder.fail = False
    monkeypatch.setattr(uc.smtplib, "SMTP", Recorder)
    monkeypatch.setattr(uc.smtplib, "SMTP_SSL", Recorder)
    return Recorder


def _env(**extra):
    env = {
        "SANDY_HEALTH_URL": URL,
        "SANDY_ALERT_EMAIL": "owner@example.com",
        "SANDY_SMTP_USER": "sender@example.com",
        "SANDY_SMTP_PASSWORD": PASSWORD,
    }
    env.update(extra)
    return env


def _run(tmp_path, opener, now=T0, env=None):
    state = tmp_path / "s" / "state.json"
    code = uc.main(["--state", str(state), "--wait", "0"], env=env or _env(), now=now, opener=opener)
    return code, state


def test_healthy_needs_200_and_ok_true():
    assert uc.check(URL, 3, 0, opener=opener_for()) == (True, "up")
    assert uc.check(URL, 1, 0, opener=opener_for(body=b'{"ok": false}')) == (False, "not_ok")
    assert uc.check(URL, 1, 0, opener=opener_for(body=b"<html>")) == (False, "bad_answer")
    err = urllib.error.HTTPError(URL, 503, "x", {}, io.BytesIO(b""))
    assert uc.check(URL, 1, 0, opener=opener_for(exc=err)) == (False, "http_503")
    assert uc.check(URL, 1, 0, opener=opener_for(exc=urllib.error.URLError("refused"))) == (False, "unreachable")
    timeout = urllib.error.URLError(socket.timeout("timed out"))
    assert uc.check(URL, 1, 0, opener=opener_for(exc=timeout)) == (False, "timeout")
    assert uc.check(URL, 1, 0, opener=opener_for(exc=TimeoutError())) == (False, "timeout")


def test_tries_three_times_with_a_20s_timeout():
    op = opener_for(body=b'{"ok": false}')
    uc.check(URL, 3, 0, opener=op)
    assert op.calls == [20, 20, 20]


def test_one_email_down_none_while_down_one_back(tmp_path, mail, capsys):
    down = opener_for(body=b'{"ok": false}')
    code, state = _run(tmp_path, down)
    assert code == 0 and len(mail.sent) == 1
    assert "down" in mail.sent[0]["Subject"] and "واقف" in mail.sent[0]["Subject"]
    body = mail.sent[0].get_content()
    assert "2026-12-24 10:00 UTC" in body and "not_ok" in body
    assert json.loads(state.read_text())["told_down"] is True

    code, _ = _run(tmp_path, down, now=T0 + timedelta(minutes=15))
    assert code == 0 and len(mail.sent) == 1

    code, _ = _run(tmp_path, opener_for(), now=T0 + timedelta(minutes=47))
    assert code == 0 and len(mail.sent) == 2
    assert "back" in mail.sent[1]["Subject"]
    assert "47 minutes" in mail.sent[1].get_content()
    assert json.loads(state.read_text()) == {"down_since": None, "told_down": False}
    assert "down (not_ok)" in capsys.readouterr().out


def test_failed_send_is_a_failed_run_and_is_tried_again(tmp_path, mail):
    mail.fail = True
    down = opener_for(body=b'{"ok": false}')
    code, state = _run(tmp_path, down)
    assert code == 1
    saved = json.loads(state.read_text())
    assert saved["told_down"] is False and saved["down_since"]

    mail.fail = False
    code, _ = _run(tmp_path, down, now=T0 + timedelta(minutes=15))
    assert code == 0 and len(mail.sent) == 1
    # Still says since when it first went down, not since the retry.
    assert "2026-12-24 10:00 UTC" in mail.sent[0].get_content()


def test_failed_back_email_is_sent_on_the_next_healthy_run(tmp_path, mail):
    _run(tmp_path, opener_for(body=b'{"ok": false}'))
    assert len(mail.sent) == 1
    mail.fail = True
    code, state = _run(tmp_path, opener_for(), now=T0 + timedelta(minutes=20))
    saved = json.loads(state.read_text())
    assert saved["told_down"] is True and saved["down_since"]
    mail.fail = False
    _run(tmp_path, opener_for(), now=T0 + timedelta(minutes=35))
    assert len(mail.sent) == 2 and "back" in mail.sent[1]["Subject"]
    assert "35 minutes" in mail.sent[1].get_content()
    assert json.loads(state.read_text())["told_down"] is False


def test_missing_mail_settings_while_down_is_exit_1(tmp_path, mail):
    env = {"SANDY_HEALTH_URL": URL}
    code, _ = _run(tmp_path, opener_for(body=b'{"ok": false}'), env=env)
    assert code == 1 and mail.sent == []
    env = _env(SANDY_SMTP_PASSWORD="CHANGE_ME")
    code, _ = _run(tmp_path, opener_for(body=b'{"ok": false}'), env=env)
    assert code == 1 and mail.sent == []


def test_up_and_never_told_sends_nothing(tmp_path, mail):
    code, _ = _run(tmp_path, opener_for())
    assert code == 0 and mail.sent == []


def test_nothing_private_in_the_email_or_the_output(tmp_path, mail, capsys):
    leak = json.dumps({"ok": False, "error": BODY_MARK, "url": URL}).encode()
    _run(tmp_path, opener_for(body=leak))
    err = urllib.error.HTTPError(URL, 500, BODY_MARK, {}, io.BytesIO(BODY_MARK.encode()))
    _run(tmp_path, opener_for(exc=err), now=T0 + timedelta(minutes=15))
    _run(tmp_path, opener_for(), now=T0 + timedelta(minutes=30))
    out = capsys.readouterr()
    texts = [out.out, out.err] + [m["Subject"] + m.get_content() for m in mail.sent]
    assert len(mail.sent) == 2
    for text in texts:
        for planted in (URL, "secret-host-x9q", BODY_MARK, PASSWORD, "owner@example.com", "sender@example.com"):
            assert planted not in text


def test_state_round_trip_and_a_corrupt_file_reads_as_up(tmp_path):
    path = tmp_path / "deep" / "dir" / "state.json"
    state = {"down_since": T0.isoformat(), "told_down": True}
    uc.save_state(str(path), state)
    assert uc.load_state(str(path)) == state
    assert [p.name for p in path.parent.iterdir()] == ["state.json"]
    for junk in ("{not json", "[1, 2]", '{"down_since": "yesterday", "told_down": true}'):
        path.write_text(junk)
        assert uc.load_state(str(path)) == {"down_since": None, "told_down": False}
    assert uc.load_state(str(tmp_path / "missing.json")) == {"down_since": None, "told_down": False}


def test_step_is_pure():
    state = {"down_since": None, "told_down": False}
    new, msg = uc.step(state, False, "timeout", T0)
    assert state == {"down_since": None, "told_down": False}
    assert new["told_down"] is True and msg["kind"] == "down"
    assert uc.step(new, False, "timeout", T0 + timedelta(minutes=5)) == (new, None)


def test_missing_url_is_said_and_never_a_failed_run(tmp_path, capsys):
    code = uc.main(["--state", str(tmp_path / "s.json")], env={}, now=T0, opener=opener_for())
    assert code == 0
    assert "SANDY_HEALTH_URL is not set" in capsys.readouterr().err


def test_workflow_runs_the_script_and_keeps_the_state():
    text = WORKFLOW.read_text(encoding="utf-8")
    assert '"*/15 * * * *"' in text
    assert "python3 scripts/uptime_check.py --state .uptime/state.json" in text
    assert "mkdir -p .uptime" in text
    assert "actions/cache/restore@" in text and "actions/cache/save@" in text
    assert "if: always()" in text
    assert "contents: read" in text
