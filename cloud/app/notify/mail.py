"""The email channel: what a task found, to the user's own address once he confirmed it.

He gives the address in the app (`ask_to_confirm`, at most LINKS_A_DAY links a day); a link
goes to it, and opening it shows a page with a «Confirm» button (`link_owner` reads it and uses
nothing, since a mail scanner opens links on its own); until he presses it (`confirm`) no result
is emailed, and what was found before is never sent later. Then each task's results go as he
said (`tasks.how`): right away, a summary once a day at his hour, or at most once every N hours
(once an hour when he said nothing). What is not due yet is held and goes in its next email,
with the next result or when the minute runner hands the channels what they hold (`flush`).
An account gets at most ACCOUNT_CAP emails an hour; the last of them gathers every result that
was due, and the rest wait for the hour. A send that fails keeps it held and is tried again,
each wait twice the one before (`_put_off`), for a day; then it stops, and the result says so in
the app. The
words around a result are in his saved language.

How it leaves is the settings, never the code: any SMTP server. Gmail with an app password
now; a sending service on our own domain later is the same settings with other values.
  SANDY_SMTP_HOST      smtp.gmail.com by default
  SANDY_SMTP_PORT      587 (STARTTLS) by default; 465 is TLS from the start
  SANDY_SMTP_USER      the account it signs in as
  SANDY_SMTP_PASSWORD  its app password
  SANDY_EMAIL_FROM     who it is from (the user above by default)
  SANDY_PUBLIC_URL     this server's address, for the confirmation link
Without the user, the password or the address, or with one still a placeholder (CHANGE_ME),
nothing is asked or sent.
"""

from __future__ import annotations

import hashlib
import html
import logging
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any, Dict, Iterator, List, Optional, Set

from app.blocks import _base, tasks
from app.brain import lang, task_diff
from app.features import users_store
from app.utils.time import as_utc

logger = logging.getLogger(__name__)

# At most this many emails an hour to one account; the last one gathers the rest.
ACCOUNT_CAP = 20
HOUR = timedelta(hours=1)
LINK_LIVES = timedelta(hours=24)
# A second link inside this is not sent: the same address waits, another is refused.
RESEND_AFTER = timedelta(minutes=5)
# At most this many links to one account in LINKS_WINDOW, whatever the address.
LINKS_A_DAY = 5
LINKS_WINDOW = timedelta(hours=24)
# The accounts whose held results are being emailed now (`flush`).
_flushing: Set[str] = set()
_flushing_lock = threading.Lock()
# One email, from the line opened to the server's last answer, ends in this.
TOTAL_S = 30
# `answers` waits this long at each step, and what it found out holds this long (seconds).
ANSWERS_IN, ANSWERED_FOR = 6, 60
_answered_at: Optional[float] = None
HELD, SENT, FAILED = "held", "sent", "failed"
# After a failed send: the first wait (doubled each time, to the longest), and how long it is tried.
RETRY_AFTER, RETRY_AT_MOST, RETRY_FOR = timedelta(minutes=1), timedelta(hours=1), timedelta(hours=24)
# The email itself was refused; any other fault is the way out, the same for every email.
_REFUSED = (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError, ValueError)
_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _setting(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


# A value left to fill by hand on the dashboard is no value: nothing is asked or sent with it.
_PLACEHOLDERS = frozenset({"change_me", "changeme", "todo", "xxx"})


def ready() -> bool:
    return all(_setting(n) and _setting(n).lower() not in _PLACEHOLDERS
               for n in ("SANDY_SMTP_USER", "SANDY_SMTP_PASSWORD", "SANDY_PUBLIC_URL"))


def _post(to: str, subject: str, body: str, html: str = "") -> None:
    """One email out, plain text with its HTML beside it when given; an OSError (smtplib's
    errors are) when it did not leave."""
    user = _setting("SANDY_SMTP_USER")
    msg = EmailMessage()
    msg["From"] = _setting("SANDY_EMAIL_FROM", user)
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype="html")
    with _signed_in(TOTAL_S) as server:
        server.send_message(msg)


