"""What stops the browser on a page whatever it was asked (`brain/browser_guard.py`): a password
field, a card field, a captcha or a payment page. Read from what the page holds (its fields,
frames and address), the same for the live browser and a page read by a plain request; each
told in his language."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from app.brain import browser_guard as G
from app.brain import lang


def _snap(fields=(), frames=(), marks=(), url="https://app.example.com/apply"):
    return {"url": url, "fields": list(fields), "frames": list(frames), "marks": list(marks)}


def test_a_plain_form_is_allowed():
    assert G.forbidden(_snap([{"type": "text", "name": "full_name", "label": "Name"},
                              {"type": "email", "name": "email"}, {"type": "tel", "name": "phone"}])) is None


def test_a_password_field_stops_it():
    assert G.forbidden(_snap([{"type": "password", "name": "pw"}])) == "password"


@pytest.mark.parametrize("field", [
    {"type": "text", "autocomplete": "cc-number"}, {"type": "text", "autocomplete": "cc-exp"},
    {"type": "text", "name": "cardNumber"}, {"type": "tel", "id": "card_number"},
    {"type": "text", "name": "cvv"}, {"type": "text", "placeholder": "CVC"},
    {"type": "text", "label": "رقم البطاقة"}, {"type": "text", "label": "Card number"}])
def test_a_card_field_stops_it(field):
    assert G.forbidden(_snap([field])) == "card"


@pytest.mark.parametrize("frame, mark", [
    ("https://www.google.com/recaptcha/api2/anchor?k=x", None),
    ("https://newassets.hcaptcha.com/captcha/v1/x", None),
    ("https://challenges.cloudflare.com/cdn-cgi/challenge-platform/x", None),
    (None, "g-recaptcha"), (None, "cf-turnstile"), (None, "h-captcha")])
def test_a_captcha_stops_it(frame, mark):
    assert G.forbidden(_snap(frames=[frame] if frame else [], marks=[mark] if mark else [])) == "captcha"


@pytest.mark.parametrize("url", ["https://www.paypal.com/x", "https://checkout.stripe.com/c/pay/x",
                                 "https://pay.google.com/x"])
def test_a_payment_companys_page_stops_it(url):
    assert G.forbidden(_snap(url=url)) == "payment"


CHECKOUTS = ["https://shop.example.com/checkout", "https://shop.example.com/cart/checkout/",
             "https://shop.example.com/payment?step=2", "https://shop.example.com/billing"]


@pytest.mark.parametrize("url", CHECKOUTS)
def test_a_checkout_that_only_asks_his_details_is_filled(url):
    """Where the fill is sent for his delivery details, on a shop that takes cash or a transfer."""
    assert G.forbidden(_snap([{"type": "text", "name": "address", "label": "Address"}], url=url)) is None


@pytest.mark.parametrize("url", CHECKOUTS)
@pytest.mark.parametrize("frame", ["https://js.stripe.com/v3/elements-inner-card.html", "https://accept.paymob.com/x",
                                   "https://www.paypal.com/smart/buttons", "https://atfawry.fawrystaging.com/x"])
def test_a_checkout_with_a_payment_companys_frame_stops_it(url, frame):
    assert G.forbidden(_snap(frames=[frame], url=url)) == "payment"


@pytest.mark.parametrize("url", CHECKOUTS)
def test_a_checkout_showing_a_saved_card_stops_it(url):
    assert G.forbidden({**_snap(url=url), "saved": True}) == "payment"


@pytest.mark.parametrize("text, saved", [
    ("Pay with Visa •••• 4242", True), ("Mastercard **** **** **** 5555", True), ("Card ending in 1881", True),
    ("الدفع ببطاقة تنتهي بـ 4242", True), ("Order 10042, total 4242 EGP", False), ("Cash on delivery", False)])
def test_a_saved_card_is_known_from_the_pages_words(text, saved):
    assert G.of_html(f"<p>{text}</p>", "https://shop.example.com/checkout")["saved"] is saved


def test_a_saved_card_is_not_read_off_another_page():
    """Only a checkout's: a saved card on his account page is no payment about to be made."""
    assert G.forbidden({**_snap(url="https://shop.example.com/account"), "saved": True}) is None


