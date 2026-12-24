#!/usr/bin/env python3
"""Check the server from outside it, and email the owner when it is down.

A server that is down cannot say so itself, so this runs somewhere else (the "Server uptime"
workflow, every 15 minutes) and asks its /health. One email when it goes down, nothing while
it stays down, one when it is back with how long it was down.

  python3 scripts/uptime_check.py --state .uptime/state.json

Settings, all from the environment:
  SANDY_HEALTH_URL     the server's /health address
  SANDY_ALERT_EMAIL    who gets the email (the owner)
  SANDY_SMTP_HOST      smtp.gmail.com by default
  SANDY_SMTP_PORT      587 (STARTTLS) by default; 465 is TLS from the start
  SANDY_SMTP_USER      the account it signs in as
  SANDY_SMTP_PASSWORD  its app password
  SANDY_EMAIL_FROM     who it is from (the user above by default)
The mail settings are the same ones the server's own email uses (cloud/app/notify/mail.py).

The state file remembers when it went down and whether he was told. A missing or broken
file reads as up, nothing told. A down email that fails is tried again on the next run.

Exit 0 normally; 1 when it is down and the email could not go (missing settings or a failed
send), so the failed run is GitHub's own email to him. With no SANDY_HEALTH_URL it is not set
up yet: it says so and exits 0, so a repository without the secrets gets no failed runs.
Nothing printed or sent carries the address, the answer's body, the password or an email
address: only "up" or "down (reason)" with a short reason word.
"""
from __future__ import annotations

import argparse
import json
import os
import smtplib
import socket
import ssl
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from email.message import EmailMessage

FETCH_TIMEOUT = 20
SEND_TIMEOUT = 30
UP = {"down_since": None, "told_down": False}


def check(url, tries, wait, opener=urllib.request.urlopen):
    """(True, "up") only for HTTP 200 with {"ok": true}; else (False, a short reason)."""
    why = "unreachable"
    for attempt in range(max(1, tries)):
        if attempt and wait:
            time.sleep(wait)
        ok, why = _once(url, opener)
        if ok:
            return True, "up"
    return False, why


def _once(url, opener):
    req = urllib.request.Request(url, headers={"User-Agent": "sandy-uptime"})
    try:
        with opener(req, timeout=FETCH_TIMEOUT) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            if status != 200:
                return False, f"http_{status}"
            raw = resp.read(65536)
    except urllib.error.HTTPError as e:
        return False, f"http_{e.code}"
    except urllib.error.URLError as e:
        if isinstance(e.reason, (socket.timeout, TimeoutError)):
            return False, "timeout"
        return False, "unreachable"
    except (socket.timeout, TimeoutError):
        return False, "timeout"
    except (OSError, ValueError):
        return False, "unreachable"
    try:
        answer = json.loads(raw)
    except ValueError:
        return False, "bad_answer"
    if not isinstance(answer, dict) or answer.get("ok") is not True:
        return False, "not_ok"
    return True, "up"


def _when(dt):
    return dt.strftime("%Y-%m-%d %H:%M UTC")