@contextmanager
def _signed_in(wait_s: float) -> Iterator[smtplib.SMTP]:
    """The mail server, signed in to; an OSError when it does not let us."""
    host, port = _setting("SANDY_SMTP_HOST", "smtp.gmail.com"), int(_setting("SANDY_SMTP_PORT", "587"))
    context = ssl.create_default_context()
    line = _within(smtplib.SMTP_SSL)(host, port, timeout=wait_s, context=context) if port == 465 \
        else _within(smtplib.SMTP)(host, port, timeout=wait_s)
    with line as server:
        if port != 465:
            server.starttls(context=context)
        server.login(_setting("SANDY_SMTP_USER"), _setting("SANDY_SMTP_PASSWORD"))
        yield server


def answers() -> bool:
    """Whether the mail server lets us in now, before he is told something is on its way. The same
    for every address, so it says nothing of his; a yes is good for `ANSWERED_FOR`."""
    global _answered_at
    if _answered_at is not None and time.monotonic() - _answered_at < ANSWERED_FOR:
        return True
    try:
        with _signed_in(ANSWERS_IN):
            _answered_at = time.monotonic()
            return True
    except (OSError, ValueError) as exc:
        logger.error("[mail] the mail server does not let us in: %s", type(exc).__name__)
        return False


def post(to: str, subject: str, body: str) -> None:
    """One plain email for another feature (`features/email_codes.py`), once `ready`; `_post`'s errors."""
    _post(to, subject, body)


def _within(smtp: type) -> type:
    """``smtp`` (smtplib's class, read when sending) with one deadline for the whole email:
    `smtplib`'s timeout is for each wait, and a server answering a byte at a time held the
    thread for ever. Past `TOTAL_S`, a `TimeoutError` (an OSError, the way out failing)."""
    class Within(smtp):
        def __init__(self, *args, **kwargs):
            self._until = time.monotonic() + TOTAL_S
            super().__init__(*args, **kwargs)

        def _left(self) -> float:
            left = self._until - time.monotonic()
            if left <= 0:
                raise TimeoutError("the mail server did not answer in time")
            return left

        def _get_socket(self, host, port, timeout):
            return super()._get_socket(host, port, min(timeout, self._left()))

        def send(self, s):
            if self.sock:
                self.sock.settimeout(self._left())
            return super().send(s)

        def getreply(self):
            if self.sock and not isinstance(self.file, _Lines):
                self.file = _Lines(self.sock, self._left)
            return super().getreply()
    return Within


class _Lines:
    """The server's answer, a line at a time, each read given only the time left."""

    def __init__(self, sock, left):
        self._sock, self._left, self._buf = sock, left, b""

    def readline(self, limit: int = -1) -> bytes:
        while b"\n" not in self._buf and (limit < 0 or len(self._buf) < limit):
            self._sock.settimeout(self._left())
            chunk = self._sock.recv(4096)
            if not chunk:
                break
            self._buf += chunk
        cut = (self._buf.find(b"\n") + 1) or len(self._buf)
        if limit >= 0:
            cut = min(cut, limit)
        line, self._buf = self._buf[:cut], self._buf[cut:]
        return line

    def close(self) -> None:
        self._buf = b""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _clean(address: str) -> str:
    address = str(address or "").strip().lower()
    if len(address) > 254 or not _ADDRESS.match(address):
        raise ValueError("bad_address")
    return address


def status(user_id: str) -> Dict[str, Any]:
    saved = users_store.get_notify_email(user_id)
    return {"address": saved.get("address", ""), "confirmed": bool(saved.get("confirmed")),
            "ready": ready()}


def ask_to_confirm(user_id: str, address: str) -> str:
    """Send the link: "sent", "pending" (one went to it a moment ago) or "confirmed" (nothing
    to do). ValueError `bad_address` / `too_soon` / `too_many` (LINKS_A_DAY reached),
    RuntimeError `not_set_up`, OSError when the link did not leave."""
    address = _clean(address)
    if not ready():
        raise RuntimeError("not_set_up")
    saved = users_store.get_notify_email(user_id)
    same = saved.get("address") == address
    if same and saved.get("confirmed"):
        return "confirmed"
    asked = as_utc(saved.get("asked_at"))
    if asked and not saved.get("confirmed") and _now() - asked < RESEND_AFTER:
        if same:
            return "pending"
        raise ValueError("too_soon")
    at = _now().replace(microsecond=0)
    if not users_store.take_notify_link(user_id, at, at - LINKS_WINDOW, LINKS_A_DAY):
        raise ValueError("too_many")
    token = secrets.token_urlsafe(32)
    link = f"{_setting('SANDY_PUBLIC_URL').rstrip('/')}/api/notify/email/confirm?t={token}"
    try:
        with lang.speaking_to(user_id):
            _post(address, lang.say("mail_confirm_subject"), lang.say("mail_confirm_body", link=link))
    except OSError:
        users_store.give_back_notify_link(user_id, at)
        raise
    users_store.set_notify_email(user_id, {"address": address, "confirmed": False,
                                           "token": _hash(token), "asked_at": _now()})
    return "sent"


