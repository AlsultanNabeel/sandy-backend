"""The fast path of a fill (`brain/form_map.py`): the code reads a form's fields once (key, label,
kind, options, required) from the page as the browser drew it; the model's table of which of his
values goes where is checked by the code (every value his, every choice one of that field's own
options and his, a required field left empty asked); a form in steps, with controls of its own or
several forms goes to the agent. Saved forms: httpbin's, an Arabic one, an English one, one with
required fields he did not give, one in steps, and one whose choice shows a field."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app.brain import fill_values, form_map

FORMS = Path(__file__).parent / "fixtures" / "forms"


def _read(name):
    return form_map.read((FORMS / name).read_text(encoding="utf-8"))


def _his(*said, name=""):
    return fill_values.his_values(list(said), name)


def test_httpbins_form_is_read_once_with_every_field():
    form = _read("httpbin.html")
    assert form["form"] == 0 and form["hard"] == ""
    by = {f["key"]: f for f in form["fields"]}
    assert list(by) == ["custname", "custtel", "custemail", "size", "topping", "delivery", "comments"]
    assert by["custname"]["label"] == "Customer name" and by["custtel"]["kind"] == "tel"
    assert by["size"]["kind"] == "radio" and by["size"]["label"] == "Pizza Size"
    assert by["size"]["options"] == ["Small", "Medium", "Large"] and not by["size"]["multiple"]
    assert by["topping"]["multiple"] and "Extra Cheese" in by["topping"]["options"]
    assert by["comments"]["kind"] == "textarea" and by["delivery"]["kind"] == "time"
    assert form_map.button_label((FORMS / "httpbin.html").read_text(), 0) == "Submit order"


def test_an_arabic_form_is_read_with_its_own_labels_and_options():
    form = _read("form_ar.html")
    by = {f["key"]: f for f in form["fields"]}
    assert form["hard"] == "" and "token" not in by
    assert by["fullname"]["label"] == "الاسم الكامل" and by["fullname"]["required"]
    assert by["city"]["options"] == ["القاهرة", "الجيزة", "الإسكندرية"] and by["city"]["values"][0] == "cairo"
    assert by["shift"]["options"] == ["صباحي", "مسائي"] and by["shift"]["label"] == "الدوام"


def test_an_english_form_beside_an_empty_one_is_the_one_read():
    form = _read("form_en.html")
    assert form["form"] == 0 and form["hard"] == ""
    assert [f["key"] for f in form["fields"]] == ["first_name", "email", "role", "news"]


@pytest.mark.parametrize("name, why", [("form_steps.html", "own_controls")])
def test_a_form_in_steps_or_of_its_own_controls_goes_to_the_agent(name, why):
    assert _read(name)["hard"] == why


def test_a_form_whose_only_way_on_is_next_goes_to_the_agent():
    page = (FORMS / "form_steps.html").read_text().replace(
        '<div role="combobox" aria-label="Country" tabindex="0">Pick a country</div>', "")
    assert form_map.read(page)["hard"] == "steps"


def test_no_form_or_two_forms_go_to_the_agent():
    assert form_map.read("<p>nothing</p>")["hard"] == "none"
    two = "<form><input name=a><button>Go</button></form><form><input name=b><button>Go</button></form>"
    assert form_map.read(two)["hard"] == "several"


def test_a_field_the_browser_does_not_show_is_not_read_until_it_shows():
    page = (FORMS / "form_reveals.html").read_text()
    before = form_map.read(page)["fields"]
    after = form_map.read(page.replace(' data-sandy-hidden="1"', ""))["fields"]
    assert "other_topic" not in [f["key"] for f in before]
    assert [f["key"] for f in form_map.new_fields(before, after)] == ["other_topic"]


@pytest.mark.parametrize("said, name", [("عبّيلي النموذج، الاسم نبيل، حجم Large مع Bacon و Onion، "
                                         "الإيميل n@example.com", ""),
                                        ("fill it: name Nabeel, size large, toppings bacon and onion, "
                                         "email n@example.com", "")])
def test_his_values_go_where_the_table_says_and_choices_are_the_fields_own(said, name):
    fields = _read("httpbin.html")["fields"]
    rows = [{"field": "custname", "value": "نبيل" if "نبيل" in said else "Nabeel"},
            {"field": "custemail", "value": "n@example.com"},
            {"field": "size", "value": "Large"}, {"field": "topping", "value": "Bacon"},
            {"field": "topping", "value": "Onion"}]
    out = form_map.checked(fields, rows, _his(said))
    ops = {o["key"]: o for o in out["ops"]}
    assert out["refused"] == [] and out["missing"] == []
    assert ops["size"]["values"] == ["large"] and ops["topping"]["values"] == ["bacon", "onion"]
    assert ops["custemail"]["text"] == "n@example.com"


@pytest.mark.parametrize("language_said", ["عبّيلي النموذج، الاسم نبيل", "fill the form, name Nabeel"])
def test_a_value_he_never_gave_is_refused_and_never_typed(language_said):
    # 12 Nov's form: a telephone he never gave; 4 Nov: «123-456-7890».
    fields = _read("httpbin.html")["fields"]
    out = form_map.checked(fields, [{"field": "custtel", "value": "123-456-7890"},
                                    {"field": "custemail", "value": "nabeel@example.com"}], _his(language_said))
    assert out["ops"] == [] and {r["field"] for r in out["refused"]} == {"Telephone", "E-mail address"}


def test_a_choice_that_is_no_option_of_its_field_is_refused():
    fields = _read("httpbin.html")["fields"]
    out = form_map.checked(fields, [{"field": "size", "value": "Huge"}], _his("size huge"))
    assert out["ops"] == [] and out["refused"] == [
        {"field": "Pizza Size", "why": fill_values.NOT_HIS, "options": ["Small", "Medium", "Large"]}]


def test_a_choice_named_in_the_other_script_is_his_option():
    fields = _read("httpbin.html")["fields"]
    out = form_map.checked(fields, [{"field": "size", "value": "Large"}], _his("الحجم لارج"))
    assert out["ops"] == [{"key": "size", "kind": "radio", "values": ["large"], "labels": ["Large"]}]


def test_an_arabic_forms_option_is_picked_by_its_value():
    fields = _read("form_ar.html")["fields"]
    out = form_map.checked(fields, [{"field": "fullname", "value": "نبيل السلطان"},
                                    {"field": "city", "value": "الجيزة"}, {"field": "shift", "value": "مسائي"}],
                           _his("الاسم: نبيل السلطان، المدينة الجيزة، الدوام مسائي"))
    ops = {o["key"]: o for o in out["ops"]}
    assert ops["city"]["values"] == ["giza"] and ops["shift"]["values"] == ["pm"]
    assert ops["fullname"]["text"] == "نبيل السلطان" and out["missing"] == []


@pytest.mark.parametrize("said", ["احجزلي، الاسم نبيل", "book it, name Nabeel"])
def test_required_fields_he_did_not_give_are_named_together(said):
    fields = _read("form_missing.html")["fields"]
    name = "نبيل" if "نبيل" in said else "Nabeel"
    out = form_map.checked(fields, [{"field": "name", "value": name}], _his(said))
    assert out["missing"] == ["Email", "Phone"] and [o["key"] for o in out["ops"]] == ["name"]


def test_his_profile_name_is_his_value():
    fields = _read("form_en.html")["fields"]
    out = form_map.checked(fields, [{"field": "first_name", "value": "Nabeel"}], _his("apply for me", name="Nabeel"))
    assert [o["key"] for o in out["ops"]] == ["first_name"] and out["missing"] == ["Email"]


def test_a_field_the_table_names_that_the_form_has_not_is_dropped():
    fields = _read("form_en.html")["fields"]
    out = form_map.checked(fields, [{"field": "password", "value": "x"}], _his("x"))
    assert out["ops"] == [] and out["refused"] == []


def test_the_models_table_is_read_between_its_braces():
    assert form_map.table('```json\n{"fill": [{"field": "a", "value": "b"}]}\n```') == [{"field": "a", "value": "b"}]
    assert form_map.table("no table") == []


def test_the_model_is_given_the_fields_alone_never_the_page():
    fields = _read("httpbin.html")["fields"]
    sent = form_map.asked_of_model(fields, "order", ["الاسم نبيل"])
    assert "<form" not in sent[1]["content"] and "custname" in sent[1]["content"] and "values" not in sent[1]["content"]


# ── practice.expandtesting.com/form-validation (real Steel, 7 Dec 2026): two fields share one
# id and «value=>»; the date he said was refused as not his, the date field was called «Contact
# number», and the question asked for «pickupdate» ──

def test_two_fields_with_one_id_each_keep_their_own_label():
    form = _read("expandtesting_validation.html")
    assert form["hard"] == ""
    by = {f["key"]: f for f in form["fields"]}
    assert by["contactnumber"]["label"] == "Contact number" and by["pickupdate"]["label"] == "PickUp Date"
    assert by["pickupdate"]["kind"] == "date" and by["pickupdate"]["required"]


@pytest.mark.parametrize("said, day", [("PickUp Date 2026-12-20", "2026-12-20"),
                                       ("موعد الاستلام 20/12/2026", "2026-12-20"),
                                       ("pickup date: 2026/12/5", "2026-12-05")])
def test_a_date_he_said_fills_the_date_field(said, day):
    fields = _read("expandtesting_validation.html")["fields"]
    out = form_map.checked(fields, [{"field": "pickupdate", "value": said.split()[-1]}],
                           _his(f"fill it: name Nabeel, {said}"))
    assert out["refused"] == [] and out["ops"] == [{"key": "pickupdate", "kind": "date", "text": day}]
    assert "PickUp Date" not in out["missing"] and "pickupdate" not in out["missing"]


def test_a_date_he_never_said_is_refused_and_asked_by_its_label():
    fields = _read("expandtesting_validation.html")["fields"]
    out = form_map.checked(fields, [{"field": "pickupdate", "value": "2026-12-21"}], _his("PickUp Date 2026-12-20"))
    assert out["refused"] == [{"field": "PickUp Date", "why": fill_values.NOT_HIS}]
    assert "PickUp Date" in out["missing"] and "Contact number" in out["missing"]


# ── A booking form (owner's report, Dec 2026): its time, its radios and its boxes were left
# empty. The page hides its own radios and boxes and draws them by their labels, the time came
# as «3 pm» where the field takes 15:00, and an option of two words was never his ──

def test_radios_and_boxes_the_page_draws_by_their_labels_are_read():
    by = {f["key"]: f for f in _read("form_booking.html")["fields"]}
    assert by["session"]["options"] == ["Morning session", "Evening session"] and by["session"]["kind"] == "radio"
    assert by["guests"]["options"] == ["1", "2", "3"] and by["terms"]["required"]
    assert by["slot_time"]["kind"] == "time"
    assert "vip" not in by                      # its label is not shown either: he does not see it


BOOKING_ROWS = [{"field": "slot_time", "value": "3 pm"}, {"field": "session", "value": "Morning session"},
                {"field": "guests", "value": "2"}, {"field": "terms", "value": "I agree to the terms and conditions"}]


@pytest.mark.parametrize("said", ["احجزلي باسم نبيل الساعة 3 العصر، جلسة Morning، عدد الضيوف 2",
                                  "book it for Nabeel at 3 pm, morning session, 2 guests"])
def test_a_booking_fills_its_time_its_choices_and_leaves_the_terms_to_him(said):
    fields = _read("form_booking.html")["fields"]
    out = form_map.checked(fields, BOOKING_ROWS, _his(said))
    ops = {o["key"]: o for o in out["ops"]}
    assert ops["slot_time"]["text"] == "15:00"
    assert ops["session"]["values"] == ["am"] and ops["guests"]["values"] == ["2"]
    assert "terms" not in ops and out["missing"] == ["Full name", "I agree to the terms and conditions"]
    assert {r["field"] for r in out["refused"]} == {"I agree to the terms and conditions"}


def test_the_terms_are_ticked_only_when_he_says_he_agrees_to_them():
    fields = _read("form_booking.html")["fields"]
    out = form_map.checked(fields, BOOKING_ROWS[3:], _his("I agree to the terms and conditions"))
    assert out["ops"] == [{"key": "terms", "kind": "checkbox", "values": ["on"],
                           "labels": ["I agree to the terms and conditions"]}]
    out = form_map.checked(fields, BOOKING_ROWS[3:], _his("yes book it"))
    assert out["ops"] == [] and out["refused"][0]["why"] == fill_values.NOT_HIS


@pytest.mark.parametrize("said, written, time", [("الساعة 3", "15:00", "15:00"), ("at 15:30", "15:30", "15:30"),
                                                  ("3:30 م", "3:30 PM", "15:30")])
def test_a_time_he_said_fills_the_time_field_as_it_takes_it(said, written, time):
    fields = _read("form_booking.html")["fields"]
    out = form_map.checked(fields, [{"field": "slot_time", "value": written}], _his(said))
    assert out["refused"] == [] and out["ops"] == [{"key": "slot_time", "kind": "time", "text": time}]


def test_a_time_never_his_or_not_one_for_sure_is_asked():
    fields = _read("form_booking.html")["fields"]
    for said, written in (("at 3 pm", "16:00"), ("الساعة 3", "الساعة 3"), ("book it", "10:00")):
        out = form_map.checked(fields, [{"field": "slot_time", "value": written}], _his(said))
        assert out["ops"] == [] and out["refused"] == [{"field": "Time", "why": fill_values.NOT_HIS}]
        assert "Time" in out["missing"]


def test_a_choice_he_named_in_words_that_set_it_apart_is_picked_and_no_other():
    fields = _read("form_booking.html")["fields"]
    out = form_map.checked(fields, [{"field": "session", "value": "Evening session"}], _his("morning please"))
    assert out["ops"] == [] and out["refused"][0]["field"] == "Session"


def test_the_model_is_told_the_way_a_time_field_takes_its_time():
    assert "HH:MM" in form_map.asked_of_model(_read("form_booking.html")["fields"], "book", [])[0]["content"]


# A page's own radio (React's) hears a click, never `checked` set: the hidden one is clicked.
_RUN_SET = """
const events = [];
const radio = (value) => ({tagName: "INPUT", value, checked: false,
  click() { this.checked = true; events.push("click:" + value); },
  dispatchEvent(e) { events.push(e.type + ":" + value); }});
