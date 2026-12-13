"""The chat's live lines (phase nine, `brain/step_lines`): what she does now from the tool and its
allowed words only, cut to forty characters, never a form's values; side-by-side tools in one
line; a «think» line after the tools; nothing new without the `live_status` switch. Both languages."""
from __future__ import annotations

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.brain import lang, loop, model, step_lines, tools
from app.utils.user_profiles import active_user_profile_context

CASES = [
    ("web_search", {"query": "أسعار الذهب اليوم"}, "step_web_search", {"query": "أسعار الذهب اليوم"}),
    ("page_read", {"url": "https://www.mostaql.com/projects"}, "step_page_read", {"site": "mostaql.com"}),
    ("weather", {"city": "رام الله"}, "step_weather", {"city": "رام الله"}),
    ("weather", {}, "step_weather_home", {}),
    ("recall", {"query": "الفاتورة"}, "step_recall", {"q": "الفاتورة"}),
    ("recall", {"period": "month"}, "step_recall_period", {}),
    ("table_query", {"table": "المخزون"}, "step_table_query", {"table": "المخزون"}),
    ("list_add", {"text": "حليب"}, "step_list_add", {"text": "حليب"}),
    ("summarize", {}, "step_summarize", {}),
    ("made_up_tool", {"secret": "x"}, "step_other", {}),
    # A task asked for says it is a task, not «working on it» (10 Dec 2026).
    ("task_create", {"title": "سعر الذهب", "check_tool": "web_search"}, "step_task_create",
     {"title": "سعر الذهب"}),
    ("task_create", {}, "step_task_any", {}),
    ("task_list", {}, "step_task_list", {}),
    ("task_update", {"pause": True}, "step_task_update", {}),
    ("task_cancel", {"id": "x"}, "step_task_cancel", {}),
]


@pytest.mark.parametrize("language", ["ar", "en"])
@pytest.mark.parametrize("name,args,key,slots", CASES)
def test_each_tools_line(language, name, args, key, slots):
    if language == "en" and key in _OTHER_SCRIPT:
        key, slots = _OTHER_SCRIPT[key], {}
    with lang.using(language):
        assert step_lines.line(name, args) == lang.say(key, **slots)


# The model's Arabic words in an English turn: the line without them, all of it in English.
_OTHER_SCRIPT = {"step_web_search": "step_web_search_any", "step_recall": "step_recall_period"}


@pytest.mark.parametrize("language, query, line", [
    ("en", "أسعار الذهب", "Searching the web"), ("en", "gold prices", "Looking up «gold prices»"),
    ("ar", "gold prices", "بدوّر عالإنترنت"), ("ar", "أسعار الذهب", "بدوّر على «أسعار الذهب»"),
    ("en", "2026", "Looking up «2026»")])
def test_a_line_is_wholly_in_the_turns_language(language, query, line):
    """A status line came in Arabic for an English message: the search was in Arabic."""
    with lang.using(language):
        assert step_lines.line("web_search", {"query": query}) == line
        assert lang.of(step_lines.line("recall", {"query": query}), fallback=language) == language


def test_a_list_add_names_its_list_in_the_turns_language():
    with lang.using("en"):
        assert step_lines.line("list_add", {"text": "milk", "list": "shopping"}) == "Adding «milk» to Shopping"


def test_a_prefix_meets_a_word_with_al_as_arabic_writes_it():
    """«بضيف «حليب» لـالتسوق» showed the prefix glued to «ال»: it is «للتسوق», «بالرياض»."""
    with lang.using("ar"):
        assert step_lines.line("list_add", {"text": "حليب", "list": "shopping"}) == "بضيف «حليب» للتسوق"
        assert lang.say("step_weather", city="الرياض") == "بشوف الطقس بالرياض"
        assert lang.say("step_weather", city="عمّان") == "بشوف الطقس بـعمّان"
        assert lang.say("edited_to", names="«x»", time="الخميس") == "عدّلت «x» للخميس ✅"
    with lang.using("en"):
        assert lang.say("step_weather", city="الرياض") == "Checking the weather in الرياض"