def link_owner(token: str) -> Optional[str]:
    """The account whose live link this is; None for a wrong, used or old one. Reads only."""
    uid = users_store.user_by_notify_token(_hash(str(token or "")))
    if not uid:
        return None
    asked = as_utc(users_store.get_notify_email(uid).get("asked_at"))
    return uid if asked and _now() - asked <= LINK_LIVES else None


def confirm(token: str) -> Optional[str]:
    """The account the link confirmed, once (its button, never the opening); None for a wrong,
    used or old one."""
    uid = link_owner(token)
    if not uid:
        return None
    saved = users_store.get_notify_email(uid)
    users_store.set_notify_email(uid, {"address": saved["address"], "confirmed": True})
    return uid


def forget(user_id: str) -> None:
    users_store.set_notify_email(user_id, None)


def _address(user_id: str) -> str:
    saved = users_store.get_notify_email(user_id)
    return saved.get("address", "") if saved.get("confirmed") else ""


def _one_line(text: str) -> str:
    return " ".join(str(text or "").split())[:120]


def _subject(rows: List[Dict[str, Any]]) -> str:
    """What is new, from the newest result's first line, and how many more came with it."""
    newest = _unmarked(str(rows[-1].get("body") or rows[-1].get("title") or "")).strip().splitlines() or [""]
    items = rows[-1].get("items") or []
    # A watched page's: its kind of change and its first item («جديد على …: «…»»).
    line = (f'{lang.say("page_" + items[0]["op"], site=str(rows[-1].get("site") or ""))} '
            f'«{task_diff.short(items[0].get("title"))}»' if items else _one_line(newest[0]))[:90]
    if len(rows) == 1:
        return lang.say("mail_result_subject", line=line)
    return lang.say("mail_results_subject", line=line, n=len(rows) - 1)


def task_link_token(user_id: str, task_id: str) -> str:
    """A link for one task of one account, signed: its buttons in the email. "" with no key."""
    import base64
    import hmac
    from app import config
    if not config.JWT_SECRET:
        return ""
    body = base64.urlsafe_b64encode(f"{user_id}:{task_id}".encode()).decode().rstrip("=")
    sig = hmac.new(config.JWT_SECRET.encode(), body.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{body}.{sig}"


def read_task_link(token: str) -> Optional[tuple]:
    """(account, task) a link names, or None for one that is not ours."""
    import base64
    import hmac
    body, _, sig = str(token or "").partition(".")
    if not body or not sig:
        return None
    try:
        uid, _, tid = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)).decode().partition(":")
    except (ValueError, UnicodeDecodeError):
        return None
    good = task_link_token(uid, tid)
    return (uid, tid) if good and hmac.compare_digest(good.encode(), str(token).encode()) else None


def _links(row: Dict[str, Any]) -> Optional[tuple]:
    """(open, stop) for a result's task, or None with no key or no address to point at."""
    from app.utils.user_profiles import current_user_id
    token = task_link_token(current_user_id() or "", str(row.get("task_id") or ""))
    base = _setting("SANDY_PUBLIC_URL").rstrip("/")
    if not token or not base:
        return None
    return f"{base}/api/notify/task/open?t={token}", f"{base}/api/notify/task/stop?t={token}"


def _when(at: Any) -> str:
    """When it happened on his clock, as people say it (`lang.day_and_time`)."""
    from app.brain.when import aware_utc
    from app.utils.time import USER_TZ
    return lang.day_and_time(aware_utc(at).astimezone(USER_TZ)) if isinstance(at, datetime) else ""


# A name in «…» keeps its own direction among words of the other one: «orange» in an Arabic
# line, «ليمون» in an English one. The plain copy isolates it with the Unicode marks, the HTML
# with <bdi>.
_NAME = re.compile(r"«([^«»\n]+)»")
_FSI, _PDI = "\u2068", "\u2069"


