"""What a task tells is the difference the code computed, never the model's reading of two
snapshots (owner, 30 Oct 2026): he added «رمان» and the email said «انضاف ليمون», he added
«بطيخ» and it said «برتقال صار تم». His shopping list was longer than the thirty rows the
check read, so the new item was cut off and the window moved; the model was handed the two
windows and named what entered it. Now the check reads the whole list, the code computes
what changed (rows by their id, search results by title and link, text by paragraph,
numbers before and after), a simple list is told by a template with no model, the model
only explains a computed change, and a message naming anything outside it is not sent."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app import notify
from app.blocks import items, schedules, tasks
from app.brain import background, task_diff, task_runner
from app.utils.user_profiles import active_user_profile_context

FRUIT = ["تفاح", "موز", "ليمون", "برتقال", "عنب", "خوخ", "مشمش", "كرز", "تين", "جوافة",
         "مانجا", "كيوي", "أناناس", "فراولة", "توت", "دراق", "إجاص", "بلح", "جزر", "خيار",
         "بندورة", "بصل", "توم", "فلفل", "كوسا", "باذنجان", "بطاطا", "خس", "بقدونس", "نعنع",
         "ملفوف", "زهرة"]


@pytest.fixture
def world(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"tasks": ["userA"]}')
    sent, asked = [], []
    monkeypatch.setattr(notify, "CHANNELS", [lambda r: sent.append((r["task_id"], r["body"]))])

    def call(what, messages, **kw):        # a model that would name anything it was shown
        asked.append((what, messages))
        return NS(choices=[NS(message=NS(content="انضاف ليمون", tool_calls=None))])
    monkeypatch.setattr(background, "call", call)
    with active_user_profile_context(A):
        for n, fruit in enumerate(FRUIT):
            iid = items.add("shopping", fruit)
            if n % 3 == 0:
                items.update(iid, done=True)
    return NS(sent=sent, asked=asked)


def _task(title):
    spec = {"instructions": "تابعي قائمة التسوق وقلّيلي شو انضاف", "notify_when": "شي جديد",
            "probe": {"tool": "recall", "args": {"list": "shopping"}}, "tools": ["recall"],
            "lang": "ar", "urgent": True}
    with active_user_profile_context(A):
        tid = tasks.add(title, spec, every_minutes=1,
                        first_at=datetime.now(timezone.utc) + timedelta(minutes=1))
        return schedules.get(tid)


def _run(doc):
    with active_user_profile_context(A):
        return task_runner.run(doc, "userA")


def test_what_happened_on_his_list_is_what_is_told_by_both_tasks(world):
    first, second = _task("التسوق"), _task("القائمة")
    _run(first), _run(second)                       # where each starts
    with active_user_profile_context(A):
        items.add("shopping", "رمان")
    _run(first), _run(second)
    with active_user_profile_context(A):
        bid = items.add("shopping", "بطيخ")
    _run(first), _run(second)
    bodies = [b for _, b in world.sent]
    assert bodies == ["انضاف «رمان» لـ«قائمة التسوق»"] * 2 + ["انضاف «بطيخ» لـ«قائمة التسوق»"] * 2
    assert not any("ليمون" in b or "برتقال" in b for b in bodies)
    assert world.asked == []                        # a simple list is told with no model
    with active_user_profile_context(A):
        items.update(bid, done=True)
    _run(first)
    assert world.sent[-1][1] == "«بطيخ» صار تم"


def test_nothing_changed_is_nothing_told(world):
    doc = _task("التسوق")
    for _ in range(5):
        _run(doc)
    assert world.sent == []


# ── the difference, the same for any source ──

def test_rows_are_compared_by_their_id():
    before = {"rows": [{"id": "1", "text": "تفاح", "done": False}, {"id": "2", "text": "موز", "done": False}]}
    now = {"rows": [{"id": "2", "text": "موز", "done": True}, {"id": "3", "text": "رمان", "done": False}]}
    d = task_diff.compute(before, now)
    assert [r["text"] for r in d["added"]] == ["رمان"]
    assert [r["text"] for r in d["removed"]] == ["تفاح"]
    assert [(c["after"]["text"], c["fields"]) for c in d["changed"]] == [("موز", ["done"])]


def test_search_results_are_compared_by_title_and_link():
    before = {"results": [{"title": "P1", "url": "u1", "text": "2 min ago"}]}
    now = {"results": [{"title": "P2", "url": "u2", "text": "new"}, {"title": "P1", "url": "u1", "text": "9 min ago"}]}
    d = task_diff.compute(before, now)
    assert [r["title"] for r in d["added"]] == ["P2"] and d["removed"] == [] and d["changed"] == []


def test_text_is_compared_by_paragraph():
    d = task_diff.compute("أول فقرة\n\nتاني فقرة", "أول فقرة\n\nفقرة جديدة")
    assert d["paragraphs_added"] == ["فقرة جديدة"] and d["paragraphs_removed"] == ["تاني فقرة"]


def test_numbers_are_compared_before_and_after():
    d = task_diff.compute({"spending": {"total": 120, "count": 4}, "to": "x"},
                          {"spending": {"total": 180, "count": 5}, "to": "y"})
    assert {(n["what"], n["before"], n["after"]) for n in d["numbers"]} == {
        ("spending.total", 120, 180), ("spending.count", 4, 5)}


def test_an_empty_difference_is_empty():
    assert task_diff.empty(task_diff.compute({"rows": [{"id": "1", "text": "a"}]},
                                             {"rows": [{"id": "1", "text": "a"}]}))


# ── the guard: a message naming what did not change is not sent ──

@pytest.mark.parametrize("message, ok", [
    ("انضاف «رمان» لقائمة التسوق", True),
    ("انضاف ليمون", False),
    ("برتقال صار تم", False),
    ("رمان new on the list", True),
])
def test_a_message_naming_what_did_not_change_is_not_sent(message, ok):
    before = {"rows": [{"id": "1", "text": "ليمون", "done": False}, {"id": "2", "text": "برتقال", "done": True}]}
    now = {"rows": [*before["rows"], {"id": "3", "text": "رمان", "done": False}]}
    d = task_diff.compute(before, now)
    assert task_diff.faithful(message, d, before, now) is ok


@pytest.mark.parametrize("language, said", [("ar", "انضاف «رمان» لـ«قائمة التسوق»"),
                                            ("en", "«رمان» was added to «Shopping list»")])
def test_a_simple_list_is_told_by_a_template_in_his_language(language, said):
    from app.brain import lang
    d = task_diff.compute({"rows": []}, {"rows": [{"id": "3", "list": "shopping", "text": "رمان", "done": False}]})
    with lang.using(language):
        assert task_diff.template(d) == said


# ── a task starts at once on his yes (owner, 30 Oct): one run keeps where it starts, no email,
# and her reply says it started and how things are now ──

@pytest.mark.parametrize("language, started", [("ar", "بلّشت أراقب"), ("en", "I've started watching")])
def test_a_task_starts_on_its_yes_with_the_state_now_and_no_email(world, language, started):
    from app.brain import lang, tools
    from app.brain.ctx import TurnCtx
    args = {"title": "التسوق", "instructions": "تابعي قائمة التسوق", "every_minutes": 60,
            "check_tool": "recall", "check_args": {"list": "shopping"}}
    with active_user_profile_context(A), lang.using(language):
        ctx = TurnCtx(user_id="userA")
        ctx.confirmed = True
        out = tools.execute("task_create", args, ctx)
        [row] = tasks.running()
        saw = tasks.state(row["id"])
    with lang.using(language):
        counts = lang.number(21), lang.number(11)
    assert out["ok"] and started in out["reply"] and all(n in out["reply"] for n in counts)
    assert "موز" in out["reply"] and "تفاح" not in out["reply"]            # the open ones named
    assert saw["last_seen"]["rows"] and saw["fingerprint"] and world.sent == [] and world.asked == []
    assert row["fire_at"].replace(tzinfo=timezone.utc) > datetime.now(timezone.utc) + timedelta(minutes=55)
    _run(row)                                       # nothing changed since: nothing told
    with active_user_profile_context(A):
        items.add("shopping", "رمان")
    _run(row)
    told = "انضاف «رمان» لـ«قائمة التسوق»" if language == "ar" else "«رمان» was added to «Shopping list»"
    assert [b for _, b in world.sent] == [told]


def test_a_check_that_cannot_read_on_its_yes_still_saves_and_says_so(world, monkeypatch):
    from app.brain import lang, tools
    from app.brain.ctx import TurnCtx
    monkeypatch.setattr("app.features.research.web_results", lambda q: (_ for _ in ()).throw(RuntimeError("down")))
    args = {"title": "Gold", "instructions": "check gold", "every_minutes": 60,
            "check_tool": "web_search", "check_args": {"query": "gold"}}
    with active_user_profile_context(A), lang.using("en"):
        ctx = TurnCtx(user_id="userA")
        ctx.confirmed = True
        out = tools.execute("task_create", args, ctx)
        assert out["ok"] and len(tasks.running()) == 1
    assert "couldn't read" in out["reply"] and world.sent == []


def test_the_state_names_things_in_guillemets_so_they_read_as_names():
    from app.brain import lang
    with lang.using("en"):
        said = task_diff.describe({"results": [{"title": "مشروع تصميم", "url": "u1"}]})
    assert "«مشروع تصميم»" in said


def test_pausing_by_talk_is_never_the_delete_tool():
    from app.brain import tools_tasks
    cancel = next(s for s in tools_tasks.TASK_SCHEMAS if s["name"] == "task_cancel")
    update = next(s for s in tools_tasks.TASK_SCHEMAS if s["name"] == "task_update")
    assert "وقّفيها" in update["description"] and "وقّفيها" in cancel["description"]
    assert "task_update" in cancel["description"]


# The list by the name he sees, in his language (owner, 30 Oct): never «shopping».
@pytest.mark.parametrize("language, raw, shown", [
    ("ar", "shopping", "قائمة التسوق"), ("en", "shopping", "Shopping list"),
    ("ar", "tasks", "قائمة المهام"), ("en", "tasks", "Tasks list"),
    ("ar", "project:Inventory", "Inventory"), ("en", "project:المخزون", "المخزون"),
    ("ar", "my own list", "my own list"),
])
def test_a_list_is_named_as_he_sees_it(language, raw, shown):
    from app.brain import lang
    with lang.using(language):
        assert task_diff.list_name(raw) == shown


# ── a task on his own data reads the log from where it stopped (owner, 30 Oct) ──

def test_a_list_task_reads_the_log_not_two_reads(world, monkeypatch):
    doc = _task("التسوق")
    _run(doc)                                      # where it starts: its pointer
    reads = []
    real = task_runner._probe
    monkeypatch.setattr(task_runner, "_probe", lambda spec, ctx: reads.append(1) or real(spec, ctx))
    with active_user_profile_context(A):
        iid = items.add("shopping", "رمان")
        items.update(iid, done=True)
        items.add("tasks", "مش من القائمة")         # another list: not this task's
    _run(doc)
    assert [b for _, b in world.sent] == ["انضاف «رمان» لـ«قائمة التسوق»\n«رمان» صار تم"]
    _run(doc)                                      # nothing since: nothing told
    assert len(world.sent) == 1
    with active_user_profile_context(A):
        from app.blocks import events
        assert tasks.state(doc["id"])["cursor"] == events.last_seq()


def test_a_task_that_read_snapshots_moves_to_the_log_quietly(world):
    doc = _task("التسوق")
    with active_user_profile_context(A):
        tasks.save_state(doc["id"], {"last_seen": {"rows": []}, "fingerprint": "old"})
    _run(doc)                                      # its first run on the log: a pointer, no flood
    assert world.sent == []
    with active_user_profile_context(A):
        items.add("shopping", "رمان")
    _run(doc)
    assert [b for _, b in world.sent] == ["انضاف «رمان» لـ«قائمة التسوق»"]


# ── once a day, a full read checks the log (owner, 30 Oct): a change with no event behind it
# is an error in the trace ──

def _traces(brain_db):  # noqa: F811
    from app.features import trace_store
    return list(brain_db[trace_store.COLLECTION].find({"error": {"$ne": None}}))


def test_a_change_the_log_missed_is_an_error_in_the_trace(world, brain_db, monkeypatch):  # noqa: F811
    clock = [datetime.now(timezone.utc)]
    monkeypatch.setattr(task_runner, "_now", lambda: clock[0])
    doc = _task("التسوق")
    _run(doc)
    with active_user_profile_context(A):
        iid = items.add("shopping", "رمان")                     # logged: no error
        brain_db["sandy_items"].insert_one({"_id": "sneaked", "user_id": "userA", "list": "shopping",
                                            "text": "تسلّل", "done": False, "created_at": clock[0]})
    _run(doc)
    assert _traces(brain_db) == []                            # not a day yet
    clock[0] += timedelta(days=1, minutes=1)
    _run(doc)
    [row] = _traces(brain_db)
    assert "sneaked" in row["error"] and iid not in row["error"] and row["task_id"] == doc["id"]
    clock[0] += timedelta(days=1, minutes=1)
    _run(doc)
    assert len(_traces(brain_db)) == 1                        # checked from then on, once


def test_a_day_with_every_change_logged_is_no_error(world, brain_db, monkeypatch):  # noqa: F811
    clock = [datetime.now(timezone.utc)]
    monkeypatch.setattr(task_runner, "_now", lambda: clock[0])
    doc = _task("التسوق")
    _run(doc)
    with active_user_profile_context(A):
        iid = items.add("shopping", "رمان")
        items.update(iid, done=True)
    clock[0] += timedelta(days=1, minutes=1)
    _run(doc)
    assert _traces(brain_db) == []


# How things are now, in his words: never a field's inner name, a device's inner name or a piece
# of a page.
@pytest.mark.parametrize("found, ar, en", [
    ({"ok": True, "count": 0, "rows": []}, "ما في إشي لسا", "nothing yet"),
    ({"op": "sum", "value": 16, "count": 3}, "١٦", "16"),
    ({"by": "النوع", "groups": [{"key": "رز", "value": 2, "count": 2}, {"key": None, "value": 1, "count": 1}]},
     "٢ عنصر: «رز: ٢»، «بلا اسم: ١»", "2 items: «رز: 2», «no name: 1»"),
    ({"devices": [{"device": "ضو الصالون", "name": "lamp", "state": "ON"}]},
     "١ عنصر: «ضو الصالون: شغّال»", "1 items: «ضو الصالون: on»"),
    ({"results": [{"title": "خبر", "url": "u", "text": "قطعة طويلة من الصفحة"}]}, "١ عنصر: «خبر»", "1 items: «خبر»"),
])
def test_how_things_are_now_is_in_his_words(found, ar, en):
    from app.brain import lang
    for language, said in (("ar", ar), ("en", en)):
        with lang.using(language):
            assert task_diff.describe(found) == said


def test_a_group_whose_number_moved_is_changed_not_gone_and_new():
    before = {"groups": [{"key": "رز", "value": 2, "count": 2}]}
    diff = task_diff.compute(before, {"groups": [{"key": "رز", "value": 3, "count": 3}]})
    assert diff["changed"] and not diff["added"] and not diff["removed"]
