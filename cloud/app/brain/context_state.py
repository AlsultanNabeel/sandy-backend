"""What is on his plate right now, for the prompt («وضعه هلأ»): lists, reminders, today's log,
devices, his focus session, work still running."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from app.blocks import entries, habits
from app.blocks.kinds import LIST, LOG, get_kind
from app.brain.prompt_lines import plain, when_of
from app.brain.tools_schedules import RANG_WINDOW
from app.features import focus_store
from app.utils.thread_pool import at_once
from app.utils.time import USER_TZ

STATE_ROWS = 15
# Log kinds the state block leaves out: facts have their own block, the rest are not edited by hand.
_NOT_SHOWN = ("fact", "summary", "habit", "mood")


def _jobs_lines() -> List[str]:
    """His background jobs still running, with the jobs' switch on (`features/jobs`)."""
    from app.features import jobs
    from app.utils.user_profiles import current_user_id
    return jobs.state_lines() if jobs.offered(current_user_id() or "") else []


def _coming_line() -> str:
    """He told her he is on his way home (`features/idle_life`), with the switch on."""
    from app.features import idle_life
    from app.utils.user_profiles import current_user_id
    return idle_life.coming_line() if idle_life.offered(current_user_id() or "") else ""


def state_block(rows: int = STATE_ROWS) -> str:
    """What is on his plate right now, with ids, so a vague mention («تذكير الأكل»)
    is resolved by understanding and acted on by id, not by matching words."""
    from app.blocks import items, schedules

    parts: List[str] = []
    now = datetime.now(timezone.utc)
    # Every read at once (they are independent), each put where it always stood: the habits'
    # progress, his jobs and his way home too, which each waited a round trip of their own
    # after the rest (20 Dec 2026). The progress is read whether or not a habit is shown; it
    # costs no wait beside the others, and it is shown only under a habits list.
    # The soonest due and the newest, not the oldest: a long list must not hide either.
    (soon, newest, upcoming, logged, scenes, devices, fired, focus, progress, jobs_open,
     coming) = (f.result() for f in at_once(
        lambda: items.list_items(None, done=False, due_after=now - timedelta(days=30),
                                 order="due", limit=rows * 2),
        lambda: items.list_items(None, done=False, order="newest", limit=rows * 2),
        # Reminders only: a message to his future self stays sealed until it is due.
        lambda: schedules.list_schedules("reminder", status="pending", limit=rows),
        lambda: _logged_today(rows),
        lambda: schedules.list_schedules("scene", status="pending", limit=rows),
        devices_line,
        lambda: schedules.list_schedules("reminder", fired_since=now - RANG_WINDOW, limit=rows),
        # His focus session, so «قديش ضايل؟» or «وقّفي التركيز» is about the one that runs.
        focus_store.focus_status,
        habits.progress,
        _jobs_lines,
        _coming_line))
    seen: set = set()
    open_items = [i for i in soon + newest if not (i["id"] in seen or seen.add(i["id"]))]
    by_list: Dict[str, List[str]] = {}
    for i in open_items:
        due = f" (موعدها {when_of(i.get('due'))})" if i.get("due") else ""
        by_list.setdefault(i.get("list") or "", []).append(f"- {i.get('text', '')}{due} #{i['id']}")
    for name, lines in by_list.items():
        row = get_kind(LIST, name)
        label = f"{row.ar} ({name})" if row else name
        parts.append(f"قائمة {label}:\n" + "\n".join(lines[:rows]))
    if upcoming:
        parts.append("التذكيرات الجاية:\n" + "\n".join(
            f"- {s.get('text', '')} ({when_of(s.get('fire_at'))}"
            f"{', بتتكرر' if s.get('recurrence') else ''}"
            f"{', منبه' if (s.get('payload') or {}).get('important') else ''}) #{s['id']}" for s in upcoming))
    if logged:
        parts.append("سجّل اليوم:\n" + "\n".join(logged))
    timers = [s for s in scenes if (s.get("payload") or {}).get("asked")]
    if timers:
        parts.append("أوامر أجهزة جاية:\n" + "\n".join(
            f"- {s.get('text', '')} ({when_of(s.get('fire_at'))}) #{s['id']}" for s in timers))
    if devices:
        parts.append(devices)
    rang = [s for s in fired if s.get("status") == "sent" or s.get("recurrence")]
    if rang:
        parts.append("رنّ قبل شوي:\n" + "\n".join(f"- {s.get('text', '')} #{s['id']}" for s in rang))
    if any(p.startswith("قائمة العادات") for p in parts):
        # The same numbers the app shows («كم يوم التزمت؟»), from one place.
        parts.append(f"التزامه بالعادات: {progress['committed_days']} يوم التزم فيه بكل عادات "
                     f"اليوم، والسلسلة هلأ {progress['streak']} يوم ورا بعض.")
    if focus.get("active"):
        parts.append(_focus_line(focus))
    if jobs_open:
        parts.append("شغل بالخلفية:\n" + "\n".join(jobs_open))
    if coming:
        parts.append(coming)
    if not parts:
        return "وضعه هلأ: ما عنده مهام مفتوحة ولا تذكيرات جاية."
    return "وضعه هلأ (استعملي الـ id لما تعدّلي):\n" + "\n\n".join(parts)


def _focus_line(s: Dict[str, Any]) -> str:
    """His running focus session (`focus_store.focus_status`) in one line."""
    phase = "استراحة" if s.get("phase") == "break" else "تركيز"
    label = f" على «{s['label']}»" if s.get("label") else ""
    return (f"جلسة تركيز شغّالة{label}: {phase}، جولة {s.get('cycle_idx', 1)} من {s.get('cycles', 1)}، "
            f"ضايل {s.get('remaining_min', 0)} دقيقة (focus؛ ما تبلّشي وحدة تانية).")


def devices_line() -> str:
    """His devices by name and room, so «طفّي كل الأضواء» or «ضو المطبخ» lands on them
    (their state is read with device_state, when asked)."""
    from app.features.device_store import list_devices

    found = list_devices()
    if not found:
        return ""
    return "أجهزته: " + "، ".join(
        f"{d['label']} ({d['name']}{'، ' + d['room'] if d.get('room') else ''})" for d in found[:40])


def _logged_today(rows: int) -> List[str]:
    """Today's log lines with ids, so «لا قصدي أربعين» or «احذفي هالمصروف» lands on the row."""
    start = datetime.now(USER_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    lines = []
    for e in entries.list_entries(since=start, exclude=_NOT_SHOWN, limit=rows):
        text = plain(e)
        if not text:
            continue
        row = get_kind(LOG, e.get("kind") or "")
        lines.append(f"- {row.ar if row else e.get('kind')}: {text}{_money(e.get('data') or {})} #{e['id']}")
    return lines


def _money(data: Dict[str, Any]) -> str:
    """« (1200 ILS, paid 20 USD)»; "" for a row with no amount."""
    said = [f"{label}{data[amount]:g} {data.get(currency) or ''}".strip()
            for label, amount, currency in (("", "amount", "currency"), ("paid ", "paid", "paid_currency"))
            if isinstance(data.get(amount), (int, float))]
    return f" ({', '.join(said)})" if said else ""
