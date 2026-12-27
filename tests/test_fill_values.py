"""A fill writes and picks only what he said (`brain/fill_values.py`): his values are read from
his own words by code (his messages and his profile's name, never the model's), and
every value typed, every box ticked and every option picked is checked against them before it
is done. A value he did not give is refused, and he is asked; a choice of his is never typed
into a text field («نبيل لارج», the size in the name, on 4 Nov 2026); a value is his only as he
said it, never one that looks like it. The question before sending shows every field with its
value and says which required one is empty. In both languages."""
from __future__ import annotations

import pytest

from app.brain import fill_values as FV
from app.brain import lang

CHOICES = ["Small", "Medium", "Large", "Bacon", "Extra Cheese", "Onion", "Mushroom"]
NAME = {"label": "Customer name", "name": "custname", "type": "text", "choices": CHOICES}
PHONE = {"label": "Telephone", "name": "custtel", "type": "tel", "choices": CHOICES}
EMAIL = {"label": "E-mail address", "name": "custemail", "type": "email", "choices": CHOICES}
NOTES = {"label": "Delivery instructions", "name": "comments", "type": "textarea", "choices": CHOICES}


def _values(*said, name="نبيل"):
    return FV.his_values(list(said), preferred_name=name)


# ── Only his name ──

def test_with_only_his_name_only_his_name_is_written():
    values = _values("حطي اسمي")
    assert FV.vet_type(values, "نبيل", NAME) is None
    assert FV.vet_type(values, "123-456-7890", PHONE) == FV.NOT_HIS
    assert FV.vet_type(values, "n@example.com", EMAIL) == FV.NOT_HIS
    for option in ("Large", "Medium", "Bacon", "Mushroom"):
        assert FV.vet_choose(values, option, checked=False) == FV.NOT_HIS


def test_his_name_is_his_whether_or_not_he_names_it():
    assert FV.vet_type(_values("عبّي النموذج"), "نبيل", NAME) is None
    assert FV.vet_type(_values("fill it with my name"), "نبيل", NAME) is None
    assert FV.vet_type(FV.his_values(["عبّي النموذج"]), "نبيل", NAME) == FV.NOT_HIS       # no name kept


# ── A choice of his is picked, never typed («نبيل لارج») ──

def test_the_size_he_said_is_picked_and_never_written_into_his_name():
    values = _values("حطي اسمي ولارج")
    assert FV.vet_choose(values, "Large", checked=False) is None
    assert FV.vet_type(values, "نبيل لارج", NAME) == FV.NOT_HIS
    assert FV.vet_type(values, "لارج", NAME) == FV.A_CHOICE
    assert FV.vet_choose(values, "Medium", checked=False) == FV.NOT_HIS
    assert FV.vet_type(values, "نبيل", NAME) is None


def test_a_value_is_never_written_into_a_field_of_another_kind():
    values = _values("fill the form: name Nabeel, email n@example.com, phone 0599 123 456")
    assert FV.vet_type(values, "Nabeel", NAME) is None
    assert FV.vet_type(values, "n@example.com", EMAIL) is None
    assert FV.vet_type(values, "0599 123 456", PHONE) is None
    assert FV.vet_type(values, "n@example.com", NAME) == FV.WRONG_FIELD
    assert FV.vet_type(values, "Nabeel", PHONE) == FV.WRONG_FIELD
    assert FV.vet_type(values, "0599 123 456", NAME) == FV.WRONG_FIELD


# ── In English ──

def test_an_english_request_fills_what_it_says_and_picks_what_it_names():
    values = _values("Fill https://httpbin.org/forms/post with name Nabeel, size medium and onion")
    assert FV.vet_type(values, "Nabeel", NAME) is None
    assert FV.vet_choose(values, "Medium", checked=False) is None
    assert FV.vet_choose(values, "Onion", checked=False) is None
    assert FV.vet_choose(values, "Bacon", checked=False) == FV.NOT_HIS
    assert FV.vet_type(values, "Please ring the bell", NOTES) == FV.NOT_HIS


def test_pairs_he_writes_are_his_values():
    values = _values("الاسم: نبيل، الهاتف: 0599123456، ملاحظات: اتصل قبل ما توصل")
    assert FV.vet_type(values, "نبيل", NAME) is None
    assert FV.vet_type(values, "0599123456", PHONE) is None
    assert FV.vet_type(values, "اتصل قبل ما توصل", NOTES) is None