def _isolated(text: str) -> str:
    return _NAME.sub(lambda m: f"«{_FSI}{m.group(1)}{_PDI}»", text)


def _isolated_html(escaped: str) -> str:
    return _NAME.sub(lambda m: f"«<bdi>{m.group(1)}</bdi>»", escaped)


def _lines_html(text: str) -> str:
    """Each line its own block with the language's direction, every name isolated."""
    side = "rtl" if lang.current() == lang.AR else "ltr"
    return "".join(f'<div dir="{side}">{_isolated_html(html.escape(ln))}</div>'
                   for ln in _guillemets(text).splitlines() if ln.strip())


# A model's Markdown is never the email's: its links keep their words, its marks go.
_MD_LINK = re.compile(r"\[([^\]\n]+)\]\([^)\s]*\)")
_MD_MARKS = re.compile(r"\*\*|__|`|^#{1,6}\s+", re.M)
# A watched page's items shown, then «and N more» linking the task.
MAX_ITEMS = task_diff.MAX_TOLD


def _unmarked(text: str) -> str:
    return _MD_MARKS.sub("", _MD_LINK.sub(r"\1", text))


def _web(url: str) -> bool:
    return str(url or "").lower().startswith(("https://", "http://"))


def _head(row: Dict[str, Any]) -> str:
    """A watched page's opening line: the first of its body (`task_diff.page_body`)."""
    return (_unmarked(str(row.get("body") or "")).strip().splitlines() or [""])[0]


def _groups(items: List[Dict[str, Any]]) -> List[tuple]:
    """The items shown by their kind of change, (the kind's line or "" when there is one kind, items)."""
    shown = items[:MAX_ITEMS]
    ops = [op for op in task_diff.PAGE_OPS if any(i.get("op") == op for i in shown)]
    return [(lang.say(f"page_op_{op}") if len(ops) > 1 else "", [i for i in shown if i.get("op") == op])
            for op in ops]


def _items_plain(row: Dict[str, Any]) -> List[str]:
    """The items in the plain copy: its opening line, then one «• title» a line, its address on
    the line after it."""
    items, lines = row.get("items") or [], [_head(row)]
    for kind, group in _groups(items):
        lines += [kind] if kind else []
        for i in group:
            lines.append(f"• {task_diff.short(i.get('title'))}")
            if _web(i.get("url")):
                lines.append(f"  {i['url']}")
    if len(items) > MAX_ITEMS:
        lines.append(lang.say("mail_more", n=lang.number(len(items) - MAX_ITEMS)))
    return lines + [str(n) for n in row.get("notes") or []]


def _block(row: Dict[str, Any], titled: bool) -> str:
    """One result: what changed, when (his clock), how things are now, and its two links."""
    lines = [f"«{_one_line(row.get('title'))}»"] if titled else []
    if row.get("items"):
        lines += _items_plain(row)
    else:
        lines.append(_unmarked(str(row.get("body") or "").strip()))
    lines.append(lang.say("mail_at", time=_when(row.get("at"))))
    if row.get("state"):
        lines.append(lang.say("mail_now", state=row["state"]))
    links = _links(row)
    if links:
        lines += [f"{lang.say('mail_open_task')}: {links[0]}", f"{lang.say('mail_stop_task')}: {links[1]}"]
    return "\n".join(lines)


def _button(href: str, label: str, filled: bool) -> str:
    colors = (f"background:{_ACCENT};color:#fff" if filled
              else f"background:#fff;color:{_ACCENT};border:1px solid {_ACCENT}")
    return (f'<a href="{html.escape(href, quote=True)}" style="display:inline-block;{colors};'
            f'text-decoration:none;border-radius:10px;padding:8px 14px;margin:10px 0 0 6px;'
            f'font-size:14px">{html.escape(label)}</a>')


def _rtl(text: str) -> str:
    """Arabic reads right to left in a plain-text email too: each line starts with the mark."""
    if lang.current() != lang.AR:
        return text
    return "\n".join(f"\u200f{ln}" if ln.strip() else ln for ln in text.splitlines())


_QUOTED = re.compile(r'"([^"\n]+)"|“([^”\n]+)”')


def _guillemets(text: str) -> str:
    """«…» for "…" and “…”, as Sandy writes them."""
    return _QUOTED.sub(lambda m: f"«{m.group(1) or m.group(2)}»", text)


