"""Each brain tool against the blocks (no model involved)."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from brain_fakes import A, brain_db, on_node  # noqa: F401 — fixture

from app.blocks import entries, items, schedules
from app.blocks.kinds import LIST, LOG, SCHEDULE, names
from app.brain import tools
from app.brain.ctx import TurnCtx
from app.utils.time import USER_TZ
from app.utils.user_profiles import active_user_profile_context
from app.integrations.robot_link import Sent


def _run(name, **args):
    return tools.execute(name, args, TurnCtx(user_id="userA", message="x"))


def _future(days=1, hour=17):
    return (datetime.now(USER_TZ) + timedelta(days=days)).replace(
        hour=hour, minute=0, second=0, microsecond=0).isoformat()


@pytest.fixture
def tenant_a(brain_db, monkeypatch):  # noqa: F811
    # An expense saved with no category is filled in the background (`categorize`, tested in
    # test_blocks_api); here it is only recorded, so no thread rewrites the row under a test's read.
    from app.brain import tools_blocks
    brain_db.categorized = []
    monkeypatch.setattr(tools_blocks, "categorize_later",
                        lambda *a: brain_db.categorized.append(a))
    with active_user_profile_context(A):
        yield brain_db


def test_seventeen_tools_and_every_one_has_a_handler(monkeypatch):
    specs = tools.openai_tools()
    # Twenty with the two scene tools, behind the `scenes` switch since 14 Dec 2026; his focus
    # session's and his notification settings' since 16 Dec 2026, and what happened on his robot;
    # his remotes' buttons and his devices' names, rooms and deletes, her dialect and his budget,
    # and how his screens are arranged, since 20 Dec 2026; her own state and a receipt from its
    # photo since 25 Dec 2026; a PDF she makes since 27 Dec 2026.
    assert len(specs) == 27
    # His album's tools for every account, while the album store is up (`tools_photos`).
    from app.brain import tools_photos
    monkeypatch.setattr(tools_photos, "offered", lambda user_id: bool(user_id))
    assert {"photos_find", "photo_look"} <= {s["function"]["name"] for s in tools.openai_tools("u1")}
    # The task tools, the skills notebook's and the browser's are offered only behind their switches, and handled
    # like the rest.
    monkeypatch.setenv("SANDY_FLAGS", '{"tasks": ["u1"]}')
    skills = {"skill_list", "skill_open", "skill_write", "skill_update", "skill_rollback", "skill_delete"}
    rules = {"rule_save", "rule_list", "rule_update", "rule_delete"}
    browser = {"page_read", "page_fill", "page_browse", "fill_change", "fill_status", "stop_everything", "resume_everything",
               "browser_logins"}
    tables_tools = {n for n in tools.HANDLERS if n.startswith("table_")}
    # A suggestion's yes is never the model's to call: only an offer's question or the app's button.
    never = tools.NEVER_OFFERED
    weekly = {"weekly_summary_set"}
    listening = {"listen_save", "listen_discard", "listen_tasks_add", "listen_sessions"}
    pages = {n for n in tools.HANDLERS if n.startswith("board_")}
    # Phase nine's, each behind its own switch; `face_show` only ever on the robot's call.
    nine = {"day_brief", "work_later", "job_stop", "person_note", "person_recall", "person_forget"}
    # Phase six's radio, behind its own switch.
    six = {"radio_play", "radio_control"}
    nine |= six
    # Her face between tasks (`idle_life`): its switch is on by default since 20 Dec 2026, so its
    # tools are offered with no SANDY_FLAGS at all.
    robot = {"face_show"}
    never |= robot
    nine |= {"scene_apply", "room_restore", "scene_save", "scene_delete"}
    # His robot's update from talk, behind the same switch as the app's update buttons.
    nine |= {"robot_update"}
    # The outside services he connects, behind their own switch.
    nine |= {"services", "service_read", "service_act"}
    assert {s["function"]["name"] for s in tools.openai_tools("u1")} == set(tools.HANDLERS) - browser - skills - rules - tables_tools - weekly - listening - pages - never - nine
    monkeypatch.setenv("SANDY_FLAGS", '{"tasks": ["u1"], "browser": ["u1"]}')
    assert {s["function"]["name"] for s in tools.openai_tools("u1")} == set(tools.HANDLERS) - skills - rules - tables_tools - weekly - listening - pages - never - nine
    monkeypatch.setenv("SANDY_FLAGS", '{"tasks": ["u1"], "browser": ["u1"], "skills": ["u1"], "rules": ["u1"], "routines": ["u1"], "tables": ["u1"], "listen": ["u1"]}')
    assert {s["function"]["name"] for s in tools.openai_tools("u1")} == set(tools.HANDLERS) - pages - never - nine
    # His pages need their own switch and the tables' too.
    monkeypatch.setenv("SANDY_FLAGS", '{"tasks": ["u1"], "browser": ["u1"], "skills": ["u1"], "rules": ["u1"], "routines": ["u1"], "tables": ["u1"], "listen": ["u1"], "boards": ["u1"], "brief": ["u1"], "jobs": ["u1"], "people": ["u1"], "face_show": ["u1"], "radio": ["u1"], "scenes": ["u1"], "ota_button": ["u1"], "idle_life": ["u1"], "connections": ["u1"]}')
    assert {s["function"]["name"] for s in tools.openai_tools("u1")} == set(tools.HANDLERS) - never
    assert not never & {d["name"] for d in tools.declarations("u1")}


def test_enums_come_from_the_kinds_table():
    by_name = {d["name"]: d for d in tools.declarations()}
    assert by_name["remember"]["parameters"]["properties"]["kind"]["enum"] == list(names(LOG))
    # Left out: a task has its own tool and waits for a yes, the weekly summary its own setting.
    assert by_name["schedule"]["parameters"]["properties"]["kind"]["enum"] == [
        n for n in names(SCHEDULE) if n not in ("task", "weekly_summary")]
    list_enum = by_name["list_add"]["parameters"]["properties"]["list"]["enum"]
    assert set(list_enum) == {n for n in names(LIST) if not n.endswith(":")} | {"project"}


def test_voice_declarations_carry_no_empty_objects():
    for d in tools.declarations():
        for spec in d["parameters"]["properties"].values():
            assert not (spec.get("type") == "object" and not spec.get("properties"))


def test_remember_writes_an_entry(tenant_a):
    out = _run("remember", kind="expense", text="قهوة", data={"amount": 3.5})
    assert out["ok"]
    row = entries.get(out["id"])
    assert row["kind"] == "expense" and row["data"] == {"amount": 3.5, "currency": "ILS"}
    assert row["source"] == "chat"
    assert tenant_a.categorized == [(out["id"], "expense", "قهوة", {"amount": 3.5})]


def test_remember_refuses_a_kind_the_table_does_not_have(tenant_a):
    assert _run("remember", kind="gift", text="x")["ok"] is False
    assert entries.list_entries() == []


def test_remember_sets_aside_a_field_the_kind_does_not_have(tenant_a):
    # A detail the kind cannot hold never costs the row (traces of 29 Oct 2026).
    assert _run("remember", kind="expense", text="x", data={"mood": "sad"})["ok"] is True
    assert [e.get("data") or {} for e in entries.list_entries("expense")] == [{}]


def test_recall_searches_entries_items_and_schedules(tenant_a):
    entries.add("journal", "رحت عالجيم الصبح")
    items.add("tasks", "اشتري حذاء جيم")
    items.add("shopping", "حليب")
    _run("schedule", kind="reminder", text="جيم المسا", when=_future())
    out = _run("recall", query="جيم")
    texts = {r["text"] for r in out["rows"]}
    assert texts == {"رحت عالجيم الصبح", "اشتري حذاء جيم", "جيم المسا"}
    assert all("embedding" not in r and "user_id" not in r for r in out["rows"])


def test_recall_filters_by_kind_list_and_dates(tenant_a):
    old = datetime.now(USER_TZ) - timedelta(days=10)
    entries.add("expense", "قديم", at=old)
    entries.add("expense", "جديد")
    items.add("shopping", "خبز")
    assert [r["text"] for r in _run("recall", kind="expense")["rows"]] == ["جديد", "قديم"]
    since = (datetime.now(USER_TZ) - timedelta(days=2)).date().isoformat()
    assert [r["text"] for r in _run("recall", kind="expense", since=since)["rows"]] == ["جديد"]
    assert [r["text"] for r in _run("recall", list="shopping")["rows"]] == ["خبز"]


def test_list_add_and_project_lists(tenant_a):
    out = _run("list_add", list="tasks", text="ادرس", due=_future(), priority="high")
    item = items.get(out["id"])
    assert item["list"] == "tasks" and item["priority"] == "high" and item["due"]
    out = _run("list_add", list="project", project="بيت", text="دهان")
    assert items.get(out["id"])["list"] == "project:بيت"
    assert _run("list_add", list="gifts", text="x")["ok"] is False


def test_list_update_by_match_text(tenant_a):
    iid = items.add("tasks", "روح عالجيم")
    items.add("tasks", "اقرا كتاب")
    out = _run("list_update", match_text="الجيم", done=True)
    assert out["ok"] and items.get(iid)["done"] is True
    assert _run("list_update", match_text="سباحة", done=True)["error"] == "not found"


def test_list_update_ambiguous_names_the_candidates(tenant_a):
    items.add("tasks", "جيم الصبح")
    items.add("tasks", "جيم المسا")
    out = _run("list_update", match_text="جيم", done=True)
    assert out["ok"] is False and out["error"] == "ambiguous"
    assert len(out["candidates"]) == 2


def test_a_bulk_change_is_done_at_once_and_a_bulk_delete_waits(tenant_a):
    ids = [items.add("tasks", f"جيم {n}") for n in range(6)]
    out = _run("list_delete", match_text="جيم", all_matching=True)
    assert out["needs_confirmation"] and all(items.get(i) for i in ids)
    out = _run("list_update", match_text="جيم", all_matching=True, done=True)
    assert out["ok"] and all(items.get(i)["done"] for i in ids)


def test_confirmed_delete_runs(tenant_a):
    iid = items.add("tasks", "جيم")
    ctx = TurnCtx(user_id="userA", confirmed=True)
    assert tools.execute("list_delete", {"id": iid}, ctx)["ok"]
    assert items.get(iid) is None


def test_schedule_parses_iso_and_words(tenant_a):
    out = _run("schedule", kind="reminder", text="دوا", when=_future(), recurrence="daily")
    row = schedules.get(out["id"])
    assert row["kind"] == "reminder" and row["recurrence"] == "FREQ=DAILY"
    assert row["status"] == "pending"
    out = _run("schedule", kind="reminder", text="اتصل بأمي", when="بكرا")
    tomorrow = (datetime.now(USER_TZ) + timedelta(days=1)).date()
    assert out["when"].startswith(tomorrow.isoformat())


def test_schedule_refuses_an_unreadable_time(tenant_a):
    out = _run("schedule", kind="reminder", text="x", when="لما يصير الجو حلو")
    assert out["ok"] is False
    assert schedules.list_schedules() == []


def test_schedule_update_moves_and_cancels(tenant_a):
    sid = _run("schedule", kind="reminder", text="دكتور", when=_future())["id"]
    later = _future(days=3, hour=10)
    assert _run("schedule_update", match_text="دكتور", when=later)["ok"]
    assert _run("schedule_cancel", match_text="دكتور")["ok"]
    assert schedules.get(sid)["status"] == "cancelled"


def test_summarize_reads_only_the_period(tenant_a):
    entries.add("expense", "اليوم")
    entries.add("expense", "زمان", at=datetime.now(USER_TZ) - timedelta(days=40))
    items.add("tasks", "مهمة اليوم")
    out = _run("summarize", period="week")
    texts = {r["text"] for r in out["rows"]}
    assert "اليوم" in texts and "مهمة اليوم" in texts and "زمان" not in texts
    assert _run("summarize", period="week", focus="tasks")["count"] == 1
    assert _run("summarize", period="decade")["ok"] is False


def test_device_control_calls_the_same_handler_and_gate(tenant_a, monkeypatch):
    from app.features import device_store
    sent = {}

    class _Client:
        def send_to_device(self, address, payload):
            sent["address"], sent["payload"] = address, payload
            return Sent(True)

    monkeypatch.setattr("app.integrations.robot_link.get_robot_link", lambda: _Client())
    device_store.add_device("living_light", "ضوء الصالة", "switch", on_node("light"))
    out = _run("device_control", device="living_light", action="on")
    assert out["ok"] and sent == {"address": "n1/light", "payload": "on"}
    out = _run("device_control", device="غسالة", action="on")
    assert out["ok"] is False and "ضوء الصالة" in out["reply"]


def test_world_tools_reach_their_providers(tenant_a, monkeypatch):
    seen = []
    monkeypatch.setattr("app.features.research.web_answer",
                        lambda q, msg: seen.append(("web", q)) or (True, "📌 الملخص:\nخبر"))
    monkeypatch.setattr("app.features.weather.get_weather",
                        lambda city: seen.append(("weather", city)) or dict(
                            city=city, description="مشمس", temp_c=20, feels_like_c=19,
                            max_temp_c=24, min_temp_c=12, humidity=40, sunset="18:10"))
    monkeypatch.setattr("app.features.vision.generate_image_with_azure",
                        lambda prompt: seen.append(("image", prompt)) or b"png")
    ctx = TurnCtx(user_id="userA", message="x")
    assert tools.execute("web_search", {"query": "أخبار"}, ctx)["reply"].startswith("📌")
    assert tools.execute("weather", {"city": "عمّان"}, ctx)["ok"]
    assert tools.execute("image", {"prompt": "قطة"}, ctx)["ok"]
    assert ctx.artifacts["image_bytes"] == b"png" and ctx.artifacts["caption"] == "قطة"
    assert seen == [("web", "أخبار"), ("weather", "عمّان"), ("image", "قطة")]


def test_a_failed_image_or_weather_is_a_refusal_not_a_success(tenant_a, monkeypatch):
    monkeypatch.setattr("app.features.weather.get_weather", lambda city: None)
    monkeypatch.setattr("app.features.vision.generate_image_with_azure", lambda prompt: None)
    ctx = TurnCtx(user_id="userA", message="x")
    assert tools.execute("weather", {"city": "عمّان"}, ctx)["ok"] is False
    assert tools.execute("image", {"prompt": "قطة"}, ctx)["ok"] is False
    assert "image_bytes" not in ctx.artifacts


def test_an_image_still_drawing_at_flux_is_a_plain_refusal(tenant_a, monkeypatch):
    from app.integrations.azure_flux import FluxTimedOut

    def _late(prompt):
        raise FluxTimedOut("Generated")
    monkeypatch.setattr("app.features.vision.generate_image_with_azure", _late)
    out = tools.execute("image", {"prompt": "قطة"}, TurnCtx(user_id="userA", message="x"))
    assert out["ok"] is False and not out.get("broke")


def test_a_raising_tool_is_a_result_not_a_crash(tenant_a, monkeypatch):
    monkeypatch.setitem(tools.HANDLERS, "recall", lambda a, c: 1 / 0)
    out = _run("recall", query="x")
    assert out["ok"] is False and out["broke"] is True
    assert _run("nope")["ok"] is False


def test_a_device_command_logs_what_it_asked_and_how_it_ended(monkeypatch, caplog):
    # «لفّي راسك لـ ٩٠» ran eight times and the neck moved once; the log said only arg names.
    import logging
    monkeypatch.setitem(tools.HANDLERS, "device_control",
                        lambda args, ctx: {"ok": False, "error": "out_of_range"})
    caplog.set_level(logging.INFO, logger=tools.logger.name)
    _run("device_control", action="set", device="sandy_neck", value=200)
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "device=sandy_neck" in text and "value=200" in text
    assert "ok=False" in text and "out_of_range" in text
