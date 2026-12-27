"""A task of whole days runs at his hour and tells what it finds then (`blocks/tasks.py`,
`brain/task_runner.py`, `notify/mail.py`): from the first day, at the hour he named, on the hour
he changed it to; a regular report goes out changed or not; and nothing goes out once he has
stopped, paused or deleted it, even in the middle of its run."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app import notify
from app.blocks import _base, items, schedules, tasks
from app.brain import background, lang, task_runner, tools, tools_tasks
from app.brain.ctx import TurnCtx
from app.features import stop_all
from app.notify import mail
from app.services import schedule_runner
from app.utils.time import USER_TZ, as_utc
from app.utils.user_profiles import active_user_profile_context

WEATHER = {"title": "الطقس", "instructions": "كل يوم الساعة ٨ ابعتيلي الطقس", "every_minutes": 1440,
           "check_tool": "weather", "check_args": {"city": "غزة"}}


@pytest.fixture
def world(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"tasks": ["userA"], "browser": ["userA"]}')
    for k, v in {"SANDY_SMTP_USER": "s@example.com", "SANDY_SMTP_PASSWORD": "p",
                 "SANDY_PUBLIC_URL": "https://sandy.example"}.items():
        monkeypatch.setenv(k, v)
    out = NS(db=brain_db, sent=[], sky=["22 درجة"], asked=[], hook=[], answer=["الطقس: {}"])
    monkeypatch.setattr(mail, "_post", lambda to, subject, body, html="": out.sent.append(body))
    monkeypatch.setattr(notify, "CHANNELS", [mail.send])
    monkeypatch.setattr("app.features.weather.get_weather", lambda city: {"t": out.sky[0]} if out.sky[0] else None)
    monkeypatch.setattr("app.features.weather.format_weather_for_prompt", lambda data, day: data["t"])

    def call(what, messages, **kw):
        out.asked.append(messages)
        for h in out.hook:
            h()
        return NS(choices=[NS(message=NS(content=out.answer[0].format(out.sky[0]), tool_calls=None))])
    monkeypatch.setattr(background, "call", call)
    brain_db["sandy_users"].insert_one({"_id": "userA", "language": "ar"})
    mail.ask_to_confirm("userA", "a@example.com")
    assert mail.confirm(out.sent.pop().split("t=")[1].split()[0]) == "userA"
    return out


def _run(name, language="ar", **args):
    with active_user_profile_context(A), lang.using(language):
        return tools.execute(name, args, TurnCtx(user_id="userA", message=str(args.pop("said", ""))))


def _row():
    with active_user_profile_context(A):
        (row,) = tasks.running()
    return row


def _clock(row):
    return as_utc(row["fire_at"]).astimezone(USER_TZ).strftime("%H:%M")


def _fire(at):
    with active_user_profile_context(A):
        return schedule_runner.run_due("userA", at, ("task",))


def test_a_daily_task_runs_at_his_hour_from_the_first_day_with_what_is_so_then(world):
    made = _run("task_create", notify_how="daily", notify_at="08:00", **WEATHER)
    assert made["ok"] and "كل يوم الساعة ٨ الصبح" in made["reply"]
    row = _row()
    assert _clock(row) == "08:00" and as_utc(row["fire_at"]) <= datetime.now(timezone.utc) + timedelta(days=1)
    world.sky[0] = "30 درجة"
    _fire(as_utc(row["fire_at"]))
    assert len(world.sent) == 1 and "30 درجة" in world.sent[0]
    # The next day, the same weather: a report goes out all the same.
    again = _row()
    assert as_utc(again["fire_at"]) - as_utc(row["fire_at"]) >= timedelta(hours=23) and _clock(again) == "08:00"


def test_a_report_is_told_when_nothing_changed(world):
    _run("task_create", at="08:00", **WEATHER)
    assert tasks.changes_of(_row()) == tasks.REPORT
    with active_user_profile_context(A):
        assert task_runner.run(_row(), "userA") and task_runner.run(_row(), "userA")
        assert len(notify.of_task(_row()["id"])) == 2


def test_a_reports_model_that_says_nothing_still_tells_how_things_are(world):
    world.answer[0] = "NOTHING"
    _run("task_create", at="08:00", **WEATHER)
    with active_user_profile_context(A):
        task_runner.run(_row(), "userA")
        assert "22 درجة" in notify.of_task(_row()["id"])[0]["body"]


@pytest.mark.parametrize("words, report", [
    ("كل يوم الساعة ٨ ابعتيلي الطقس", True), ("خبريني قديش صار المجموع كل يوم", True),
    ("كل أسبوع ابعتيلي شو فيها", True), ("ملخص مصاريفي كل يوم ٩ ونص المسا", True),
    ("every morning send me the weather", True), ("كل يوم شوفي السعر وقوليلي إذا تغيّر", False),
    ("كل يوم ابعتيلي الأخبار", False), ("راقبي سعر الدولار", False), ("tell me every day if it drops", False)])
def test_a_report_is_known_from_his_words(words, report):
    assert tools_tasks.asks_report(words) is report


@pytest.mark.parametrize("words, hour", [
    ("كل يوم الصبح شوفي الأخبار", "08:00"), ("كل يوم الساعة ٩ ونص المسا ابعتيلي", "21:30"),
    ("every day at 7 pm tell me", "19:00"), ("every morning check it", "08:00"),
    ("كل يوم شوفي إذا في موعد", ""), ("كل ساعة شوفي", "")])
def test_the_hour_is_read_from_his_words(words, hour):
    assert tools_tasks.said_hour(words) == hour


def test_every_morning_with_no_hour_is_eight_and_is_said(world):
    made = _run("task_create", **{**WEATHER, "instructions": "كل يوم الصبح ابعتيلي الطقس"})
    assert _clock(_row()) == "08:00" and "الساعة ٨ الصبح" in made["reply"]


@pytest.mark.parametrize("args", [{"at": "08:00"}, {"notify_how": "daily", "notify_at": "08:00"}])
def test_the_hour_of_a_daily_task_is_changed(world, args):
    _run("task_create", at="11:00", **WEATHER)
    out = _run("task_update", id=_row()["id"], every_minutes=1440, **args)
    assert out["ok"] and "الساعة ٨ الصبح" in out["reply"] and _clock(_row()) == "08:00"


def test_how_often_moves_the_next_run(world):
    now = datetime.now(timezone.utc)
    _run("task_create", at="11:00", **{**WEATHER, "every_minutes": 7 * 1440})
    tid = _row()["id"]
    assert as_utc(_row()["fire_at"]) > now + timedelta(days=5)
    _run("task_update", id=tid, every_minutes=15)
    assert as_utc(_row()["fire_at"]) <= datetime.now(timezone.utc) + timedelta(minutes=15)
    _run("task_update", id=tid, every_minutes=7 * 1440)
    assert as_utc(_row()["fire_at"]) > now + timedelta(days=6)


def test_a_task_kept_at_another_hour_than_its_summary_moves_to_it(world):
    with active_user_profile_context(A):
        spec = {"instructions": "x", "probe": {"tool": "weather", "args": {"city": "غزة"}}, "tools": ["weather"],
                "lang": "ar", "delivery": {"mode": "daily", "at": "08:00"}}
        at = datetime.now(USER_TZ).replace(hour=10, minute=0)
        tid = schedules.add("task", "قديمة", at, spec, recurrence="FREQ=MINUTELY;INTERVAL=1440")
        assert task_runner.run(schedules.get(tid), "userA") is None
        assert tasks.hour_of(schedules.get(tid)) == "08:00" and world.asked == []


@pytest.mark.parametrize("stop", ["all", "pause", "delete"])
def test_nothing_is_told_once_he_stopped_it_in_the_middle_of_its_run(world, stop):
    _run("task_create", at="08:00", **WEATHER)
    row = _row()
    world.hook.append({"all": lambda: stop_all.stop("userA"), "pause": lambda: tasks.pause(row["id"]),
                       "delete": lambda: tasks.remove(row["id"])}[stop])
    with active_user_profile_context(A):
        assert task_runner.run(row, "userA") is None
    assert world.sent == [] and not list(world.db[notify.RESULTS].find({}))
    assert bool(list(world.db[tasks.STATE].find({}))) is (stop != "delete")


def test_what_was_held_waits_while_it_is_paused(world):
    _run("task_create", **{**WEATHER, "every_minutes": 60, "notify_how": "every", "notify_hours": 3})
    tid = _row()["id"]
    with active_user_profile_context(A):
        notify.deliver(tid, "الطقس", "أول", "ar")
        notify.deliver(tid, "الطقس", "تاني", "ar")
        tasks.pause(tid)
        tasks.edit(tid, delivery={"mode": "instant"})
        notify.flush()
        assert len(world.sent) == 1
        tasks.resume(tid)
        notify.flush()
        assert len(world.sent) == 2


def test_a_source_that_is_down_is_a_failure_and_no_news(world):
    _run("task_create", **{**WEATHER, "instructions": "راقبي الطقس", "every_minutes": 60, "changes": "all"})
    world.sky[0] = ""
    with active_user_profile_context(A):
        assert task_runner.run(_row(), "userA") is None
        assert tasks.state(_row()["id"])["failures"] == 1
        world.sky[0] = "22 درجة"
        assert task_runner.run(_row(), "userA") is None
        assert notify.of_task(_row()["id"]) == []


@pytest.mark.parametrize("check, args", [
    ("recall", {"list": "بحبوح"}), ("recall", {"kind": "بحبوح"}), ("recall", {"list": "project", "project": "سطوح"}),
    ("device_state", {"device": "ثلاجة"}), ("weather", {"city": "غزة", "day": 9}), ("page_read", {"url": "مش رابط"})])
def test_a_watch_that_can_read_nothing_is_not_made(world, check, args):
    base = {**WEATHER, "check_tool": check, "check_args": args}
    out = _run("task_create", **base)
    assert not out["ok"] and out["reply"]
    with active_user_profile_context(A):
        assert tasks.running() == []
    _run("task_create", **WEATHER)
    assert not _run("task_update", id=_row()["id"], check_tool=check, check_args=args)["ok"]
    assert _row()["payload"]["probe"]["tool"] == "weather" and _row()["payload"]["probe"]["args"] == {"city": "غزة"}


def test_a_project_named_as_a_list_is_watched(world):
    with active_user_profile_context(A):
        items.add("project:المخزون", "رز")
    assert _run("task_create", **{**WEATHER, "check_tool": "recall", "check_args": {"list": "المخزون"}})["ok"]
    assert _row()["payload"]["probe"]["args"] == {"list": "project", "project": "المخزون"}


def test_the_same_task_under_another_name_is_not_made_twice(world):
    first = _run("task_create", at="08:00", **WEATHER)
    again = _run("task_create", at="08:00", **{**WEATHER, "title": "شغل"})
    assert not again["ok"] and again["id"] == first["id"] and "الطقس" in again["reply"]
    assert _run("task_update", id=first["id"], title="شغل")["ok"] and _row()["text"] == "شغل"
    # Another hour is another task.
    assert _run("task_create", at="20:00", **WEATHER)["ok"]


def test_a_name_that_is_no_task_hands_back_those_he_has(world):
    _run("task_create", **WEATHER)
    out = _run("task_update", match_text="سعر الدهب", title="شغل")
    assert not out["ok"] and [t["title"] for t in out["running"]] == ["الطقس"]


def test_new_words_drop_what_was_worth_telling_before(world):
    _run("task_create", notify_when="الاخبار الجديدة عن غزة", **WEATHER)
    _run("task_update", id=_row()["id"], instructions="تابعي أخبار الضفة")
    assert _row()["payload"]["notify_when"] == ""


@pytest.mark.parametrize("no", ["no", "maybe", False])
def test_a_no_sent_as_words_pauses_nothing(world, no):
    _run("task_create", **WEATHER)
    assert not _run("task_update", id=_row()["id"], pause=no)["ok"]
    assert _row()["status"] == "pending"


def test_words_that_are_a_list_make_no_task(world):
    assert not _run("task_create", **{**WEATHER, "title": ["a"], "instructions": {"b": 1}})["ok"]


def test_a_daily_task_brought_back_waits_for_its_hour(world):
    _run("task_create", at="08:00", **WEATHER)
    tid = _row()["id"]
    with active_user_profile_context(A):
        tasks.pause(tid)
        _base.coll(_base.SCHEDULES).update_one({"_id": tid}, {"$set": {
            "fire_at": as_utc(_row()["fire_at"]) - timedelta(days=5)}})
        tasks.resume(tid)
    assert as_utc(_row()["fire_at"]) > datetime.now(timezone.utc) and _clock(_row()) == "08:00"


def test_a_task_says_when_it_ran_without_its_skill(world, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"tasks": ["userA"], "skills": ["userA"]}')
    from app.features import skill_store as S
    fields = {"name": "فطور", "description": "وصف", "when_to_use": "الصبح", "steps": [{"text": "احكي صباح الخير"}],
              "check": "تمام"}
    assert not _run("task_create", skill="مش موجودة", **WEATHER)["ok"]
    with active_user_profile_context(A):
        sid = S.add(fields, activate=True, lang="ar")
    assert _run("task_create", skill="فطور", **WEATHER)["ok"]
    with active_user_profile_context(A):
        S.edit(sid, {"name": "ترويقة"})
        task_runner.run(_row(), "userA")
        assert "احكي صباح الخير" in world.asked[-1][0]["content"]
        assert lang.PHRASES["task_skill_gone"]["ar"] not in notify.of_task(_row()["id"])[0]["body"]
        S.set_status(sid, S.PAUSED)
        task_runner.run(_row(), "userA")
        assert lang.PHRASES["task_skill_gone"]["ar"] in notify.of_task(_row()["id"])[0]["body"]


# 27 Dec: «كل يوم الساعة 9 الصبح و 5 العصر … ولا تعيدي خبر» became two tasks, each with its own
# memory of what it told, and two pages of one request became two tasks and two messages.
NEWS = {"title": "أخبار", "instructions": "كل يوم الساعة 9 الصبح و 5 العصر احكيلي أهم الأخبار، ولا تعيدي خبر",
        "every_minutes": 1440, "check_tool": "page_read", "check_args": {"url": "https://news.test/a"}}


@pytest.fixture
def pages(world, monkeypatch):
    from app.features import web_page
    world.pages = {"https://news.test/a": ["a1", "a2"], "https://other.test/b": ["b1"]}
    world.orders = set()

    def read(url, *, user_id):
        if url not in world.pages:
            raise web_page.PageError("missing", web_page.site_of(url))
        items = [{"title": f"خبر {n}", "url": f"{url}/{n}"} for n in world.pages[url]]
        return {"url": url, "title": "", "text": "", "links": items, "items": items, "offers": [],
                "warning": url in world.orders}
    monkeypatch.setattr(web_page, "read", read)
    monkeypatch.setattr(web_page, "LISTING_LINKS", 1)
    world.answer[0] = "نعم"
    return world


def _told(body):
    """What an email tells, before how things are now."""
    return body.split("📎")[0]


def _times(n):
    """The next ``n`` hours the one task runs at, as the runner moves it on."""
    out = []
    for _ in range(n):
        out.append(_clock(_row()))
        _fire(as_utc(_row()["fire_at"]))
    return out


@pytest.mark.parametrize("at", ["09:00,17:00", "17:00، 9:00", "09:00", None])
def test_several_hours_of_a_day_are_one_task_whatever_the_call_said(pages, at):
    made = _run("task_create", **NEWS, **({"at": at} if at else {}))
    assert made["ok"] and "الساعة ٩ الصبح و٥ المسا" in made["reply"], made
    assert tasks.hour_of(_row()) == "09:00,17:00" and tasks.every_minutes(_row()) == 1440
    # The other half of the same words, sent as a second task, is the one he has.
    assert not _run("task_create", **{**NEWS, "at": "17:00"})["ok"]
    seen = _times(4)
    assert sorted(seen) == ["09:00", "09:00", "17:00", "17:00"] and seen[0] != seen[1]


def test_what_one_hour_told_the_other_does_not_tell_again(pages):
    _run("task_create", **NEWS, notify_how="instant")
    pages.pages["https://news.test/a"] = ["a3", "a1", "a2"]
    _fire(as_utc(_row()["fire_at"]))
    assert len(pages.sent) == 1 and "خبر a3" in pages.sent[0]
    # It dropped off the page and came back by the other hour, with one that is new.
    pages.pages["https://news.test/a"] = ["a1"]
    _fire(as_utc(_row()["fire_at"]))
    pages.pages["https://news.test/a"] = ["a4", "a3", "a1"]
    _fire(as_utc(_row()["fire_at"]))
    assert len(pages.sent) == 2 and "خبر a4" in pages.sent[1] and "خبر a3" not in _told(pages.sent[1])


def test_several_pages_are_one_task_and_one_message(pages):
    urls = ["https://news.test/a", "https://other.test/b"]
    made = _run("task_create", **{**NEWS, "check_args": {"urls": urls}})
    assert made["ok"] and _row()["payload"]["probe"]["args"] == {"urls": urls}
    pages.pages = {"https://news.test/a": ["a1", "a2", "a3"], "https://other.test/b": ["b1", "b2"]}
    pages.orders = {"https://other.test/b"}
    _fire(as_utc(_row()["fire_at"]))
    (body,) = pages.sent
    assert "خبر a3" in body and "خبر b2" in body and "خبر a1" not in _told(body)
    assert body.count(lang.say("page_warning", site="other.test")) == 1
    assert lang.say("page_warning", site="news.test") not in body


def test_a_page_that_is_not_there_is_said_and_more_than_five_are_not_taken(pages):
    gone = _run("task_create", **{**NEWS, "check_args": {"urls": ["https://news.test/a", "https://gone.test/"]}})
    assert not gone["ok"] and "gone.test" in gone["reply"]
    many = _run("task_create", **{**NEWS, "check_args": {"urls": [f"https://x{n}.test" for n in range(6)]}})
    assert not many["ok"] and "٥" in many["reply"]


def test_its_hours_change_pause_and_come_back(pages):
    tid = _run("task_create", **NEWS)["id"]
    said = _run("task_update", id=tid, at="08:30,13:00,20:15")
    assert "الساعة ٨ ونص الصبح" in said["reply"] or "٨:٣٠" in said["reply"], said
    assert tasks.hour_of(_row()) == "08:30,13:00,20:15"
    assert sorted(set(_times(6))) == ["08:30", "13:00", "20:15"]
    with active_user_profile_context(A):
        tasks.pause(tid)
        _base.coll(_base.SCHEDULES).update_one({"_id": tid}, {"$set": {
            "fire_at": datetime.now(timezone.utc) - timedelta(days=3)}})
        tasks.resume(tid)
    assert as_utc(_row()["fire_at"]) > datetime.now(timezone.utc) and _clock(_row()) in ("08:30", "13:00", "20:15")
    _run("task_update", id=tid, at="07:00")
    assert tasks.hour_of(_row()) == "07:00" and "BYHOUR" not in _row()["recurrence"]


def test_a_daily_summary_of_several_hours_is_told_at_each(pages):
    _run("task_create", **NEWS, notify_how="daily", notify_at="09:00")
    assert tasks.how(_row())["mode"] == tasks.INSTANT and tasks.hour_of(_row()) == "09:00,17:00"


@pytest.mark.parametrize("words, hours", [
    ("كل يوم الساعة 9 الصبح و 5 العصر احكيلي", "09:00,17:00"),
    ("كل يوم الساعة ٨ والساعة ١٠ المسا", "08:00,22:00"),
    ("كل يوم الساعة ٩ ونص الصبح، و٢ الضهر، و٨ المسا", "09:30,14:00,20:00"),
    ("every day at 9am and 5pm tell me", "09:00,17:00"),
    ("كل يوم الساعة ٩ و١٠ دقايق", "09:00"),
    ("كل يوم الساعة ٩ الصبح و٥ أخبار", "09:00"),
    ("كل يوم الصبح", "08:00"), ("كل ساعة", "")])
def test_the_hours_read_from_his_words(words, hours):
    assert tools_tasks.said_hour(words) == hours