def step(state, ok, why, now):
    """The next state and the email to send, if any. Pure: main undoes told_down if it fails."""
    since = state.get("down_since")
    told = bool(state.get("told_down"))
    if ok:
        if since and told:
            start = datetime.fromisoformat(since)
            minutes = max(0, int((now - start).total_seconds() // 60))
            return dict(UP), {
                "kind": "back",
                "subject": "Sandy: the server is back / ساندي: الخادم رجع",
                "body": (
                    f"الخادم رجع يشتغل. كان واقف {minutes} دقيقة، من {_when(start)}.\n\n"
                    f"The server is back. It was down for {minutes} minutes, since {_when(start)}.\n"
                ),
            }
        return dict(UP), None
    if not since:
        since = now.isoformat()
    if told:
        return {"down_since": since, "told_down": True}, None
    start = datetime.fromisoformat(since)
    return {"down_since": since, "told_down": True}, {
        "kind": "down",
        "subject": "Sandy: the server is down / ساندي: الخادم واقف",
        "body": (
            f"الخادم واقف من {_when(start)}. السبب: {why}.\n"
            "الإيميل الجاي لما يرجع.\n\n"
            f"The server is down since {_when(start)}. Reason: {why}.\n"
            "The next email comes when it is back.\n"
        ),
    }


def _setting(env, name, default=""):
    value = (env.get(name) or "").strip()
    if not value or "CHANGE_ME" in value:
        return default
    return value


def send(message, env):
    """Email the owner. False when a setting is missing or the send fails or takes too long."""
    host = _setting(env, "SANDY_SMTP_HOST", "smtp.gmail.com")
    user = _setting(env, "SANDY_SMTP_USER")
    password = _setting(env, "SANDY_SMTP_PASSWORD")
    to = _setting(env, "SANDY_ALERT_EMAIL")
    sender = _setting(env, "SANDY_EMAIL_FROM", user)
    try:
        port = int(_setting(env, "SANDY_SMTP_PORT", "587"))
    except ValueError:
        return False
    if not (user and password and to):
        return False

    mail = EmailMessage()
    mail["Subject"] = message["subject"]
    mail["From"] = sender
    mail["To"] = to
    mail.set_content(message["body"])

    done = []

    def _go():
        try:
            context = ssl.create_default_context()
            if port == 465:
                smtp = smtplib.SMTP_SSL(host, port, timeout=SEND_TIMEOUT, context=context)
            else:
                smtp = smtplib.SMTP(host, port, timeout=SEND_TIMEOUT)
            with smtp:
                if port != 465:
                    smtp.starttls(context=context)
                smtp.login(user, password)
                smtp.send_message(mail)
            done.append(True)
        except (smtplib.SMTPException, OSError, ValueError):
            pass

    # The socket timeout is per step; this caps the whole send.
    worker = threading.Thread(target=_go, daemon=True)
    worker.start()
    worker.join(SEND_TIMEOUT)
    return bool(done)


def load_state(path):
    try:
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return dict(UP)
    if not isinstance(raw, dict):
        return dict(UP)
    since = raw.get("down_since")
    if since is not None:
        try:
            start = datetime.fromisoformat(since)
        except (TypeError, ValueError):
            return dict(UP)
        if start.tzinfo is None:
            return dict(UP)
    return {"down_since": since, "told_down": bool(raw.get("told_down")) and since is not None}


def save_state(path, state):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, prefix=".state-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(state, f)
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main(argv=None, env=None, now=None, opener=urllib.request.urlopen):
    parser = argparse.ArgumentParser(description="Email the owner when the server is down.")
    parser.add_argument("--state", required=True, help="the json file that remembers what he was told")
    parser.add_argument("--wait", type=float, default=20, help="seconds between tries")
    parser.add_argument("--tries", type=int, default=3)
    args = parser.parse_args(argv)
    env = os.environ if env is None else env
    now = now or datetime.now(timezone.utc)

    url = (env.get("SANDY_HEALTH_URL") or "").strip()
    if not url:
        print("uptime_check: SANDY_HEALTH_URL is not set, nothing to check", file=sys.stderr)
        return 0

    ok, why = check(url, args.tries, args.wait, opener=opener)
    print("up" if ok else f"down ({why})")

    state, message = step(load_state(args.state), ok, why, now)
    code = 0
    if message:
        sent = send(message, env)
        print(f"{message['kind']} email {'sent' if sent else 'not sent'}")
        if not sent and message["kind"] == "down":
            state["told_down"] = False
            code = 1
        elif not sent:
            # Stay down and told, so the next healthy run sends "back" again.
            state = load_state(args.state)
    save_state(args.state, state)
    return code


if __name__ == "__main__":
    sys.exit(main())
