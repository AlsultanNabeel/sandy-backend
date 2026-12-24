"""A yes with words after it runs what is held only when they leave it a yes: a new request joined to
it, or the action's own object. A question, a change, a «before» or a «but» is answered first."""
from __future__ import annotations

import pytest

from app.brain import confirm

DELETE = {"summary": "تحذف «حليب» و«خبز»"}
DELETE_EN = {"summary": "delete «milk» and «bread»"}
FORM = {"summary": "أبعت النموذج على x.example بهالمعلومات: الاسم: نبيل", "steps": [{"tool": "page_fill"}]}
FORM_EN = {"summary": "send the form on x.example with: Name: Nabeel", "steps": [{"tool": "page_fill"}]}


@pytest.mark.parametrize("held", [DELETE, DELETE_EN, FORM, FORM_EN])
@pytest.mark.parametrize("said", [
    "ok but change the name first", "yes but not yet", "ok what will be deleted?", "okay show me the form first",
    "تمام خليني اشوف قبل", "اوكي غيري الايميل قبل ما تبعتي", "اه طيب شو رح تبعتي؟", "ok so what's the weather",
    "fine, how are you", "اه وغيري الإيميل", "yes and change the email", "اه وين القائمة", "اه وشو رح ينحذف؟",
    "yes only the first one", "اه بس خليني أفكر", "ok let me think", "اه ما تبعتي", "yes and wait for me before you send",
    "تمام استنى شوي",
])
def test_words_that_hold_a_yes_back_are_never_a_yes(held, said):
    assert confirm.answer(said, held) != "yes"


@pytest.mark.parametrize("held, said", [
    (DELETE, "اه احذفي الأولى بس"), (DELETE, "اه احذفي الجبنة"), (DELETE_EN, "yes delete only milk"),
    (DELETE_EN, "yes delete the cheese"),
])
def test_the_verb_with_another_object_is_not_a_yes_to_this_one(held, said):
    assert confirm.answer(said, held) != "yes"


@pytest.mark.parametrize("held, said", [
    (DELETE, "اه شكراً كتير"), (DELETE, "اه احذفي الحليب والخبز"), (DELETE, "اه احذفيهم كلهم"), (DELETE, "تمام انا متأكد"),
    (DELETE, "اه لو سمحتي"), (DELETE, "اه وبس"), (DELETE_EN, "yes I'm sure"), (DELETE_EN, "yes, that's right"),
    (DELETE_EN, "ok delete the milk and bread"), (DELETE_EN, "yes delete all of them"), (DELETE_EN, "yes please, thank you"),
    (FORM, "اه ابعتيه"), (FORM, "ابعتيه"), (FORM, "تمام ابعتي النموذج"), (FORM_EN, "yes book it"), (FORM_EN, "send it"),
    (FORM_EN, "ok submit the form"), ({"summary": "ضيف ٢ مهام لقائمة المهام: أ، ب"}, "اه ضيفيهم"),
    ({"summary": "add 2 tasks to your task list: a, b"}, "yes add them"), ({"summary": "remove Lamp from your devices"}, "yes remove it"),
    ({"summary": "أكمّل مهارة «س» بلا «ص»"}, "اه كمّلي"), ({"summary": "go on with the skill «s» without «p»"}, "yes go on"),
])
def test_a_yes_said_the_way_people_say_it_is_one(held, said):
    assert confirm.answer(said, held) == "yes"


@pytest.mark.parametrize("held, said", [
    (DELETE, "اه وضيفي خبز"), (DELETE_EN, "yes and add bread"), (DELETE_EN, "yes then add bread"),
    ({"summary": "تحذف «جيم ٠» و«جيم ١» و٤ كمان"}, "اه واحذفي كمان كل مهام الشغل"),
    (DELETE, "اه احذفيهم وضيفي جبنة"), (DELETE, "اه احذفي الحليب والخبز وضيفي جبنة"), (DELETE, "تمام وبعدين ذكريني بكرا"),
])
def test_a_new_request_joined_to_a_yes_runs_it_and_goes_on(held, said):
    assert confirm.read(said, held) == ("yes", True)


@pytest.mark.parametrize("said, held", [("ابعتي رسالة لأمي", FORM), ("order a pizza too", FORM_EN)])
def test_a_forms_verb_with_something_else_leaves_the_form_waiting(said, held):
    assert confirm.answer(said, held) == "other"


@pytest.mark.parametrize("said", ["لا تبعتيه", "لا", "don't send it", "اه لا"])
def test_a_no_to_a_form_is_a_no(said):
    assert confirm.answer(said, FORM_EN if said.isascii() else FORM) == "no"