const group = [radio("am"), radio("pm")];
const form = {elements: {namedItem: () => group}};
const set = %s;
set.call(form, {key: "session", values: ["pm"]});
console.log(JSON.stringify({events, checked: group.map((o) => o.checked)}));
"""


@pytest.mark.skipif(not shutil.which("node"), reason="no node to run the page's script")
def test_a_radio_the_page_draws_itself_is_ticked_by_a_click():
    out = subprocess.run(["node", "-e", _RUN_SET % form_map.SET_JS], capture_output=True, text=True, check=True)
    ran = json.loads(out.stdout)
    assert ran == {"events": ["click:pm"], "checked": [False, True]}


# ── Values said the way he talks: a name in a sentence, a number as a word, a day in words ──

TABLE = [{"key": "customer", "label": "Full name", "kind": "text", "required": True, "options": []},
         {"key": "people", "label": "Guests", "kind": "number", "required": True, "options": []},
         {"key": "day", "label": "Date", "kind": "date", "required": True, "options": []},
         {"key": "at", "label": "Time", "kind": "time", "required": True, "options": []},
         {"key": "wish", "label": "Special requests", "kind": "textarea", "required": False, "options": []}]


def _table(said, **values):
    out = form_map.checked(TABLE, [{"field": k, "value": v} for k, v in values.items()], _his(said))
    return {o["key"]: o["text"] for o in out["ops"]}, [r["field"] for r in out["refused"]]


def _in(days):
    from datetime import datetime, timedelta

    from app.utils.time import USER_TZ
    return (datetime.now(USER_TZ).date() + timedelta(days=days)).isoformat()


@pytest.mark.parametrize("said, name, people, days", [
    ("احجزيلي طاولة لأربعة بعد بكرا الساعة ٧ المسا باسم عمر خالد ورقمي 0599123456", "عمر خالد", "4", 2),
    ("بدي طاولة لشخصين بكرا الساعة سبعة المسا، اسمي ليلى حسن", "ليلى حسن", "2", 1),
    ("book a table for four in 3 days at 7 pm, my name is Omar Khaled", "Omar Khaled", "4", 3)])
def test_a_booking_said_in_a_sentence_fills_its_name_number_day_and_time(said, name, people, days):
    filled, refused = _table(said, customer=name, people=people, day=_in(days), at="19:00")
    assert refused == [] and filled == {"customer": name, "people": people, "day": _in(days), "at": "19:00"}


def test_a_day_in_his_words_is_written_as_the_field_takes_it():
    assert _table("خليها بعد بكرا", day="بعد بكرا") == ({"day": _in(2)}, [])
    assert _table("خليها بعد بكرا", day=_in(1)) == ({}, ["Date"])          # another day is not his
    assert _table("الساعة 7 المسا", day=_in(0)) == ({}, ["Date"])          # an hour alone names no day


def test_half_past_is_written_with_its_minutes():
    assert _table("الساعة 7 ونص المسا", at="19:30") == ({"at": "19:30"}, [])
    assert _table("الساعة 7 ونص المسا", at="19:00") == ({}, ["Time"])


def test_a_text_of_his_with_a_comma_is_written_whole():
    said = "عبي النموذج واكتبي بالطلبات بدنا كرسي أطفال، وطاولة جنب الشباك"
    text = "بدنا كرسي أطفال، وطاولة جنب الشباك"
    assert _table(said, wish=text) == ({"wish": text}, [])
    assert _table(said, wish="بدنا كرسي أطفال جنب الشباك") == ({}, ["Special requests"])   # not in a row


@pytest.mark.parametrize("name", ["باسم عمر", "عبي النموذج", "عمر ورقمي", "طاولة لأربعة باسم عمر", "خالد عمر"])
def test_words_that_are_no_name_of_his_are_still_refused(name):
    assert _table("عبي النموذج طاولة لأربعة باسم عمر ورقمي 0599123456", customer=name) == ({}, ["Full name"])


def test_a_choice_among_the_words_is_still_no_name():
    values = _his("نبيل أحمد لارج")
    field = {"type": "text", "label": "الاسم", "choices": ["Large", "Small"]}
    assert fill_values.vet_type(values, "نبيل أحمد لارج", field) == fill_values.A_CHOICE
    assert fill_values.vet_type(values, "نبيل أحمد", field) is None


def test_boxes_with_no_title_are_called_by_their_own_words_never_the_pages_code_name():
    page = ("<form><label><input type=checkbox name=veg value=t> بندورة</label>"
            "<label><input type=checkbox name=veg value=c> خيار</label><button>أرسل</button></form>")
    [field] = form_map.read(page)["fields"]
    assert field["key"] == "veg" and field["label"] == "بندورة / خيار"
