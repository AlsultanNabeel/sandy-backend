"""«Sent ✅» is said only of a send the gate saw leave after his yes and the site answered well
(7 Nov: the agent stopped on empty actions and its own English sentence was told as «انبعت ✅»).
Any other end says plainly it was not sent and why, in his language, and what the model wrote to
itself never reaches him."""
from __future__ import annotations

import time

import pytest
from test_browser_fill import _fill, _job, _last_job, _level, world  # noqa: F401
from brain_fakes import brain_db, chat_lines  # noqa: F401

from app.brain import lang
from app.features import browser_agent, browser_ask, browser_job, browser_store, browser_view
from app.features import browser_told

MODEL = "The form could not be completed because the user did not provide all required information."
NOT_SENT = {"ar": "ما انبعت", "en": "wasn't sent"}


@pytest.mark.parametrize("language", ["ar", "en"])
def test_an_agent_that_stops_on_empty_actions_is_told_as_not_sent(world, monkeypatch, language):  # noqa: F811
    _level("submit")

    async def agent(row, gate, client, tab, user_id, asked):
        return {"status": browser_store.DONE, "result": MODEL}
    monkeypatch.setattr(browser_job, "AGENT", agent)
    out = _fill(language)
    assert out["ok"] is False and NOT_SENT[language] in out["reply"]
    assert "✅" not in out["reply"] and MODEL not in out["reply"]
    job = _job(_last_job())
    assert job["status"] == browser_store.FAILED and job["reason"] == "unfinished" and not job.get("result")


def _yes(language):
    _level("submit")
    asked = _fill(language)
    return _fill(language, confirmed_job=asked["ids"][0])


@pytest.mark.parametrize("language", ["ar", "en"])
def test_sent_is_said_of_a_send_the_site_answered_well(world, language):  # noqa: F811
    done = _yes(language)
    assert done["ok"] and "✅" in done["reply"]


@pytest.mark.parametrize("language, words", [("ar", "الموقع رفضه"), ("en", "the site refused it")])
def test_a_site_that_refuses_the_send_is_not_told_as_sent(world, language, words):  # noqa: F811
    world.answered = 500
    done = _yes(language)
    assert done["ok"] is False and words in done["reply"] and "✅" not in done["reply"]
    assert _job(_last_job())["status"] == browser_store.FAILED


@pytest.mark.parametrize("language, words", [("ar", "ما وصلني رد"), ("en", "no answer from the site")])
def test_a_send_with_no_answer_is_not_told_as_sent(world, language, words):  # noqa: F811
    world.answered = None
    done = _yes(language)
    assert done["ok"] is False and words in done["reply"] and "✅" not in done["reply"]


@pytest.mark.parametrize("language, words", [("ar", "ما بقدر أأكد"), ("en", "can't confirm")])
@pytest.mark.parametrize("answered, reads", [(None, "unsure"), (200, "sent"), (500, "refused")])
@pytest.mark.parametrize("breaks", ["html", "settle"])
def test_an_error_after_the_send_was_pressed_is_never_told_as_not_sent(world, monkeypatch, language, words,  # noqa: F811
                                                                       answered, reads, breaks):
    from app.integrations import browser_cdp

    async def down(*args, **kwargs):
        raise RuntimeError("connection closed")
    world.answered = answered
    _level("submit")
    asked = _fill(language)
    monkeypatch.setattr(browser_cdp, breaks, down)
    said = _fill(language, confirmed_job=asked["ids"][0])["reply"]
    assert NOT_SENT[language] not in said and "Try again" not in said and "جرّب" not in said
    assert (words in said) is (reads == "unsure") and ("✅" in said) is (reads == "sent")


def test_an_error_before_the_send_was_pressed_is_still_not_sent(world, monkeypatch):  # noqa: F811
    from app.integrations import browser_cdp
    _level("submit")
    asked = _fill("en")
    real = browser_cdp.within

    async def within(work, *args, **kwargs):
        out = await real(work, *args, **kwargs)
        if world.pressed:
            raise RuntimeError("connection closed")      # at the very first move of the mouse
        return out
    monkeypatch.setattr(browser_cdp, "within", within)
    assert NOT_SENT["en"] in _fill("en", confirmed_job=asked["ids"][0])["reply"]