def test_a_word_inside_another_is_no_payment_page():
    assert G.forbidden(_snap(url="https://example.com/paycheck-calculator")) is None


def test_a_page_read_by_a_plain_request_is_judged_the_same():
    html = ("<form><input name='user'><input type='password' name='pass'></form>"
            "<div class='g-recaptcha'></div>")
    snap = G.of_html(html, "https://app.example.com/login")
    assert snap["fields"][1]["type"] == "password" and "g-recaptcha" in snap["marks"]
    assert G.forbidden(snap) == "password"


@pytest.mark.parametrize("why", ["password", "card", "captcha", "payment"])
@pytest.mark.parametrize("language", ["ar", "en"])
def test_each_stop_is_told_in_his_language(why, language):
    with lang.using(language):
        said = G.told(why, "app.example.com")
    assert said and "app.example.com" in said and (lang.of(said) == language)


def test_the_snapshot_script_reads_fields_frames_and_marks():
    for word in ("input", "iframe", "autocomplete", "location.href"):
        assert word in G.SNAPSHOT_JS


# ── A password field stops the page only while it shows; one is never typed in ──

def test_a_hidden_password_field_does_not_stop_the_page():
    """A header's closed «Sign in» box over a contact form: the form is not a sign-in page."""
    assert G.forbidden(_snap([{"type": "text", "name": "full_name"},
                              {"type": "password", "name": "pw", "shown": False}])) is None


def test_a_password_field_that_shows_stops_it():
    assert G.forbidden(_snap([{"type": "password", "name": "pw", "shown": True}])) == "password"


def test_markup_alone_counts_every_password_field():
    """A page read by a plain request cannot tell what shows: its sign-in page is still known."""
    snap = G.of_html("<form><input name='user'><input type='password' style='display:none'></form>",
                     "https://app.example.com/login")
    assert "shown" not in snap["fields"][1] and G.forbidden(snap) == "password"


@pytest.mark.parametrize("field, why", [
    ({"type": "password"}, "password"), ({"type": "text", "autocomplete": "current-password"}, "password"),
    ({"type": "text", "autocomplete": "new-password"}, "password"), ({"type": "text", "autocomplete": "cc-number"}, "card"),
    ({"type": "tel", "name": "card_number"}, "card"), ({"type": "text", "label": "CVV"}, "card"),
    ({"type": "text", "name": "full_name", "label": "Name"}, None), ({"type": "email", "name": "email"}, None)])
def test_a_field_that_takes_a_secret_is_known(field, why):
    assert G.secret(field) == why


_RUN_SNAPSHOT = """
const field = (type, display, rects) => ({getAttribute: (k) => (k === "type" ? type : null), tagName: "INPUT",
  name: type, id: "", labels: [], _display: display, getClientRects: () => ({length: rects})});
const els = [field("text", "block", 1), field("password", "none", 0), field("password", "block", 1)];
global.getComputedStyle = (el) => ({display: el._display, visibility: "visible"});
global.location = {href: "https://app.example.com/contact"};
global.document = {querySelectorAll: (q) => (q.startsWith("input") ? els : []),
                   body: {innerText: "Pay with Visa \u2022\u2022\u2022\u2022 4242"}};
console.log(%s);
"""


@pytest.mark.skipif(not shutil.which("node"), reason="no node to run the page's script")
def test_the_snapshot_says_which_fields_show():
    out = subprocess.run(["node", "-e", _RUN_SNAPSHOT % G.SNAPSHOT_JS], capture_output=True, text=True, check=True)
    snap = json.loads(out.stdout)
    assert [(f["type"], f["shown"]) for f in snap["fields"]] == [("text", True), ("password", False), ("password", True)]
    assert snap["saved"] is True
