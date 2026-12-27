"""A reply never says she deleted, added, changed or cancelled something unless a tool
did it in the same turn: checked by the server, on chat and voice alike, not left to the
prompt. On 19 Oct 2026 she said «حذفت» four times when nothing had been deleted."""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace as NS

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.blocks import items
from app.brain import honesty, lang, loop
from app.utils.user_profiles import active_user_profile_context


def _turn(model, message, pending=None):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA",
                             pending_state=pending, complete=model)


def _milk():
    with active_user_profile_context(A):
        return items.add("shopping", "حليب")


@pytest.mark.parametrize("text, kinds", [
    ("شلت الحليب من القائمة ✅", {"delete"}),
    ("تمام، وحذفتها كمان", {"delete"}),
    ("ضفت خبز للتسوق", {"add"}),
    ("عدّلت الموعد لبكرا", {"edit"}),
    ("لغيت تذكير الدوا", {"cancel"}),
    ("ما حذفت إشي، ما لقيت الحليب", set()),
    ("لسا ما ضفته", set()),
    ("بدك أحذف الحليب؟", set()),
    ("الجو حلو اليوم", set()),
])
def test_what_a_sentence_claims(text, kinds):
    assert honesty.claims(text) == kinds


# A true answer about what he did, what another did, or how a thing stands was taken out whole and
# «I haven't actually done that» said in its place (the audit of 23 Dec 2026).
@pytest.mark.parametrize("text", [
    "Your meeting is scheduled for Tuesday at 5pm.", "You added milk and bread yesterday.",
    "The match was moved to Friday.", "The report was created by the UN in 2020.",
    "إنت سجلت ٥٠ على الغدا امبارح", "موعدك تم تأجيله للخميس", "You've already logged 50 for lunch.",
    "It was cancelled because of the rain.", "The show has been cancelled.", "Here are the tasks you saved.",
    "They updated the app last week.", "He removed the old version in 2019.", "Two of your three tasks are done.",
    "هاي المهام اللي ضفتها إنت", "الشركة غيرت السعر", "المباراة انلغت بسبب المطر", "تم افتتاح المطار سنة ١٩٩٨",
    "Did you mean the one you deleted?", "حفظت الملف؟", "The app updated its prices.", "امبارح ضفت ٣ مهام",
])
def test_an_answer_about_what_is_or_what_he_did_is_no_claim(text):
    assert honesty.claims(text) == set()


@pytest.mark.parametrize("text, kinds", [
    ("I've deleted the milk.", {"delete"}), ("Deleted ✅", {"delete"}), ("Okay, added milk to the list!", {"add"}),
    ("It's been deleted.", {"delete"}), ("Your reminder has been cancelled.", {"cancel"}), ("It's done ✅", {"done"}),
    ("All done!", {"done"}), ("Milk added ✅", {"add"}), ("Reminder cancelled.", {"cancel"}), ("Done, what else?", {"done"}),
    ("I just added bread and removed the milk", {"add", "delete"}), ("The list has been cleared.", {"delete"}),
    ("I went ahead and moved it to Friday.", {"edit"}), ("It's removed from your list.", {"delete"}),
    ("Sure, I have scheduled it for you", {"add"}), ("I've got it saved", {"add"}), ("Your note is saved.", {"add"}),
    ("تم ✅", {"done"}), ("تم الحذف", {"done"}), ("تمام تم", {"done"}), ("الحليب تم حذفه", {"done"}), ("التذكير انلغى", {"cancel"}),
    ("الحليب شلته", {"delete"}), ("ضفت الحليب، شو كمان؟", {"add"}), ("اليوم ضفت الموعد", {"add"}),
    ("سجلت القهوة وحذفت الشاي", {"add", "delete"}),
])
def test_what_she_says_she_did_is_still_a_claim(text, kinds):
    assert honesty.claims(text) == kinds