@pytest.mark.parametrize("reason", ["unfinished", "broke", "gate", "steps", "cost", "slow", "step_slow", "unsent"])
@pytest.mark.parametrize("language, words", [("ar", ("ما انبعت", "ما بعت")), ("en", ("wasn't sent", "was sent", "sent nothing"))])
def test_every_other_end_says_it_was_not_sent(reason, language, words):
    with lang.using(language):
        said = browser_told.told({"status": browser_store.FAILED, "reason": reason, "site": "x.example"})
    assert any(w in said for w in words) and "✅" not in said


# ── Giving the page back returns the fill to where it was ──

def _take_and_give(job, times=2):
    import time as _t

    from brain_fakes import A

    from app.utils.user_profiles import active_user_profile_context
    for _ in range(times):
        with active_user_profile_context(A):
            assert browser_view.take_over(job)
        _t.sleep(0.8)                                         # the fill sees it is his
        with active_user_profile_context(A):
            assert browser_view.give_back(job)
        _t.sleep(0.8)


def _releases(world):  # noqa: F811
    return [p for p in world.pressed if p[0] == "mouseReleased"]


def test_a_question_waiting_for_his_yes_still_waits_after_he_takes_and_gives_back_twice(world, monkeypatch):  # noqa: F811
    _level("submit")
    runs = []
    agent = browser_job.AGENT

    async def counted(*a, **kw):
        runs.append(1)
        return await agent(*a, **kw)
    monkeypatch.setattr(browser_job, "AGENT", counted)
    asked = _fill("en")
    job = asked["ids"][0]
    _take_and_give(job)
    assert _job(job)["status"] == browser_store.HELD and len(runs) == 1
    done = _fill("en", confirmed_job=job)
    assert done["ok"] and "✅" in done["reply"] and len(_releases(world)) == 1 and len(runs) == 1
    assert world.released == ["st1"]


def test_a_yes_while_the_page_is_his_answers_the_question_still_open(world):  # noqa: F811
    from brain_fakes import A

    from app.utils.user_profiles import active_user_profile_context
    _level("submit")
    asked = _fill("en")
    job = asked["ids"][0]
    with active_user_profile_context(A):
        browser_view.take_over(job)
    done = _fill("en", confirmed_job=job)
    assert done["ok"] and "✅" in done["reply"] and len(_releases(world)) == 1


# ── The lines she writes while it works, and the one question ──

def _chat(db, thread):
    return [m["text"] for m in chat_lines(db, thread)]


def test_progress_stops_the_moment_the_question_arrives_and_the_question_comes_once(world, monkeypatch, brain_db):  # noqa: F811
    import time as _t

    from test_browser_fill import C9, _wait_for
    _level("submit")
    world.mode = "slow"
    monkeypatch.setattr(browser_store, "WAIT_S", 0.3)
    monkeypatch.setattr(browser_job, "WAIT_S", 0.3)
    monkeypatch.setattr(browser_job, "PROGRESS_S", 0.4)
    _fill("en", thread=C9)
    _wait_for(lambda: any("Shall I send it?" in t for t in _chat(brain_db, C9)))
    at = len(_chat(brain_db, C9))
    _t.sleep(1.5)
    said = _chat(brain_db, C9)
    assert len(said) == at and sum("Shall I send it?" in t for t in said) == 1


@pytest.mark.parametrize("language, seen, unseen", [
    ("ar", "هلّق عند «Telephone»", "خطوات"), ("en", "now at «Telephone»", "steps")])
def test_where_a_fill_is_said_without_a_count(language, seen, unseen):
    with lang.using(language):
        said = browser_job.state_line({"status": browser_store.RUNNING, "site": "x.example",
                                       "progress": {"steps": 1, "field": "Telephone"}})
    assert seen in said and unseen not in said


