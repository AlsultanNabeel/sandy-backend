"""A chat step is sent the everyday tools, the groups his message points at and `more_tools`
for the rest (`brain/tool_groups.py`), and still every offered tool is within reach."""
from __future__ import annotations

import json

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401
from test_every_app_action_has_a_surface import everything_on  # noqa: F401

from app.brain import loop, tool_groups, tools
from app.utils.user_profiles import active_user_profile_context

USER = "u1"


@pytest.fixture(autouse=True)
def nothing_kept():
    tool_groups._kept.clear()
    yield
    tool_groups._kept.clear()


def _names(specs):
    return {s["function"]["name"] for s in specs}


def test_every_offered_tool_is_in_the_core_or_one_group(everything_on):  # noqa: F811
    offered = _names(tools.openai_tools(USER))
    homeless = sorted(n for n in offered if n not in tool_groups.CORE and not tool_groups.group_of(n))
    assert not homeless, f"a tool no chat step can be sent: add it to CORE or a group: {homeless}"
    listed = set(tool_groups.CORE).union(*(names for _w, names, _k in tool_groups.GROUPS.values()))
    assert not sorted(listed - set(tools.HANDLERS)), "a group names a tool that does not exist"
    twice = [n for n in listed if sum(n in names for _w, names, _k in tool_groups.GROUPS.values()) > 1]
    assert not twice


def test_more_tools_reaches_every_offered_tool(everything_on):  # noqa: F811
    turn = tool_groups.Turn(tools.openai_tools(USER), "مرحبا")
    more = next(s for s in turn.specs if s["function"]["name"] == tool_groups.MORE)
    for group in more["function"]["parameters"]["properties"]["group"]["enum"]:
        assert turn.load(group)["ok"]
    assert _names(turn.specs) == _names(tools.openai_tools(USER))


def test_a_hello_is_sent_a_fraction_of_the_tools(everything_on):  # noqa: F811
    full = tools.openai_tools(USER)
    sent = tool_groups.Turn(full, "مرحبا").specs
    size = lambda specs: len(json.dumps(specs, ensure_ascii=False))  # noqa: E731
    assert size(sent) < size(full) * 0.35, (size(sent), size(full))
    assert "list_add" in _names(sent) and "board_change" not in _names(sent)


# Said as he says them; each must send its group with the step.
_SAID = {
    "tables": ["سجليلي بنزين 200 شيكل بجدول السيارة", "كم صرفت على البنزين هالشهر بجدول المصاريف؟",
               "track my inventory in a table", "اعمليلي جدول للأدوية مع المواعيد"],
    "tasks": ["كل ساعة شوفي سعر الدولار وقليلي اذا نزل", "تابعيلي سعر الايفون",
              "نبهيني اذا الطقس صار مطر", "track the bitcoin price and tell me if it drops"],
    "browser": ["اقري هالرابط https://x.com/a", "احجزيلي غرفة على بوكينج", "اطلبيلي سماعة من جوميا",
                "read this https://example.com"],
    "home": ["علمي زر تشغيل المروحة", "سمي اللمبة ضو الصالون", "احفظي مشهد السهرة",
             "حطي المروحة بغرفة النوم"],
    "photos": ["وين صورة البحر؟", "احفظي هالصور بالألبوم", "find my beach photos"],
    "radio": ["شغلي اذاعة القرآن", "play some jazz radio", "وقفي الراديو", "علّي الصوت"],
    "listen": ["شو حكينا بالاجتماع امبارح؟", "احفظي جلسة الاستماع", "what did the lecture say"],
    "pages": ["اعمليلي صفحة للمصاريف", "زيدي رسم بياني على صفحة البيت", "make me a dashboard for my gym"],
    "app": ["غيري لهجتك للشامية", "جاوبيني بالموديل الكبير دايما", "always use the big model",
            "خلي ردودك أطول", "اختصري دايما", "keep your replies shorter", "خلي ميزانيتي 3000", "رتبي الشاشة الرئيسية", "وقت تركيز ساعتين",
            "طفي الإشعارات"],
    "robot": ["حدّثي الروبوت", "حركي راسك", "عيد ميلادي 14 فبراير", "رحبي فيي لما ارجع عالبيت"],
    "self": ["شو قطعك؟", "شو بتقدري تعملي؟", "ليش ما زبط؟", "is your mic working?"],
    "rules": ["شو قواعدك؟", "امسحي القاعدة تبعت الايموجي", "بعتيلي ملخص أسبوعي كل جمعة"],
    "services": ["شو عندي بكرا بتقويم جوجل؟", "افتحي مشكلة على جيت هاب", "اربطيني بجيت هاب",
                 "what's on my google calendar", "list my open github issues"],
    "skills": ["اكتبي بدفترك طريقة حساب المصاريف", "عدلي الطريقة بدفترك"],
}


@pytest.mark.parametrize("group, message", [(g, m) for g, ms in _SAID.items() for m in ms])
def test_what_he_says_sends_its_group(group, message):
    assert group in tool_groups.pointed_at(message)


def test_every_group_is_said_somewhere():
    assert set(_SAID) == set(tool_groups.GROUPS)


@pytest.mark.parametrize("message, group", [("شو صار بالمؤتمر؟", "photos"), ("سكّريه", "radio"),
                                            ("وكمان واحد", "tables")])