# Sandy's own blue (the app's `Theme.Colors.accent` and `accentDeep`).
_ACCENT, _DEEP = "#0077B6", "#005B8F"


def _buttons(row: Dict[str, Any]) -> str:
    links = _links(row)
    if not links:
        return ""
    return (f'<div>{_button(links[0], lang.say("mail_open_task"), True)}'
            f'{_button(links[1], lang.say("mail_stop_task"), False)}</div>')


def _item_html(item: Dict[str, Any]) -> str:
    """One item: a link by its title, in its own direction; only a web address is a link."""
    title = f'<bdi>{html.escape(task_diff.short(item.get("title")))}</bdi>'
    if not _web(item.get("url")):
        return f'<span dir="auto">{title}</span>'
    return f'<a href="{html.escape(item["url"], quote=True)}" dir="auto">{title}</a>'


def _items_html(row: Dict[str, Any]) -> str:
    """A watched page's items, built here from (title, url), every word escaped."""
    side = "rtl" if lang.current() == lang.AR else "ltr"
    start = "right" if side == "rtl" else "left"
    items = row.get("items") or []
    parts = [f'<div dir="{side}" style="font-weight:600">{html.escape(_head(row))}</div>']
    for kind, group in _groups(items):
        if kind:
            parts.append(f'<div dir="{side}">{html.escape(kind)}</div>')
        parts.append(f'<ul dir="{side}" style="margin:4px 0 8px;padding-{start}:20px">'
                     + "".join(f'<li style="margin:3px 0">{_item_html(i)}</li>' for i in group) + "</ul>")
    if len(items) > MAX_ITEMS:
        more = html.escape(lang.say("mail_more", n=lang.number(len(items) - MAX_ITEMS)))
        links = _links(row)
        parts.append(f'<div dir="{side}">' + (f'<a href="{html.escape(links[0], quote=True)}">{more}</a>'
                                              if links else more) + "</div>")
    notes = "\n".join(str(n) for n in row.get("notes") or [])
    return "".join(parts) + (f'<div style="font-size:13px;color:#555;margin-top:6px">{_lines_html(notes)}</div>'
                             if notes else "")


def _card(inner: str) -> str:
    side = "right" if lang.current() == lang.AR else "left"
    return (f'<div style="background:#fff;border-radius:14px;padding:16px 18px;margin:0 0 12px;'
            f'border-{side}:4px solid {_ACCENT}">{inner}</div>')


def _page(cards: str, footer: str) -> str:
    """The email's page in Sandy's colours, around its cards."""
    rtl = lang.current() == lang.AR
    return (f'<!doctype html><html lang="{lang.current()}" dir="{"rtl" if rtl else "ltr"}">'
            f'<head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            f'</head><body style="margin:0;background:#EEF6FB;font-family:-apple-system,'
            f'Segoe UI,Tahoma,sans-serif;text-align:{"right" if rtl else "left"}">'
            f'<div style="max-width:560px;margin:0 auto;padding:24px 16px">'
            f'<div style="font-size:22px;font-weight:700;color:{_ACCENT};margin-bottom:16px">'
            f'{html.escape(lang.say("mail_brand"))}</div>{cards}'
            f'<div style="font-size:12px;color:#777;margin-top:16px">'
            f'{html.escape(footer)}</div></div></body></html>')


def _html(rows: List[Dict[str, Any]], titled: bool) -> str:
    """The same email, simple and tidy in Sandy's colours: a card per result."""
    cards = []
    for r in rows:
        title = (f'<div style="font-size:13px;color:{_DEEP};font-weight:600;margin-bottom:6px">'
                 f'{_lines_html("«" + _one_line(r.get("title")) + "»")}</div>') if titled else ""
        state = (f'<div style="font-size:13px;color:#555;margin-top:6px">'
                 f'{_lines_html(lang.say("mail_now", state=r["state"]))}</div>') if r.get("state") else ""
        cards.append(_card(
            f'{title}<div style="font-size:16px;line-height:1.6;color:#111">'
            f'{_items_html(r) if r.get("items") else _lines_html(_unmarked(str(r.get("body") or "").strip()))}</div>'
            f'<div style="font-size:12px;color:#888;margin-top:8px">'
            f'{_lines_html(lang.say("mail_at", time=_when(r.get("at"))))}</div>{state}'
            f'{_buttons(r)}'))
    return _page("".join(cards), lang.say("mail_footer"))