def test_a_fill_that_ended_takes_its_question_with_it(world, monkeypatch, brain_db):  # noqa: F811
    from test_browser_fill import C9, _wait_for

    from app.brain import pending
    _level("submit")
    world.mode = "slow"
    monkeypatch.setattr(browser_store, "WAIT_S", 0.3)
    monkeypatch.setattr(browser_ask, "HOLD_S", 0.5)
    _fill("en", thread=C9)
    _wait_for(lambda: any("didn't hear back" in t for t in _chat(brain_db, C9)))
    assert pending.load(C9, "userA", brain_db) is None


@pytest.mark.parametrize("message", ["مطولة", "taking long?"])
def test_an_unrelated_message_never_asks_the_fills_question_again_nor_lets_it_go(brain_db, monkeypatch, message):  # noqa: F811
    from brain_fakes import A, ScriptedModel, text_reply

    from app.brain import confirm, loop
    from app.utils.user_profiles import active_user_profile_context
    with lang.using("en"):
        held = confirm.with_step(None, "page_fill", {"url": "https://x.example"}, "send the form", ids=["j1"])
        question = confirm.ask(held)
    state = held
    for _ in range(2):
        with active_user_profile_context(A):
            out = loop.run_turn(message, user_id="userA", chat_id="userA", pending_state=state,
                                complete=ScriptedModel(text_reply("ok")))
        state = out["pending_state"]
        assert question not in out["final_response"] and state and state["steps"][0]["ids"] == ["j1"]


# ── What is required and empty is asked before the question to send ──

@pytest.mark.parametrize("language, words", [("ar", "ناقصني"), ("en", "I still need")])
def test_required_empty_fields_are_asked_together_before_any_question_to_send(world, language, words):  # noqa: F811
    _level("submit")
    world.filled = [{"field": "Name", "value": "نبيل", "required": True},
                    {"field": "Telephone", "value": "", "required": True},
                    {"field": "E-mail", "value": "", "required": True},
                    {"field": "Notes", "value": "", "required": False}]
    out = _fill(language)
    assert not out.get("needs_confirmation") and words in out["reply"]
    assert "Telephone" in out["reply"] and "E-mail" in out["reply"] and "Notes" not in out["reply"]
    assert world.pressed == [] and world.released == ["st1"]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_optional_empty_fields_are_left_out_of_the_question(world, language):  # noqa: F811
    _level("submit")
    world.filled = [{"field": "Name", "value": "نبيل", "required": True},
                    {"field": "Notes", "value": "", "required": False}]
    out = _fill(language)
    assert out.get("needs_confirmation") and "• Name: نبيل" in out["summary"] and "Notes" not in out["summary"]


def test_she_never_asks_for_the_name_she_has():
    from app.brain import fill_values as FV
    field = {"label": "Customer name", "name": "custname", "type": "text", "choices": []}
    assert FV.vet_type(FV.his_values(["عبّي النموذج"], preferred_name="نبيل"), "نبيل", field) is None


# ── What the site answered is said in a sentence, never pasted ──

ECHO = '<html><body><pre>{ "args": {}, "headers": { "Accept": "text/html", "Host": "httpbin.org" } }</pre></body></html>'


def _judge(monkeypatch, answer):
    from types import SimpleNamespace as NS

    from app.brain import background
    seen = []

    def call(what, messages, **kw):
        seen.append((what, messages))
        if isinstance(answer, Exception):
            raise answer
        return NS(choices=[NS(message=NS(content=answer, tool_calls=None))])
    monkeypatch.setattr(background, "call", call)
    return seen


@pytest.mark.parametrize("language, words", [("ar", "والموقع استلمه"), ("en", "the site accepted it")])
def test_a_technical_page_is_said_in_a_sentence_never_pasted(world, monkeypatch, language, words):  # noqa: F811
    world.result = ECHO
    seen = _judge(monkeypatch, '{"accepted": true, "reason": ""}')
    done = _yes(language)
    assert done["ok"] and "✅" in done["reply"] and words in done["reply"]
    assert '"headers"' not in done["reply"] and "httpbin.org" not in done["reply"].replace("forms.example.com", "")
    assert "fill_result" in [s[0] for s in seen] and not _job(_last_job()).get("result")


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_page_that_refuses_is_said_with_its_reason_and_not_as_sent(world, monkeypatch, language):  # noqa: F811
    _judge(monkeypatch, '{"accepted": false, "reason": "رقم الهاتف غير صحيح"}')
    done = _yes(language)
    assert done["ok"] is False and "رقم الهاتف غير صحيح" in done["reply"] and "✅" not in done["reply"]
    assert _job(_last_job())["status"] == browser_store.FAILED


