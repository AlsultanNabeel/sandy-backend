"""The «compare» part (design review, 13 Dec 2026): «قارني» came back as numbered paragraphs, and
the hub cut it to its first line. A comparison she wrote as a Markdown table is shown as its own
card: read from her table, never made up, held to a strict shape, behind `chat_parts`, one per
reply. A background job's result carries it into the chat and the hub too. In both languages."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, chat_lines, call, text_reply, tools_reply  # noqa: F401

from app.brain import loop, parts, tools
from app.features import hub, jobs
from app.utils.user_profiles import active_user_profile_context

PROFILES = {"userA": A, "userB": B}

AR_REPLY = """Claude أقوى بالكتابة الطويلة، وChatGPT أوسع بالأدوات. هيك بتشوف الفرق:

| المعيار | ChatGPT | Claude |
|---|---|---|
| الكتابة | جيدة | **ممتازة** |
| الأدوات | **كتير** | أقل |
| السعر | 20$ | 20$ |

المصادر: [موقع OpenAI](https://openai.com/pricing) و https://www.anthropic.com/pricing
"""

EN_REPLY = """## Phones side by side

The Pixel wins on camera, the iPhone on updates.

| | iPhone 16 | Pixel 9 |
|:--|:--:|--:|
| Camera | good | **best** |
| Updates | **7 years** | 7 years |

Source: https://example.com/review
"""


def _turn(uid, reply, message, searched=False):
    steps = [tools_reply(call("web_search", query="x"))] if searched else []
    with active_user_profile_context(PROFILES[uid]):
        return loop.run_turn(message, user_id=uid, chat_id=uid,
                             complete=ScriptedModel(*steps, text_reply(reply)))


@pytest.fixture
def search(monkeypatch):
    """What her search gave: the pages she may name as sources."""
    monkeypatch.setitem(tools.HANDLERS, "web_search", lambda args, ctx: {"ok": True, "reply": (
        "https://openai.com/pricing https://www.anthropic.com/pricing https://example.com/review")})


def _compares(state):
    return [p for p in state["parts"] if p["type"] == "compare"]


def test_her_arabic_table_is_the_compare_card(brain_db, monkeypatch, search):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({parts.SWITCH: ["userA"]}))
    state = _turn("userA", AR_REPLY, "قارنيلي بين ChatGPT و Claude", searched=True)
    [card] = _compares(state)
    assert card == {
        "type": "compare", "title": "ChatGPT · Claude",
        "summary": "Claude أقوى بالكتابة الطويلة، وChatGPT أوسع بالأدوات.",
        "items": ["ChatGPT", "Claude"],
        "rows": [{"label": "الكتابة", "values": ["جيدة", "ممتازة"], "best": 1},
                 {"label": "الأدوات", "values": ["كتير", "أقل"], "best": 0},
                 {"label": "السعر", "values": ["20$", "20$"]}],
        "sources": [{"url": "https://openai.com/pricing", "site": "openai.com"},
                    {"url": "https://www.anthropic.com/pricing", "site": "anthropic.com"}]}
    # Its sources are not shown twice as links.
    assert [p for p in state["parts"] if p["type"] == "link"] == []


def test_an_english_table_its_heading_is_the_title(brain_db, monkeypatch, search):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({parts.SWITCH: ["userA"]}))
    [card] = _compares(_turn("userA", EN_REPLY, "iPhone 16 vs Pixel 9?", searched=True))
    assert card["title"] == "Phones side by side"
    assert card["items"] == ["iPhone 16", "Pixel 9"]
    assert card["summary"] == "The Pixel wins on camera, the iPhone on updates."
    assert card["rows"][0] == {"label": "Camera", "values": ["good", "best"], "best": 1}
    assert card["sources"] == [{"url": "https://example.com/review", "site": "example.com"}]


def test_a_table_he_did_not_ask_to_compare_is_no_card(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({parts.SWITCH: ["userA"]}))
    assert _compares(_turn("userA", AR_REPLY, "شو صرفت هالأسبوع؟")) == []


def test_a_broken_table_is_no_card_never_a_guess(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({parts.SWITCH: ["userA"]}))
    missing = "خلاصة.\n\n| | A | B |\n|---|---|---|\n| price | 1 |\n"
    five = "x.\n\n| | A | B | C | D | E |\n|---|---|---|---|---|---|\n| p | 1 | 2 | 3 | 4 | 5 |\n"
    assert _compares(_turn("userA", missing, "compare A and B")) == []
    assert _compares(_turn("userA", five, "compare them all")) == []


def test_off_or_for_another_account_no_card(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.delenv("SANDY_FLAGS", raising=False)
    assert _turn("userA", AR_REPLY, "قارنيلي")["parts"] == []
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({parts.SWITCH: ["userB"]}))
    assert _turn("userA", AR_REPLY, "قارنيلي")["parts"] == []


GOOD = {"type": "compare", "title": "A · B", "items": ["A", "B"],
        "rows": [{"label": "price", "values": ["1", "2"], "best": 0}]}


@pytest.mark.parametrize("bad", [
    {**GOOD, "items": ["A"]},
    {**GOOD, "items": ["A", "B", "C", "D", "E"]},
    {**GOOD, "rows": []},
    {**GOOD, "rows": [{"label": "p", "values": ["1"]}]},
    {**GOOD, "rows": [{"label": "p", "values": ["1", 2]}]},
    {**GOOD, "rows": [{"label": "", "values": ["1", "2"]}]},
    {**GOOD, "rows": [{"label": "p", "values": ["1", "2"]}] * 11},
    {**GOOD, "title": ""},
])
def test_the_shape_is_strict(bad):
    assert parts.clean([bad]) == []


def test_clean_keeps_only_its_keys_and_one_card():
    noisy = {**GOOD, "evil": 1, "summary": "s" * 400,
             "rows": [{"label": "p", "values": ["x" * 300, "2"], "best": 5, "more": 1}],
             "sources": [{"url": "http://plain.com"}, {"url": "https://ok.com/a", "site": "ok.com", "x": 1}]
             + [{"url": f"https://s{i}.com"} for i in range(8)]}
    [card] = parts.clean([noisy, GOOD])
    assert set(card) == {"type", "title", "items", "rows", "summary", "sources"}
    assert len(card["summary"]) == parts.SUMMARY_MAX
    assert card["rows"] == [{"label": "p", "values": ["x" * parts.CELL_MAX, "2"]}]
    assert card["sources"][0] == {"url": "https://ok.com/a", "site": "ok.com"}
    assert len(card["sources"]) == parts.MAX_SOURCES
    # It counts toward the eight.
    many = [GOOD] + [{"type": "link", "url": f"https://l{i}.com"} for i in range(3)] + \
        [{"type": "callout", "tone": "info", "text": "t"}] * 2 + \
        [{"type": "action", "do": "send", "label": "اه", "text": "اه"}] * 3
    assert len(parts.clean(many)) == parts.MAX_PARTS


def test_kept_with_the_message_in_his_conversation(brain_db):  # noqa: F811
    from app.api.conversations_api import say_in
    cid = uuid.uuid4().hex
    assert say_in(brain_db, "userA", cid, "خلصت", reply_parts=[GOOD, {"type": "action", "do": "undo",
                                                                      "label": "x", "turn": "t" * 10}])
    assert chat_lines(brain_db, cid)[-1]["parts"] == [GOOD]
    # A line with no parts keeps the old shape.
    assert say_in(brain_db, "userA", cid, "سطر")
    assert "parts" not in chat_lines(brain_db, cid)[-1]


@pytest.fixture
def job_on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({"jobs": ["userA", "userB"], "hub": ["userA", "userB"],
                                                  parts.SWITCH: ["userA"]}))
    jobs.init_jobs(brain_db)
    said = []
    monkeypatch.setattr("app.api.conversations_api.say_in",
                        lambda db, uid, cid, text, live=None, reply_parts=None:
                        said.append((uid, cid, reply_parts)) or True)
    monkeypatch.setattr(jobs, "push", lambda uid, body: True)
    monkeypatch.setattr("app.api.voice_ws.calls.live", lambda account: False)
    return said


def _job(profile, job_id, result, request="قارنيلي بين ChatGPT و Claude"):
    now = datetime.now(timezone.utc)
    with active_user_profile_context(profile):
        jobs._coll().insert_one({"_id": job_id, "title": "المقارنة", "status": jobs.DONE, "result": result,
                                 "request": request, "told_at": None, "source": "chat", "thread_id": "c1",
                                 "lang": "ar", "seen": False, "created_at": now, "ended_at": now})
        return jobs.get(job_id)


def test_a_jobs_comparison_reaches_the_chat_and_the_hub(job_on):
    row = _job(A, "j1", AR_REPLY)
    with active_user_profile_context(A):
        jobs.tell({**row, "user_id": "userA"})
        item = hub.read("userA")["results"][0]
    [(uid, cid, sent)] = job_on
    assert uid == "userA" and cid == "c1"
    assert sent[0]["type"] == "compare" and sent[0]["items"] == ["ChatGPT", "Claude"]
    assert item["parts"] == sent


def test_a_job_without_a_table_or_without_the_switch_keeps_the_old_shape(job_on):
    row = _job(A, "j2", "السعر 40 بموقع أ")
    other = _job(B, "j3", AR_REPLY)
    with active_user_profile_context(A):
        jobs.tell({**row, "user_id": "userA"})
        assert "parts" not in hub.read("userA")["results"][0]
    with active_user_profile_context(B):
        jobs.tell({**other, "user_id": "userB"})
        assert "parts" not in hub.read("userB")["results"][0]
    assert [p for _, _, p in job_on] == [[], []]


def test_the_job_is_asked_for_a_table_only_in_the_chat_with_the_switch(job_on, monkeypatch):
    from app.brain import background, job_runner
    systems = []

    def fake(what, messages, **kw):
        from types import SimpleNamespace
        systems.append(messages[0]["content"])
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=[]))],
                               usage=SimpleNamespace(total_tokens=1))
    monkeypatch.setattr(background, "call", fake)
    with active_user_profile_context(A):
        job_runner._answer("userA", "قارني", "found", tables=True)
        job_runner._answer("userA", "قارني", "found")
    assert "Markdown table" in systems[0] and "Markdown table" not in systems[1]


def test_the_chat_is_asked_for_a_table_with_the_switch_only(brain_db, monkeypatch):  # noqa: F811
    from app.brain import context, prompt_rules
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({parts.SWITCH: ["userA"]}))
    with active_user_profile_context(A):
        chat = "".join(context.build_system("userA", "قارنيلي"))
    with active_user_profile_context(B):
        other = "".join(context.build_system("userB", "compare"))
    assert prompt_rules.COMPARE_RULE.strip() in chat
    assert prompt_rules.COMPARE_RULE.strip() not in other