def _compose(rows: List[Dict[str, Any]]) -> tuple:
    """(subject, plain text, HTML)."""
    titled = len({_one_line(r.get("title")) for r in rows}) > 1
    body = "\n\n———\n\n".join(_block(r, titled) for r in rows)
    return (_guillemets(_subject(rows)),
            _rtl(_isolated(_guillemets(f"{body}\n\n—\n{lang.say('mail_footer')}"))), _html(rows, titled))


def _last_slot(at: str, now: datetime) -> datetime:
    """The latest «at» on his clock that is not after now."""
    from app.utils.time import USER_TZ
    hour, minute = (int(x) for x in at.split(":"))
    local = now.astimezone(USER_TZ)
    slot = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if slot > local:
        slot -= timedelta(days=1)
    return slot.astimezone(timezone.utc)


def _due(coll, task_id: str, now: datetime) -> bool:
    """Whether this task's held results may go now, the way he said."""
    row = tasks.get(task_id) or {}
    if tasks.quiet(task_id):     # its held results wait with it
        return False
    way = tasks.how(row)
    if way["mode"] == tasks.INSTANT:
        return True
    if way["mode"] == tasks.DAILY and tasks.hour_of(row) == way["at"]:
        return True                 # it runs at his hour: what it found is of now
    if way["mode"] == tasks.DAILY:
        # Its summary goes at his hour with what was held before it; what came after waits.
        first = list(coll.find({"task_id": task_id, "email": HELD}).sort("held_at", 1).limit(1))
        return bool(first) and as_utc(first[0].get("held_at") or first[0]["at"]) <= _last_slot(
            way["at"], now)
    last = list(coll.find({"task_id": task_id, "email": SENT}).sort("emailed_at", -1).limit(1))
    return not last or now - as_utc(last[0]["emailed_at"]) >= way["hours"] * HOUR


def _sent_this_hour(coll, now: datetime) -> int:
    return len(coll.distinct("email_id", {"email": SENT, "emailed_at": {"$gt": now - HOUR}}))


def _email(coll, address: str, uid: str, rows: List[Dict[str, Any]]) -> None:
    """In the language its task was asked in (each result keeps it); a gathered email of tasks
    in two languages is in his own."""
    langs = {r.get("lang") for r in rows}
    language = langs.pop() if len(langs) == 1 and None not in langs else lang.for_user(uid)
    with lang.using(language, uid):
        subject, body, page = _compose(rows)
    _post(address, subject, body, page)
    coll.update_many({"_id": {"$in": [r["_id"] for r in rows]}},
                     {"$set": {"email": SENT, "emailed_at": _now(), "email_id": _base.new_id()}})


def _waits(rows: List[Dict[str, Any]], now: datetime) -> bool:
    """Whether a send of these failed and its next try is still ahead."""
    return any(r.get("email_next_at") and as_utc(r["email_next_at"]) > now for r in rows)


def _put_off(coll, rows: List[Dict[str, Any]], now: datetime) -> None:
    """A send of these failed: tried again later, each wait twice the last. What has failed for
    RETRY_FOR is given up, and the newest of it says so where he reads it, in the app."""
    from app.utils.ltm_crypto import encrypt_field
    over = [r for r in rows if r.get("email_failed_at") and now - as_utc(r["email_failed_at"]) >= RETRY_FOR]
    for r in rows:
        if r in over:
            continue
        tries = int(r.get("email_tries") or 0)
        coll.update_one({"_id": r["_id"]}, {"$set": {
            "email_tries": tries + 1, "email_failed_at": r.get("email_failed_at") or now,
            "email_next_at": now + min(RETRY_AFTER * 2 ** min(tries, 10), RETRY_AT_MOST)}})
    if not over:
        return
    logger.error("[mail] gave up on %d result(s) after a day of failed sends", len(over))
    coll.update_many({"_id": {"$in": [r["_id"] for r in over]}}, {"$set": {"email": FAILED}})
    last = over[-1]
    with lang.using(last.get("lang") or lang.AR, last.get("user_id") or ""):
        body = f"{last.get('body') or ''}\n\n{lang.say('mail_gave_up')}".strip()
    coll.update_one({"_id": last["_id"]}, {"$set": {"body": encrypt_field(body)}})