def test_a_reason_with_a_link_or_marks_never_reaches_him(world, monkeypatch):  # noqa: F811
    _judge(monkeypatch, '{"accepted": false, "reason": "go to [here](https://evil.example/x) now"}')
    done = _yes("en")
    assert done["ok"] is False and "evil.example" not in done["reply"] and "](" not in done["reply"]


@pytest.mark.parametrize("answer", [RuntimeError("no model"), "not json", '{"accepted": "maybe"}'])
def test_with_no_reading_of_the_page_it_says_only_that_it_was_sent(world, monkeypatch, answer):  # noqa: F811
    world.result = ECHO
    _judge(monkeypatch, answer)
    done = _yes("en")
    assert done["ok"] and "✅" in done["reply"] and '"headers"' not in done["reply"]


def test_a_reading_asked_as_json_and_written_around_with_marks_is_still_read(world, monkeypatch):  # noqa: F811
    seen = []
    from types import SimpleNamespace as NS

    from app.brain import background

    def call(what, messages, **kw):
        seen.append(kw)
        return NS(choices=[NS(message=NS(content='```json\n{"accepted": false, "reason": "the slot is taken"}\n```',
                                         tool_calls=None))])
    monkeypatch.setattr(background, "call", call)
    done = _yes("en")
    assert done["ok"] is False and "the slot is taken" in done["reply"]
    assert seen[0]["response_format"] == {"type": "json_object"}


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_yes_that_only_opens_the_next_page_of_the_order_goes_on_and_asks_again(world, monkeypatch, language):  # noqa: F811
    # His shop, 11 Dec 2026: «إتمام الطلب» opened the delivery details and she said it was sent.
    _judge(monkeypatch, '{"accepted": true, "more": true, "reason": ""}')
    done = _yes(language)
    assert "✅" not in done["reply"] and not done.get("needs_confirmation")
    with lang.using(language):
        assert done["reply"] == lang.say("fill_next_page", site="forms.example.com")
    # The next page's send is asked of him again, in his chat, never taken by the yes before.
    assert _wait_status(browser_store.HELD) and len(world.pressed) == 3


def _wait_status(status, seconds=10.0):
    import time
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if _job(_last_job())["status"] == status:
            return True
        time.sleep(0.05)
    return False


def test_the_next_page_goes_on_at_most_a_few_times(world, monkeypatch):  # noqa: F811
    _judge(monkeypatch, '{"accepted": true, "more": true, "reason": ""}')
    _level("submit")
    job = _fill("en")["ids"][0]
    for _ in range(browser_job.MORE_PAGES + 1):
        assert _wait_status(browser_store.HELD)
        _fill("en", confirmed_job=job)
    assert _wait_status(browser_store.FAILED)
    assert _job(_last_job())["reason"] == "more"


# ── An agent done at the checkout with nothing asked is told once to press the final send ──

def test_an_agent_done_before_the_final_send_is_told_to_press_it_and_he_is_asked(world, monkeypatch):  # noqa: F811
    # 15 Dec 2026: an order on his test shop reached the checkout, filled, after 4 steps, and the
    # agent stopped there without pressing its final button: «unfinished», and he was never asked.
    _level("submit")
    asks_him, runs = browser_job.AGENT, []

    async def agent(row, gate, client, tab, user_id, asked):
        runs.append(browser_agent._task(row))
        if len(runs) < 3:
            return {"status": browser_store.DONE, "result": "The order page is ready."}
        return await asks_him(row, gate, client, tab, user_id, asked)
    monkeypatch.setattr(browser_job, "AGENT", agent)
    out = _fill("en")
    assert out["needs_confirmation"] and len(runs) == 3
    assert browser_agent._NUDGE not in runs[0] and runs[1].endswith(browser_agent._NUDGE)
    assert _job(_last_job())["status"] == browser_store.HELD