# ── A value that looks like his is not his ──

@pytest.mark.parametrize("said, typed, field", [
    ("الاسم نبيل", "Nabeel", NAME), ("name Nabeel", "Nabeel Smith", NAME),
    ("phone 0599123456", "059912345", PHONE), ("phone 0599123456", "05991234567", PHONE)])
def test_a_value_that_only_looks_like_his_is_refused(said, typed, field):
    assert FV.vet_type(_values(said), typed, field) == FV.NOT_HIS


def test_an_option_that_only_contains_his_is_refused():
    values = _values("size large")
    assert FV.vet_choose(values, "Large", checked=False) is None
    assert FV.vet_choose(values, "Extra Large", checked=False) == FV.NOT_HIS


def test_an_arabic_word_picks_its_option_in_the_other_script():
    values = _values("بدي ميديوم مع بيكون")
    assert FV.vet_choose(values, "Medium", checked=False) is None
    assert FV.vet_choose(values, "Bacon", checked=False) is None
    assert FV.vet_choose(values, "Mushroom", checked=False) == FV.NOT_HIS


def test_unticking_or_clearing_takes_nothing_of_his():
    values = _values("حطي اسمي")
    assert FV.vet_choose(values, "Bacon", checked=True) is None
    assert FV.vet_type(values, "", NAME) is None


def test_the_models_own_words_are_never_his():
    # The model's «details» never reach his values: only his messages and his name.
    values = FV.his_values(["عبي"], preferred_name="نبيل")
    assert FV.vet_type(values, "لارج", NAME) == FV.NOT_HIS


# ── The question before sending ──

FIELDS = [{"field": "Customer name", "value": "نبيل", "required": True},
          {"field": "Telephone", "value": "", "required": True},
          {"field": "E-mail address", "value": "", "required": False},
          {"field": "Pizza Size", "value": "Large", "required": False}]


@pytest.mark.parametrize("language, required", [("ar", "فاضي وهو مطلوب"), ("en", "empty, and it is required")])
def test_the_question_shows_what_goes_a_field_a_line_and_a_required_one_that_is_empty(language, required):
    with lang.using(language):
        said = FV.summary(FIELDS)
    assert said.split("\n") == ["• Customer name: نبيل", f"• Telephone: {required}", "• Pizza Size: Large"]


def test_a_picked_option_is_said_in_his_language_and_what_he_typed_as_he_gave_it():
    names = {"Pizza Size": "حجم البيتزا", "Large": "كبير", "Customer name": "الاسم"}
    fields = [{"field": "Customer name", "value": "Large"},
              {"field": "Pizza Size", "value": "Large", "options": ["Large"]}]
    assert FV.summary(fields, names) == "• الاسم: Large\n• حجم البيتزا: كبير"


@pytest.mark.parametrize("language, words", [("ar", "الموجود: Small، Large"), ("en", "it has: Small, Large")])
def test_a_choice_with_no_option_of_his_is_asked_with_its_options(language, words):
    with lang.using(language):
        assert words in FV.asked([{"field": "Size", "why": FV.NOT_HIS, "options": ["Small", "Large"]}])


@pytest.mark.parametrize("language, words", [("ar", "ما كتبت"), ("en", "I didn't write")])
def test_what_she_would_have_invented_is_asked_in_his_language(language, words):
    with lang.using(language):
        said = FV.asked([{"field": "Telephone", "why": FV.NOT_HIS}, {"field": "Customer name", "why": FV.A_CHOICE}])
    assert words in said and "Telephone" in said and "Customer name" in said


def test_a_date_he_said_is_his_and_goes_only_where_a_date_goes():
    values = _values("PickUp Date 2026-12-20, phone 0599123456")
    day = {"label": "PickUp Date", "name": "pickupdate", "type": "date", "choices": []}
    assert FV.vet_type(values, "2026-12-20", day) is None
    assert FV.vet_type(values, "20/12/2026", day) is None              # the same day, written his other way
    assert FV.vet_type(values, "2026-12-21", day) == FV.NOT_HIS
    assert FV.vet_type(values, "0599123456", day) == FV.WRONG_FIELD     # a phone is not a day
    assert FV.vet_type(values, "2026-12-20", PHONE) == FV.WRONG_FIELD   # nor a day a phone
    assert FV.vet_type(values, "2026-12-20", NAME) == FV.WRONG_FIELD
    assert not any(v["kind"] == FV.PHONE and "2026" in v["text"] for v in values)


