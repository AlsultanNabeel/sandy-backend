"""A field that takes a password or a card is never typed in, whatever the value and whether or not
the page showed it when the step began (`browser_guard.secret`, `browser_page._vetted`): the fill
stops as a page showing one would, nothing typed. This is what lets a page with a closed sign-in box
be filled at all (`test_browser_guard`)."""
from __future__ import annotations

import pytest

from test_browser_point import _cdp, _tools

from app.brain import browser_guard


def _field(**kw):
    return {"tag": "input", "type": "text", "label": "", "name": "", "id": "", "autocomplete": "",
            "checked": False, "choices": [], **kw}


@pytest.mark.parametrize("field, why", [
    (_field(type="password", name="pw", label="Password"), browser_guard.PASSWORD),
    (_field(autocomplete="current-password", name="secret"), browser_guard.PASSWORD),
    (_field(name="cardnumber", label="Card number"), browser_guard.CARD)])
def test_a_secret_field_is_never_typed_in_and_the_fill_stops(monkeypatch, field, why):
    # His own words hold the very value: still never typed there.
    t = _tools(monkeypatch, _cdp(sends="", field=field), said=["my password is hunter2 and card 4111"], name="N")
    result = t.run(input={"index": 2, "text": "hunter2"})
    assert t.done == [] and result.is_done and result.success is False and t.gate.refused == []


def test_an_ordinary_field_is_typed_in(monkeypatch):
    t = _tools(monkeypatch, _cdp(sends="", field=_field(name="custname", label="Customer name")),
               said=["fill it, name Nabeel"], name="Nabeel")
    assert t.run(input={"index": 2, "text": "Nabeel"}) == "done by browser-use"