def send(row: Dict[str, Any]) -> None:
    """The channel (`notify.CHANNELS`): hold the result, then send what may go now. Nothing for
    an address not confirmed."""
    from app import notify
    from app.utils.user_profiles import current_user_id

    coll = _base.coll(notify.RESULTS)
    if coll is None or not ready() or not _address(current_user_id() or ""):
        return
    coll.update_one({"_id": row["id"]}, {"$set": {"email": HELD, "held_at": _now()}})
    flush()


def flush() -> None:
    """The current user's held results that may go now. One at a time for an account: a task that
    just ended and the minute runner both come here, and each would email what the other is still
    sending; what the second one held goes with the next minute's."""
    from app import notify
    from app.features import stop_all
    from app.utils.user_profiles import current_user_id

    uid, coll = current_user_id() or "", _base.coll(notify.RESULTS)
    address = _address(uid) if coll is not None and ready() else ""
    if not address or stop_all.stopped(uid):
        return                      # stopped with everything: held until he brings it back
    with _flushing_lock:
        if uid in _flushing:
            return
        _flushing.add(uid)
    try:
        _send_due(coll, address, uid)
    finally:
        with _flushing_lock:
            _flushing.discard(uid)


def _send_due(coll, address: str, uid: str) -> None:
    """Each task's held results the way he said, at most ACCOUNT_CAP emails an hour: the last
    one gathers every result that was due."""
    from app import notify
    from app.features import stop_all

    if stop_all.stopped(uid):   # he stopped everything: what is held waits for his «go on»
        return
    now = _now()
    held: Dict[str, List[Dict[str, Any]]] = {}
    for r in coll.find({"email": HELD}).sort("at", 1):
        held.setdefault(str(r.get("task_id") or ""), []).append(notify.opened(r))
    due = [t for t in held if not _waits(held[t], now) and _due(coll, t, now)]
    for n, task_id in enumerate(due):
        sent = _sent_this_hour(coll, now)
        if sent >= ACCOUNT_CAP:
            return
        gathers = sent == ACCOUNT_CAP - 1 and n < len(due) - 1
        rows = [r for t in due[n:] for r in held[t]] if gathers else held[task_id]
        try:
            _email(coll, address, uid, rows)
        except _REFUSED as exc:
            # This one alone: the next task's email still goes.
            logger.warning("[mail] an email was refused: %s", type(exc).__name__)
            _put_off(coll, rows, now)
        except (OSError, RuntimeError) as exc:
            logger.warning("[mail] no email leaves now: %s", type(exc).__name__)
            _put_off(coll, [r for t in due[n:] for r in held[t]], now)
            return
        if gathers:
            return


def weekly(user_id: str, text: str, offers: List[str]) -> bool:
    """His weekly summary (`features/weekly_summary.py`) to his confirmed address, in the email's
    own look: her words, then each suggestion in its own words with a link that opens the app's
    Suggestions screen, where it is answered (never here). False with no address; an OSError when
    it did not leave."""
    address = _address(user_id) if ready() else ""
    if not address:
        return False
    link = f"{_setting('SANDY_PUBLIC_URL').rstrip('/')}/api/notify/suggestions/open?lang={lang.current()}"
    words = _unmarked(str(text or "").strip())
    plain = [words]
    cards = [_card(f'<div style="font-size:16px;line-height:1.6;color:#111">{_lines_html(words)}</div>')]
    if offers:
        plain += ["", lang.say("weekly_offers_head")]
        plain += [f"• {o}\n  {lang.say('weekly_offer_open')}: {link}" for o in offers]
        cards.append(_card(
            f'<div style="font-size:13px;color:{_DEEP};font-weight:600;margin-bottom:6px">'
            f'{_lines_html(lang.say("weekly_offers_head"))}</div>'
            + "".join(f'<div style="font-size:15px;line-height:1.6;color:#111;margin-top:8px">'
                      f'{_lines_html(o)}{_button(link, lang.say("weekly_offer_open"), False)}</div>'
                      for o in offers)))
    body = "\n".join(plain) + f"\n\n—\n{lang.say('weekly_footer')}"
    _post(address, lang.say("weekly_subject"), _rtl(_isolated(_guillemets(body))),
          _page("".join(cards), lang.say("weekly_footer")))
    return True