def test_a_request_with_no_word_of_its_group_still_sees_its_tools_named(everything_on, message,  # noqa: F811
                                                                         group):
    # With no word to send the group, the model only knows the tool exists from `more_tools`:
    # every tool of every group not sent is named there, with what it is for and which core
    # tool it is not.
    turn = tool_groups.Turn(tools.openai_tools(USER), message)
    assert group not in turn.groups
    more = next(s["function"] for s in turn.specs if s["function"]["name"] == tool_groups.MORE)
    assert group in more["parameters"]["properties"]["group"]["enum"]
    for name in tool_groups.GROUPS[group][1]:
        assert name in more["description"]


@pytest.mark.parametrize("group, core_tool", [("tables", "list_add"), ("tasks", "schedule"),
                                              ("browser", "web_search"), ("home", "device_control"),
                                              ("photos", "recall"), ("listen", "recall")])
def test_a_group_near_a_core_tool_says_it_is_not_that_tool(group, core_tool):
    assert core_tool in tool_groups.GROUPS[group][0]


@pytest.mark.parametrize("message, group, tool", [
    ("ضيفي صف للجدول تبع المصاريف", "tables", "table_rows_add"),
    ("add a row to my gym table", "tables", "table_rows_add"),
    ("احجزيلي فندق بالقاهرة", "browser", "page_browse"),
    ("شغلي الراديو", "radio", "radio_play"),
    ("علّمي زر الريموت تبع المكيف", "home", "ir_remote"),
    ("رتبيلي الشاشة الرئيسية", "app", "screen_layout"),
    ("اعمليلي صفحة للمصاريف", "pages", "board_create"),
    ("ضيفي الطقس على صفحة اليوم", "app", "screen_layout"),
    ("كرري الروبوت بصفحة اليوم", "app", "screen_layout"),
    ("put the weather on the today page", "app", "screen_layout"),
])
def test_the_message_sends_the_group_it_points_at(everything_on, message, group, tool):  # noqa: F811
    assert group in tool_groups.pointed_at(message)
    assert tool in _names(tool_groups.Turn(tools.openai_tools(USER), message).specs)


def test_a_word_inside_another_word_points_at_nothing():
    assert "tables" not in tool_groups.pointed_at("مرحبا كيفك")
    assert "radio" not in tool_groups.pointed_at("شو الطقس بكرا؟")


def test_a_group_used_stays_for_the_conversations_next_turn(everything_on):  # noqa: F811
    offered = tools.openai_tools(USER)
    first = tool_groups.Turn(offered, "ضيفي صف للجدول", thread_id="t1")
    first.used(["table_rows_add"])
    assert "table_rows_add" in _names(tool_groups.Turn(offered, "وكمان واحد", thread_id="t1").specs)
    assert "table_rows_add" not in _names(tool_groups.Turn(offered, "وكمان واحد", thread_id="t2").specs)


def test_a_chat_turn_loads_a_group_and_uses_it_the_next_step(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"radio": ["userA"]}')
    model = ScriptedModel(tools_reply(call(tool_groups.MORE, group="radio")),
                          tools_reply(call("radio_control", "c2", action="stop")),
                          text_reply("وقفته"))
    with active_user_profile_context(A):
        loop.run_turn("سكّريه", user_id="userA", chat_id="userA", complete=model)
    assert "radio_control" not in model.tool_names[0] and tool_groups.MORE in model.tool_names[0]
    assert "radio_control" in model.tool_names[1]
    answer = json.loads(model.seen[1][-1]["content"])
    assert answer["ok"] and "radio_control" in answer["tools"]


def test_the_core_comes_first_whatever_the_message_adds(everything_on):  # noqa: F811
    # The provider caches the prompt up to its first changed byte, tools first (H1): a turn that
    # adds a group keeps the core's bytes in front.
    offered = tools.openai_tools(USER)
    plain = json.dumps(tool_groups.Turn(offered, "مرحبا").specs, ensure_ascii=False)
    tables = json.dumps(tool_groups.Turn(offered, "ضيفي صف للجدول").specs, ensure_ascii=False)
    core = json.dumps([s for s in offered if s["function"]["name"] in tool_groups.CORE],
                      ensure_ascii=False)[:-1]
    assert plain.startswith(core) and tables.startswith(core)


@pytest.mark.parametrize("message", [
    "ضيفي حليب", "وضيفي خبز", "بدي تذكّريني بالدوا", "احذفي آخر مصروف", "شو سعر الذهب اليوم؟",
    "كيف الطقس بكرا؟", "صرفت خمسين على الغدا", "طفّي المكيف بعد ساعة", "اعمليلي صفحة للمصاريف",
    "دوري على الذهب", "وين صورة البحر؟", "remind me tomorrow at 9am", "please add milk",
    "what's the weather tomorrow?", "look up gold prices in Amman", "show me my photos"])
def test_words_only_a_tool_can_answer_are_known(message):
    assert tool_groups.asks(message)


@pytest.mark.parametrize("message", [
    "مرحبا", "كيفك؟", "احكيلي نكتة", "ضفت الملح وطلعت الطبخة زاكية", "عندي ضيوف اليوم",
    "رجعت من الشغل تعبان", "بحب صوت المطر", "اعمليلي خطة دراسة", "علي صاحبي اجا", "وقفت السيارة",
    "دوري بكرا", "I added salt and it was great", "in order to win you need luck",
    "the light in the room is nice", "tell me a joke", "",
    "لخصي هالنص: " + "كلام طويل " * 40 + "ضيفي ملح"])
def test_plain_talk_and_stories_ask_for_nothing(message):
    assert not tool_groups.asks(message)
