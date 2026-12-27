"""A choice said in another language than the form's, and the form's words in his (`brain/fill_meaning.py`).

27 Dec 2026, httpbin's pizza form: «حجم وسط، مع فطر» were refused as never given, he was told so, and
his yes sent the order without them. An option is taken when the model finds it in his own words
and the code finds those words in his message; never one he did not say, or said he does not want.
"""
from __future__ import annotations

import json
from types import SimpleNamespace as NS

import pytest
from test_browser_fill import _level, world  # noqa: F401
from test_browser_fill_fast import _fill, _page, fast  # noqa: F401
from brain_fakes import brain_db  # noqa: F401

from app.brain import background, fill_meaning, form_map, lang
from app.brain import fill_values as FV
from app.features import browser_said

SIZE = {"key": "size", "label": "Pizza Size", "options": ["Small", "Medium", "Large"], "multiple": False}
TOPPING = {"key": "topping", "label": "Pizza Toppings", "options": ["Bacon", "Extra Cheese", "Onion", "Mushroom"],
           "multiple": True}
SAID = ["عبّي الطلب: الاسم أحمد تجربة، التلفون 01000000000، حجم وسط، مع فطر. ولا تبعتي قبل ما تسأليني"]


def _models(monkeypatch, **answers):
    """The model's words for each call (``fill_meaning``: its picks, ``fill_names``: a table)."""
    def call(what, messages, **kw):
        if what == "fill_names":
            said = {"names": [answers[what].get(w, w) for w in json.loads(messages[1]["content"])]}
        elif what in answers:
            said = {"picked": [dict(zip(("field", "option", "quote"), p)) for p in answers[what]]}
        else:
            raise RuntimeError(f"no model in tests ({what})")
        return NS(choices=[NS(message=NS(content=json.dumps(said, ensure_ascii=False)))])
    monkeypatch.setattr(background, "call", call)


def _meant(monkeypatch, picks, said=SAID, fields=(SIZE, TOPPING)):
    _models(monkeypatch, fill_meaning=picks)
    return fill_meaning.meant(list(fields), list(said), "userA")


def test_his_arabic_words_pick_the_english_options(monkeypatch):
    assert _meant(monkeypatch, [("size", "Medium", "وسط"), ("topping", "Mushroom", "فطر")]) == {
        "size": {"Medium": "وسط"}, "topping": {"Mushroom": "فطر"}}


def test_his_english_words_pick_arabic_options(monkeypatch):
    field = {"key": "s", "label": "الحجم", "options": ["صغير", "كبير"], "multiple": False}
    assert _meant(monkeypatch, [("s", "كبير", "large")], ["size large please"], [field]) == {"s": {"كبير": "large"}}


@pytest.mark.parametrize("picks, said", [
    ([("size", "Large", "كبير")], SAID),                                     # words he never said
    ([("size", "Huge", "وسط")], SAID),                                       # no option of the field
    ([("size", "Medium", "حجم وسط مع فطر ولا تبعتي")], SAID),                 # a sentence names nothing
    ([("topping", "Mushroom", "مع")], SAID),                                 # a filler
    ([("topping", "Onion", "بصل")], ["حجم وسط بدون بصل"]),                   # what he does not want
    ([("topping", "Onion", "بصل")], ["مع فطر، ولا بدي بصل"]),
    ([("topping", "Onion", "onions")], ["mushrooms, no onions"]),
    ([("topping", "Onion", "بصل")], ["مع بصل", "لا خلص بلا بصل"]),           # he changed his mind
    ([("size", "Medium", "Large")], ["size Large"]),                         # it names another option
    ([("size", "Medium", "وسط"), ("size", "Large", "كبير")], ["وسط أو كبير"]),  # one of a kind, two said
    ([("topping", "Bacon", "فطر"), ("topping", "Mushroom", "فطر")], SAID)])   # one word, two options
def test_an_option_not_surely_his_is_never_taken(monkeypatch, picks, said):
    assert _meant(monkeypatch, picks, said) == {}


def test_a_word_joined_with_and_is_his_word(monkeypatch):
    assert _meant(monkeypatch, [("topping", "Onion", "بصل"), ("topping", "Mushroom", "فطر")], ["مع فطر وبصل"]) == {
        "topping": {"Onion": "بصل", "Mushroom": "فطر"}}


def test_a_box_to_agree_to_is_never_ticked_by_meaning(monkeypatch):
    box = {"key": "t", "label": "I agree to the terms", "options": ["I agree to the terms"], "multiple": True}
    assert _meant(monkeypatch, [("t", "I agree to the terms", "موافق")], ["موافق"], [box]) == {}


def test_a_model_that_cannot_be_read_takes_nothing(monkeypatch):
    monkeypatch.setattr(background, "call", lambda *a, **k: NS(choices=[NS(message=NS(content="no"))]))
    assert fill_meaning.meant([SIZE], SAID, "u") == {} and fill_meaning.names(["Pizza Size"], "u") == {}