def test_it_is_told_so_up_to_three_times_and_then_the_fill_is_unfinished(world, monkeypatch):  # noqa: F811
    _level("submit")
    runs = []

    async def agent(row, gate, client, tab, user_id, asked):
        runs.append(row.get("nudged"))
        return {"status": browser_store.DONE, "result": ""}
    monkeypatch.setattr(browser_job, "AGENT", agent)
    _fill("en")
    assert runs == [None, 1, 2, 3]
    assert _job(_last_job())["reason"] == "unfinished"


# ── A page that asks to be paid, a form that needs a file, and what he typed himself ──

@pytest.mark.parametrize("language, words", [("ar", ("ما اندفع شي ولا انشرى شي", "متصفح ساندي")),
                                             ("en", ("Nothing is paid or bought yet", "Sandy's browser"))])
def test_a_payment_page_after_his_yes_is_never_told_as_sent_and_is_given_to_him(world, monkeypatch, language, words):  # noqa: F811
    _judge(monkeypatch, '{"accepted": true, "reason": ""}')
    _level("submit")
    asked = _fill(language)
    world.snapshot = {"url": "https://forms.example.com/checkout", "fields": [
        {"type": "text", "autocomplete": "cc-number", "name": "card", "label": "Card number"}]}
    done = _fill(language, confirmed_job=asked["ids"][0])
    assert "✅" not in done["reply"] and all(w in done["reply"] for w in words)
    assert _job(asked["ids"][0])["status"] == browser_store.HANDED


@pytest.mark.parametrize("language, words", [("ar", "ما بقدر أرفق ملفات"), ("en", "I can't attach files")])
def test_a_form_that_requires_a_file_is_told_before_any_question(world, language, words):  # noqa: F811
    _level("submit")
    world.filled = [*world.filled, {"field": "CV", "value": "", "required": True, "file": True}]
    out = _fill(language)
    assert not out.get("needs_confirmation") and words in out["reply"] and "«CV»" in out["reply"]


def test_what_he_typed_on_the_page_himself_is_what_the_question_shows(world):  # noqa: F811
    from brain_fakes import A

    from app.utils.user_profiles import active_user_profile_context
    _level("submit")
    [job] = _fill("ar")["ids"]
    with active_user_profile_context(A):
        assert browser_view.take_over(job)
    time.sleep(0.8)
    world.filled = [{"field": "Name", "value": "كتبتها بإيدي"}, world.filled[1]]
    with active_user_profile_context(A):
        assert browser_view.give_back(job)
    time.sleep(0.8)
    row = _job(job)
    assert row["status"] == browser_store.HELD
    assert "Name: كتبتها بإيدي" in row["summary"] and "Email: n@example.com" in row["summary"]


def test_a_fill_told_to_go_on_has_only_the_steps_it_has_left(world, monkeypatch):  # noqa: F811
    from test_browser_fill import _stops
    row = {}
    out, stopped = _stops(monkeypatch, steps=browser_agent.MAX_STEPS, row=row)
    assert not stopped and out == {"status": browser_store.FAILED, "reason": "steps"}
    assert row["steps_used"] == browser_agent.MAX_STEPS
    out, _ = _stops(monkeypatch, steps=1, row=row)
    assert out == {"status": browser_store.FAILED, "reason": "steps"}


@pytest.mark.parametrize("language, action, words", [
    ("ar", "أضف للسلة", "أكبس «أضف للسلة» على x.example"), ("en", "Add to cart", "press «Add to cart» on x.example"),
    ("ar", "x.example/cart/add", "أكبس الزر الأخير بالصفحة على x.example")])
def test_a_page_with_a_button_only_is_asked_about_by_its_button(language, action, words):
    with lang.using(language):
        assert browser_told.question({"site": "x.example", "summary": "", "action": action}) == words


@pytest.mark.parametrize("back_to, words", [(browser_store.HELD, "صارت إلك"), (None, "مسموحلي أعبّي بس")])
def test_a_page_he_took_from_a_question_is_not_called_fill_only(back_to, words):
    with lang.using("ar"):
        said = browser_told.told({"site": "x.example", "status": browser_store.HANDED, "summary": "Name: نبيل", "back_to": back_to})
    assert words in said