def test_a_day_that_could_be_either_way_is_both_and_no_day_is_none():
    assert FV.day_of("2026-12-20") == "2026-12-20" and FV.day_of("05/06/2026") is None
    assert FV.vet_type(_values("on 05/06/2026"), "2026-06-05", {"type": "date", "name": "d"}) is None
    assert FV.vet_type(_values("on 05/06/2026"), "2026-05-06", {"type": "date", "name": "d"}) is None
    assert FV.day_of("2026-13-40") is None


# ── Booking forms (owner's report, Dec 2026): a time, a choice of two words, a number ──

TIME = {"label": "Time", "name": "slot", "type": "time", "choices": []}


@pytest.mark.parametrize("said, time", [("at 3 pm", "15:00"), ("الساعة 3 العصر", "15:00"), ("3:30 م", "15:30"),
                                        ("الساعة ٩ الصبح", "09:00"), ("at 15:00", "15:00"),
                                        ("الساعة 2 الضهر", "14:00"), ("الساعة 12 بالليل", "00:00"),
                                        ("الساعة 1 بالليل", "01:00")])
def test_a_time_he_said_is_his_in_both_languages(said, time):
    values = _values(said)
    assert FV.vet_type(values, time, TIME) is None
    assert FV.vet_type(values, "11:00", TIME) == FV.NOT_HIS


def test_an_hour_without_its_half_of_the_day_is_both_and_written_only_when_sure():
    assert FV.vet_type(_values("الساعة 3"), "03:00", TIME) is None
    assert FV.vet_type(_values("الساعة 3"), "15:00", TIME) is None
    assert FV.time_of("3 pm") == "15:00" and FV.time_of("الساعة 3") is None and FV.time_of("3") is None


def test_a_number_alone_is_no_time_and_a_phone_no_number_of_his():
    values = _values("for 3 people, phone 0599 123 456")
    assert FV.vet_type(values, "03:00", TIME) == FV.NOT_HIS
    assert FV.vet_choose(values, "3", checked=False) is None
    assert FV.vet_choose(values, "123", checked=False) == FV.NOT_HIS
    assert FV.vet_type(values, "3", NAME) == FV.WRONG_FIELD


@pytest.mark.parametrize("said", ["morning please", "بدي الجلسة الصباحية"])
def test_the_words_that_set_an_option_apart_pick_it_and_no_other(said):
    options = ["Morning session", "Evening session"] if "morning" in said else ["جلسة صباحية", "جلسة مسائية"]
    values = _values(said)
    assert FV.vet_choose(values, options[0], checked=False, options=options) is None
    assert FV.vet_choose(values, options[1], checked=False, options=options) == FV.NOT_HIS


def test_words_that_set_two_options_apart_pick_neither():
    options = ["Morning yoga", "Evening yoga", "Morning pilates"]
    values = _values("morning")
    assert FV.vet_choose(values, "Morning yoga", checked=False, options=options) == FV.NOT_HIS
    assert FV.vet_choose(_values("morning pilates"), "Morning pilates", checked=False, options=options) is None
    assert FV.vet_choose(values, "Morning yoga", checked=False) == FV.NOT_HIS


def test_a_time_slot_is_his_by_its_time_and_no_other_slot_is():
    options = ["2:00 PM", "3:00 PM"]
    values = _values("at 3 pm")
    assert FV.vet_choose(values, "3:00 PM", checked=False, options=options) is None
    assert FV.vet_choose(values, "2:00 PM", checked=False, options=options) == FV.NOT_HIS


@pytest.mark.parametrize("said", ["yes book it", "agree", "وافق واحجز"])
def test_a_box_to_agree_to_terms_stays_his_unless_he_says_those_words(said):
    label = "I agree to the terms and conditions"
    assert FV.vet_choose(_values(said), label, checked=False, options=[label]) == FV.NOT_HIS
    assert FV.vet_choose(_values("I agree to the terms and conditions"), label, checked=False) is None