def test_the_table_takes_what_his_words_mean_and_still_asks_for_the_rest():
    fields = [{**SIZE, "kind": "radio", "values": ["s", "m", "l"]},
              {**TOPPING, "kind": "checkbox", "values": ["b", "c", "o", "m"]}]
    rows = [{"field": "size", "value": "Medium"}, {"field": "topping", "value": "Mushroom"},
            {"field": "topping", "value": "Olives"}]
    first = form_map.checked(fields, rows, FV.his_values(SAID))
    assert first["ops"] == [] and [f["key"] for f in first["unsaid"]] == ["size", "topping"]
    out = form_map.checked(fields, rows, FV.his_values(SAID), {"size": {"Medium": "وسط"}, "topping": {"Mushroom": "فطر"}})
    assert [(o["key"], o["values"]) for o in out["ops"]] == [("size", ["m"]), ("topping", ["m"])]
    assert [r["field"] for r in out["refused"]] == ["Pizza Toppings"]          # the olives it has not


def test_the_pizza_he_ordered_in_arabic_is_filled_whole_and_asked_in_his_language(fast, monkeypatch):  # noqa: F811
    _level("submit")
    _models(monkeypatch, fill_meaning=[("size", "Medium", "وسط"), ("topping", "Mushroom", "فطر")],
            fill_names={"Customer name": "الاسم", "Pizza Size": "حجم البيتزا", "Medium": "وسط",
                        "Pizza Toppings": "الإضافات", "Mushroom": "فطر"})
    fast.pages = [_page("httpbin.html")]
    fast.table = [{"field": "custname", "value": "أحمد تجربة"}, {"field": "size", "value": "Medium"},
                  {"field": "topping", "value": "Mushroom"}]
    fast.filled = [{"field": "Customer name", "value": "أحمد تجربة"}, {"field": "E-mail address", "value": ""},
                   {"field": "Pizza Size", "value": "Medium", "options": ["Medium"]},
                   {"field": "Pizza Toppings", "value": "Mushroom", "options": ["Mushroom"]}]
    asked = _fill("ar", SAID[0])
    assert [s.get("labels") for s in fast.sets] == [None, ["Medium"], ["Mushroom"]]
    assert asked["summary"].split("\n")[1:] == [
        "هاد اللي رح ينبعت:", "• الاسم: أحمد تجربة", "• حجم البيتزا: وسط", "• الإضافات: فطر", "أبعته؟ (اه/لأ)"]


def test_only_words_of_the_other_script_are_asked_and_a_number_is_never_changed(monkeypatch):
    _models(monkeypatch, fill_names={"2 people": "3 أشخاص", "Size": "الحجم", "City": "x" * 90})
    with lang.using("ar"):
        assert fill_meaning.names(["2 people", "Size", "الاسم", "City", "12:00"], "u") == {"Size": "الحجم"}


def test_a_field_he_names_as_she_showed_it_is_the_pages_field():
    gate = NS(names={"Pizza Size": "حجم البيتزا", "Email": "الإيميل"}, refused=[])
    assert browser_said.page_name(gate, "الإيميل") == "Email" and browser_said.page_name(gate, "المدينة") == "المدينة"


def test_a_field_refused_then_filled_is_not_asked_for_again():
    gate = NS(names={}, refused=[{"field": "Pizza Size", "why": FV.NOT_HIS}, {"field": "Phone", "why": FV.NOT_HIS}])
    with lang.using("en"):
        said = browser_said.asked_of_him(gate, [{"field": "Pizza Size", "value": "Medium"}], "u")
    assert "Phone" in said and "Pizza Size" not in said


def test_a_change_is_read_in_its_own_words_never_in_what_he_asked_before():
    # «حجم وسط» then «خلي الحجم كبير»: the older word was taken, and she said it was changed.
    said = [SAID[0], "خلي الحجم كبير"]
    assert fill_meaning.of_change("كبير", said) == ["كبير"]
    assert fill_meaning.of_change("Large", said) == fill_meaning.of_change("وسط", said) == ["خلي الحجم كبير"]


def test_a_box_added_by_a_change_is_shown_beside_the_ones_ticked():
    from app.features.browser_ask import _now_said
    filled = [{"field": "Toppings", "value": "Mushroom", "options": ["Mushroom"]}]
    assert _now_said(filled, "Toppings", {"kind": "checkbox", "values": ["o"], "labels": ["Onion"]}) == (
        "Mushroom, Onion", ["Mushroom", "Onion"])
    assert _now_said(filled, "Toppings", {"kind": "radio", "values": ["o"], "labels": ["Onion"]}) == ("Onion", ["Onion"])