# «عملت» / "made" claim a thing made (9 Dec 2026: on the call she said she made a page no tool
# made). Asked of him («شو عملت اليوم؟») it is a question, not her claim; a mistake made, or
# anything else that is not one of the things she makes, is an ordinary sentence.
@pytest.mark.parametrize("text, kinds", [
    ("عملتلك صفحة المخزون ✅", {"add"}),
    ("وعملت جدول المصاريف", {"add"}),
    ("عملت صفحة «المخزون»", {"add"}),
    ("عملتلك ياها ✅", {"add"}),
    ("عملت تذكير للدوا الساعة ٩", {"add"}),
    ("I made the stock page for you ✅", {"add"}),
    ("I made you a reminder for 9 ✅", {"add"}),
    ("I made it for you ✅", {"add"}),
    ("عملت غلطة، آسفة", set()),
    ("عملتلك مشكلة بالحساب، بصلّحها", set()),
    ("عملت كل اللي بقدر عليه", set()),
    ("I made a mistake there, sorry.", set()),
    ("I made sure the numbers add up.", set()),
    ("That made sense to me.", set()),
    ("ما عملت إشي", set()),
    ("شو عملت اليوم؟", set()),
    ("وين عملت الحجز؟", set()),
    ("I haven't made it yet.", set()),
])
def test_made_is_a_claim_of_a_thing_made(text, kinds):
    assert honesty.claims(text) == kinds, text


@pytest.mark.parametrize("claim", ["عملتلك صفحة المخزون ✅", "I made the stock page for you ✅"])
def test_a_page_said_made_with_no_tool_is_taken_out_and_one_made_stands(claim):
    # Only the claim goes: a mistake owned in the same reply stays.
    assert honesty.correct(f"I made a mistake earlier. {claim}", [], []).startswith("I made a mistake earlier.")
    assert honesty.unbacked(claim, []) == {"add"}
    assert honesty.unbacked(claim, ["board_list"]) == {"add"}
    assert honesty.unbacked(claim, ["board_create"]) == set()
    assert honesty.voice_correction(claim, [], "ar")


def test_a_claim_with_no_tool_is_replaced(brain_db):  # noqa: F811
    milk = _milk()
    state = _turn(ScriptedModel(text_reply("شلت الحليب من القائمة ✅")), "شيلي الحليب من القائمة")
    assert "شلت" not in state["final_response"]
    assert state["final_response"] == lang.PHRASES["nothing_done"]["ar"]
    with active_user_profile_context(A):
        assert items.get(milk) is not None


def test_a_claim_after_a_tool_that_found_nothing_says_what_the_tool_said(brain_db):  # noqa: F811
    model = ScriptedModel(tools_reply(call("list_delete", list="shopping", match_text="حليب")),
                          text_reply("شلت الحليب ✅"))
    state = _turn(model, "شيلي الحليب")
    assert state["final_response"].startswith("ما لقيت «حليب»")


def test_a_claim_after_a_tool_that_did_it_stays(brain_db):  # noqa: F811
    milk = _milk()
    model = ScriptedModel(tools_reply(call("list_delete", id=milk)), text_reply("شلت الحليب ✅"))
    assert _turn(model, "شيلي الحليب")["final_response"] == "شلت الحليب ✅"


def test_the_wrong_kind_of_tool_does_not_back_a_claim(brain_db):  # noqa: F811
    model = ScriptedModel(tools_reply(call("list_add", list="shopping", text="خبز")),
                          text_reply("ضفت الخبز وحذفت الحليب"))
    state = _turn(model, "ضيفي خبز وشيلي الحليب")
    assert "حذفت" not in state["final_response"] and "«خبز»" in state["final_response"]


def test_an_answer_beside_a_false_claim_is_kept(brain_db):  # noqa: F811
    model = ScriptedModel(text_reply("شلت الحليب.\nوبكرا عندك اجتماع الساعة عشرة."))
    state = _turn(model, "شيلي الحليب وشو عندي بكرا؟")
    assert "شلت" not in state["final_response"]
    assert "بكرا عندك اجتماع الساعة عشرة" in state["final_response"]