@pytest.mark.parametrize("language", ["ar", "en"])
def test_tables_tasks_and_pages_each_have_their_own_line(language):
    """«عم اشتغل…» for every table, task and page tool: each has its own short line."""
    from app.brain import tools_boards, tools_tables, tools_tasks
    names = [*tools_tables.HANDLERS, *(s["name"] for s in tools_tasks.TASK_SCHEMAS), *tools_boards.HANDLERS]
    with lang.using(language):
        said = {n: step_lines.line(n, {}) for n in names}
        assert all(v != lang.say("step_other") and lang.of(v) == language for v in said.values()), said
        assert all(len(v) <= 30 for v in said.values()), said


def test_values_are_cut_to_forty():
    with lang.using("en"):
        out = step_lines.line("web_search", {"query": "x" * 100})
    assert "x" * 39 + "…" in out and "x" * 41 not in out


def test_a_forms_values_never_show():
    with lang.using("ar"):
        out = step_lines.line("page_fill", {"url": "https://forms.example.com/a",
                                            "details": "my password is hunter2", "goal": "secret"})
    assert "hunter2" not in out and "secret" not in out and "forms.example.com" in out


def test_side_by_side_in_one_line():
    with lang.using("ar"):
        out = step_lines.joined([("web_search", {"query": "الذهب"}), ("weather", {})])
        assert out == lang.say("step_and", a=lang.say("step_web_search", query="الذهب"),
                               b=lang.say("step_weather_home"))


def _stream(monkeypatch, flags):
    monkeypatch.setenv("SANDY_FLAGS", flags)
    events = []
    model.set_stream_hooks(lambda: None, lambda t: None,
                           on_step=lambda name, line=None: events.append((name, line)))
    try:
        with active_user_profile_context(A):
            loop.run_turn("دوري على الذهب", user_id="userA", chat_id="userA", source="web",
                          complete=ScriptedModel(tools_reply(call("web_search", query="الذهب")),
                                                 text_reply("لقيت")))
    finally:
        model.clear_stream_hooks()
    return events


def test_the_stream_carries_lines_with_the_switch(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setitem(tools.HANDLERS, "web_search", lambda a, c: {"ok": True})
    events = _stream(monkeypatch, '{"live_status": ["userA"]}')
    with lang.using("ar"):
        assert events == [("web_search", lang.say("step_web_search", query="الذهب")),
                          ("think", lang.say("step_think"))]


def test_an_english_message_gets_english_lines_whatever_the_model_searched(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setitem(tools.HANDLERS, "web_search", lambda a, c: {"ok": True})
    monkeypatch.setenv("SANDY_FLAGS", '{"live_status": ["userA"]}')
    events = []
    model.set_stream_hooks(lambda: None, lambda t: None,
                           on_step=lambda name, line=None: events.append((name, line)))
    try:
        with active_user_profile_context(A):
            loop.run_turn("look up gold prices in Amman", user_id="userA", chat_id="userA", source="web",
                          complete=ScriptedModel(tools_reply(call("web_search", query="أسعار الذهب عمان")),
                                                 text_reply("Found them")))
    finally:
        model.clear_stream_hooks()
    assert events == [("web_search", "Searching the web"), ("think", "Putting together what I found")]


def test_without_the_switch_the_stream_is_as_it_was(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setitem(tools.HANDLERS, "web_search", lambda a, c: {"ok": True})
    assert _stream(monkeypatch, "{}") == [("web_search", None)]


def test_the_calls_working_frame_carries_the_line_with_the_switch(monkeypatch):
    from types import SimpleNamespace

    from app.api.voice_ws import session
    calls = [SimpleNamespace(name="weather", args={"city": "Paris"})]
    monkeypatch.setenv("SANDY_FLAGS", '{"live_status": ["userA"]}')
    assert session.working_frame("userA", calls, "en") == {"type": "working",
                                                           "line": "Checking the weather in Paris"}
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    assert session.working_frame("userA", calls, "en") == {"type": "working"}