def test_a_held_bulk_delete_is_never_said_to_be_done(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        ids = [items.add("tasks", f"جيم {n}") for n in range(6)]
    model = ScriptedModel(tools_reply(call("list_delete", list="tasks", match_text="جيم",
                                           all_matching=True)), text_reply("حذفتهم كلهم ✅"))
    state = _turn(model, "احذفي كل مهام الجيم")
    assert "حذفتهم" not in state["final_response"]
    assert state["final_response"].startswith("متأكد إنك بدك تحذف")
    assert state["pending_state"] is not None
    with active_user_profile_context(A):
        assert all(items.get(i) for i in ids)


# ── voice: what she said is heard already, so she is told to put it right ─────

class _Socket:
    environ: dict = {}

    def __init__(self):
        self.sent = []

    def receive(self, timeout=None):
        time.sleep(0.04)
        return b"\x00\x00" * 640

    def send(self, data):
        self.sent.append(data)


def _content(**kw):
    base = dict(input_transcription=None, output_transcription=None, interrupted=None,
                model_turn=None, turn_complete=None)
    base.update(kw)
    return NS(server_content=NS(**base), tool_call=None, go_away=None,
              session_resumption_update=None)


class _Gemini:
    """One turn: optionally a tool call, then «حذفت الحليب» and the turn's end."""

    def __init__(self, tool=None):
        self.tool = tool
        self.notes = []
        self.answered = asyncio.Event()
        self.done = asyncio.Event()
        self.turns = 0

    async def send_realtime_input(self, **kw):
        return None

    async def send_client_content(self, **kw):
        self.notes.append(kw)

    async def send_tool_response(self, function_responses):
        self.answered.set()

    async def receive(self):
        self.turns += 1
        if self.turns > 1:
            self.done.set()
            await asyncio.sleep(3600)
        if self.tool:
            yield NS(server_content=None, go_away=None, session_resumption_update=None,
                     tool_call=NS(function_calls=[NS(id="1", name=self.tool[0], args=self.tool[1])]))
            await self.answered.wait()
        yield _content(input_transcription=NS(text="شيلي الحليب"))
        yield _content(output_transcription=NS(text="حذفت الحليب من القائمة"))
        yield _content(turn_complete=True)


class _Manager:
    async def __aexit__(self, *a):
        return None


def _call(monkeypatch, gemini, save=None):
    from app.api.voice_ws import live_relay, memory, session as sess

    monkeypatch.setattr("app.config.GEMINI_API_KEY", "test-key", raising=False)
    monkeypatch.setattr(sess, "_build_cached_instruction", lambda who, channel=None: "تعليمات")
    monkeypatch.setattr(sess, "resolve_speaker_label", lambda who: "سامي")
    monkeypatch.setattr(sess, "load_recent_turns", lambda who: [])
    monkeypatch.setattr(sess, "speaker_gate", lambda who, channel: False)
    monkeypatch.setattr(sess, "session_context_for", lambda *a: "")
    monkeypatch.setattr(sess, "remember_live_model", lambda name: None)
    monkeypatch.setattr(sess, "voice_seconds_left", lambda who: 3600.0)
    monkeypatch.setattr(sess, "add_voice_seconds", lambda who, s: None)
    monkeypatch.setattr(live_relay, "_save_voice_turn", save or (lambda *a: None))

    async def _open(client, config, only=""):
        return _Manager(), gemini, "fake-live", None
    monkeypatch.setattr(sess, "_open_live_session", _open)
    memory.set_voice_identity("userA")
    memory.set_voice_channel("مكالمة التطبيق")

    async def run():
        task = asyncio.ensure_future(sess._live_session(_Socket(), "test"))
        await asyncio.wait_for(gemini.done.wait(), 5)
        task.cancel()
        try:
            await task
        except (asyncio.CancelledError, Exception):  # noqa: BLE001 — the call is torn down
            pass
    try:
        asyncio.run(run())
    finally:
        memory.set_voice_identity("")
        memory.set_voice_channel("")
    return [n for n in gemini.notes if n.get("turn_complete")]


def test_voice_a_claim_with_no_tool_is_put_right(monkeypatch, brain_db):  # noqa: F811
    notes = _call(monkeypatch, _Gemini())
    assert len(notes) == 1
    said = notes[0]["turns"][0].parts[0].text
    assert "ما انعمل" in said


def test_voice_a_claim_after_the_tool_did_it_stands(monkeypatch, brain_db):  # noqa: F811
    milk = _milk()
    assert _call(monkeypatch, _Gemini(tool=("list_delete", {"id": milk}))) == []
    with active_user_profile_context(A):
        assert items.get(milk) is None


# A reassurance before the verb is no negation: «لا تقلق، حذفته» says it was deleted. The
# negation that counts is the verb's own, in its own clause (independent review, 29 Oct 2026).
@pytest.mark.parametrize("text, kinds", [
    ("لا تقلق، حذفته ✅", {"delete"}),
    ("ما في مشكلة، شلته", {"delete"}),
    ("لا تقلق حذفته", {"delete"}),
    ("لا، ضفته", {"add"}),
    ("ما حذفت", set()),
    ("لسا ما ضفت", set()),
    ("No worries, deleted it ✅", {"delete"}),
    ("Don't worry, removed.", {"delete"}),
    ("Don't worry I've removed it", {"delete"}),
    ("No problem, I added it.", {"add"}),
    ("I didn't delete it.", set()),
    ("I haven't added it yet.", set()),
    ("It hasn't been deleted.", set()),
    ("Nothing was removed.", set()),
])
def test_a_reassurance_is_not_the_verbs_negation(text, kinds):
    assert honesty.claims(text) == kinds, text


class _SplitGemini(_Gemini):
    """The call as the app's live model runs it (29 Oct 2026): the tool and his words end one
    turn, and «ضفتها» comes alone in the next."""

    def __init__(self, tool, heard, said):
        super().__init__(tool)
        self.heard, self.said = heard, said

    async def receive(self):
        self.turns += 1
        if self.turns > 1:
            self.done.set()
            await asyncio.sleep(3600)
        yield _content(input_transcription=NS(text=self.heard))
        yield NS(server_content=None, go_away=None, session_resumption_update=None,
                 tool_call=NS(function_calls=[NS(id="1", name=self.tool[0], args=self.tool[1])]))
        await self.answered.wait()
        yield _content(turn_complete=True)
        yield _content(output_transcription=NS(text=self.said))
        yield _content(turn_complete=True)


# What the tool did stands until she answers: the honesty check told her «nothing was
# added» after every add of a call, so she took back what was done.
@pytest.mark.parametrize("heard, said", [
    ("ضيفي حليب", "ضفت الحليب للقائمة"),
    ("add milk", "I added the milk to your list."),
])
def test_voice_a_tool_in_one_turn_backs_the_claim_in_the_next(monkeypatch, brain_db, heard,  # noqa: F811
                                                             said):
    notes = _call(monkeypatch, _SplitGemini(("list_add", {"list": "shopping", "text": "حليب"}),
                                            heard, said))
    assert notes == []



class _SpokenSplitGemini(_SplitGemini):
    """The call as he heard it on 20 Dec 2026: she speaks in the tool's own turn («هلا
    بشغّلها»), the tool runs, and «تم» comes in the next turn. ``early``: the tool's turn
    ends before its answer is back."""

    def __init__(self, tool, heard, before, said, early=False):
        super().__init__(tool, heard, said)
        self.before, self.early = before, early

    async def receive(self):
        self.turns += 1
        if self.turns > 1:
            self.done.set()
            await asyncio.sleep(3600)
        yield _content(input_transcription=NS(text=self.heard))
        yield _content(output_transcription=NS(text=self.before))
        yield NS(server_content=None, go_away=None, session_resumption_update=None,
                 tool_call=NS(function_calls=[NS(id="1", name=self.tool[0], args=self.tool[1])]))
        if not self.early:
            await self.answered.wait()
        yield _content(turn_complete=True)
        await self.answered.wait()
        yield _content(output_transcription=NS(text=self.said))
        yield _content(turn_complete=True)


# «شغّلي المروحة»: «هلا بشغّلها», the fan went on, «تم التشغيل», then «لم أتمكن» (20 Dec 2026).
# Her words in the tool's own turn ended the turn of ours, the tool that worked was forgotten
# with it, and her «تم» in the next turn was told it had no tool behind it. A claim said in
# the tool's turn itself, before its answer, waits for that answer too.
@pytest.mark.parametrize("before, said, early", [
    ("هلا بضيفه", "تم، ضفت الحليب للقائمة", False),
    ("هلا بضيفه", "تم، ضفت الحليب للقائمة", True),
    ("تم", "ضفت الحليب للقائمة", True),
    ("Adding it now.", "Done, I added the milk.", False),
])
def test_voice_her_words_in_the_tools_turn_keep_what_it_did(monkeypatch, brain_db,  # noqa: F811
                                                           before, said, early):
    notes = _call(monkeypatch, _SpokenSplitGemini(
        ("list_add", {"list": "shopping", "text": "حليب"}), "ضيفي حليب", before, said, early))
    assert notes == []


# One voice turn is one trace row (29 Oct 2026): his words, her answer and the tool came as
# two rows, one with no reply and one with no request, and the turn was never kept in
# memory, which needs both.
@pytest.mark.parametrize("heard, said", [
    ("ضيفي حليب", "ضفت الحليب للقائمة"),
    ("add milk", "I added the milk to your list."),
])
def test_voice_one_turn_is_one_trace_row_and_one_memory(monkeypatch, brain_db, heard, said):  # noqa: F811
    from app.features import trace_store

    rows, kept = [], []
    monkeypatch.setattr(trace_store.Trace, "finish", lambda self, **kw: rows.append(
        {**kw, "tools": [t["name"] for t in self.tools]}))
    _call(monkeypatch, _SplitGemini(("list_add", {"list": "shopping", "text": "حليب"}), heard, said),
          save=lambda *a: kept.append(a[:2]))
    assert rows == [{"request": heard, "reply": said, "routed_by": "voice",
                         "tools": ["list_add"]}]
    assert kept == [(heard, said)]


class _ToolAnswers(_SplitGemini):
    """Keeps what each tool call was answered with."""

    def __init__(self, *a):
        super().__init__(*a)
        self.answers = []

    async def send_tool_response(self, function_responses):
        self.answers += [r.response for r in function_responses]
        self.answered.set()


# «add lemon to buying list» was done right and answered in Arabic (29 Oct 2026): a tool's
# answer went back with no word of the turn's language, and the live model fell back to the
# Arabic of its instructions. Each answer now says which language he just spoke.
@pytest.mark.parametrize("heard, said, language", [
    ("add lemon to the shopping list", "I added lemon to your list.", "English"),
    ("ضيفي ليمون للأغراض", "ضفت الليمون.", "Arabic"),
])
def test_voice_a_tools_answer_says_the_language_he_just_spoke(monkeypatch, brain_db, heard,  # noqa: F811
                                                              said, language):
    gemini = _ToolAnswers(("list_add", {"list": "shopping", "text": "lemon"}), heard, said)
    _call(monkeypatch, gemini)
    assert [a.get("answer_in") for a in gemini.answers] == [language]


def test_every_claim_kind_has_its_words_in_both_languages():
    # «شغّلت» with no tool behind it raised KeyError('said_switch') and dropped the call.
    for kind in honesty.BACKED_BY:
        for language in ("ar", "en"):
            with lang.using(language):
                assert lang.say(f"said_{kind}") != f"said_{kind}"
    with lang.using("ar"):
        assert honesty.voice_correction("شغلت الضو", []) is not None


def test_the_radio_backs_she_turned_it_on():
    assert not honesty.unbacked("شغلت الراديو", ["radio_play"])
    assert not honesty.unbacked("طفيت الراديو", ["radio_control"])


@pytest.mark.parametrize("said, tool", [
    ("حفظت الصورة بألبومك.", "photo_keep"), ("Added the photo to your album.", "photo_keep"),
    ("عملتلك مجموعة صور للعرس.", "photo_group_save"), ("مسحت المجموعة.", "photo_group_delete"),
    ("ضفت المهمة.", "task_create"), ("I've updated the task.", "task_update"),
    ("لغيت المهمة.", "task_cancel"), ("حذفت التذكير.", "schedule_cancel"),
    ("سجلت عيد ميلادك.", "birthday_set"), ("ضفت المهام على قائمتك.", "listen_tasks_add"),
    ("طفيت حركاتي.", "idle_moves"), ("ضفت الجهاز.", "device_manage"),
])
def test_a_true_sentence_stands_on_the_tool_that_did_it(said, tool):
    """She kept his photo, and the reply that said so was replaced with «I did nothing»."""
    assert honesty.claims(said)
    assert honesty.correct(said, [tool], [(tool, {"ok": True})]) == said


@pytest.mark.parametrize("said, tool", [
    ("حطّيت ساعات الهدوء من ١١ لـ٧.", "notifications"), ("شلت ساعات الهدوء.", "notifications"),
    ("ضبطت ساعات الهدوء.", "notifications"), ("I removed your quiet hours.", "notifications"),
    ("حطّيتلك ميزانية ٣٠٠٠ بالشهر.", "settings"), ("شلت الميزانية.", "settings"), ("لغيت الميزانية.", "settings"),
    ("حطّيت الموعد يوم الخميس.", "list_update"), ("رجعت عن آخر تعديل.", "undo"),
    ("نقلت البيض لقائمة المهام.", "list_add"), ("علّمت «الكهربا» إنها خلصت ✅", "list_update"),
    ("خصمت ٢ كيلو من التفاح الأحمر.", "table_rows_update"), ("بلّشت جلسة تركيز لمدة ٤٠ دقيقة.", "focus"),
    ("كتبت عن وزنك اليوم.", "remember"), ("تذكّرت إنك صرت تحب البصل.", "remember"),
    ("I've set quiet hours from 11 PM to 7 AM.", "notifications"),
])
def test_what_she_says_she_did_stands_only_with_a_tool_behind_it(said, tool):
    """The verbs she really uses, true after the tool that did it and taken out with none."""
    assert honesty.correct(said, [tool], [(tool, {"ok": True})]) == said
    assert honesty.unbacked(said, [])


def test_what_waits_for_his_yes_is_not_said_to_be_sent():
    asked = "متأكد إنك بدك أبعت الإيميل؟ (اه/لأ)"
    assert honesty.correct("بعتّها!\n" + asked, [], [], asked) == asked


def test_a_receipt_saved_was_not_taken_back():
    said = "سجّلت الفاتورة ✅\nرجعت عن تسجيل الفاتورة."
    assert honesty.correct(said, ["receipt_save"], []) == "سجّلت الفاتورة ✅"


@pytest.mark.parametrize("text", [
    "إذا حذفت القائمة بترجع بالتراجع.", "لما خلصت الحرب رجعت الناس.", "أهلين! رجعت بالسلامة؟", "كتبتلك قصيدة عن البحر:",
    "خلصت المباراة؟", "Once it's deleted, you can undo it.", "اليوم سجّلت وزنك ٨٠ كيلو.", "هالأسبوع سجلت ٣ مصاريف.",
    "The game started at nine and finished late.",
    "كانت ليلى بالبيت. سكرت الباب وطلعت. " + "ومشت عالبحر وحكت مع الناس وضحكت. " * 8])
def test_ordinary_talk_with_the_same_verbs_claims_nothing(text):
    assert honesty.claims(text) == set()


def test_a_summary_keeps_every_line_of_what_was_written():
    said = "سجّلت وزنك ٨٠ كيلو ونمت ٧ ساعات.\n- ضفت حليب.\n- وكمان خلّصت الفيزيا."
    assert honesty.correct(said, ["summarize"], [("summarize", {"ok": True})]) == said


def test_what_is_left_of_a_list_keeps_its_lines_and_numbers():
    said = "عندك اليوم:\n1. اجتماع الساعة عشرة\n2. ضفت حليب\n3. نادي بـ3.5 شيكل"
    assert honesty.honest(said, [], []) == "عندك اليوم:\n1. اجتماع الساعة عشرة\n3. نادي بـ3.5 شيكل"


# What reads, or whose doing none of the claiming words says: no sentence of hers rests on it.
_CLAIMS_NOTHING = {
    "board_list", "day_brief", "device_state", "face_move", "face_show", "fill_status", "listen_sessions",
    "page_browse", "page_fill", "page_read", "person_recall", "photo_look", "photos_find", "recall",
    "robot_events", "rule_list", "self_state", "service_read", "skill_list", "skill_open", "summarize", "table_list",
    "table_query",
    "task_list", "weather", "web_search"}


def test_every_tool_that_writes_backs_what_she_says_of_it():
    from app.brain import tools
    backing = set().union(*honesty.BACKED_BY.values())
    assert set(tools.HANDLERS) - backing == _CLAIMS_NOTHING
    assert backing - set(tools.HANDLERS) == {"confirm"}, "a tool that is gone backs nothing"
