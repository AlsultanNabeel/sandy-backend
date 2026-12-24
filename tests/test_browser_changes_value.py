"""A click that sets a value with nothing typed (a checkbox, a radio, a choice of a list) counts as
writing, so the gate seals the page to her values (`browser_page._changes_value`), whether the agent
clicks it by its index or by its place."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
from test_browser_point import _cdp, _tools


@pytest.mark.parametrize("tag, attrs, writes", [
    ("input", {"type": "checkbox"}, True), ("input", {"type": "radio"}, True), ("select", {}, True),
    ("option", {}, True), ("label", {"for": "yes"}, True), ("div", {"role": "radio"}, True),
    ("li", {"role": "option"}, True), ("button", {"role": "switch"}, True),
    ("input", {"type": "text"}, False), ("button", {}, False), ("a", {"href": "/next"}, False), ("div", {}, False)])
@pytest.mark.parametrize("by_place", [False, True], ids=["by index", "by place"])
def test_only_a_click_that_sets_a_value_counts_as_writing(monkeypatch, tag, attrs, writes, by_place):
    from browser_use.browser.events import ClickCoordinateEvent, ClickElementEvent
    client = _cdp(sends="")
    client.answers["DOM.describeNode"] = {"node": {"backendNodeId": 7, "nodeName": tag.upper(),
                                                   "attributes": [part for pair in attrs.items() for part in pair]}}
    fill = _tools(monkeypatch, client)
    if by_place:
        fill.run(click={"coordinate_x": 10, "coordinate_y": 10})
        fill.handlers[ClickCoordinateEvent](NS())
    else:
        fill.handlers[ClickElementEvent](NS(node=NS(target_id="t1", backend_node_id=7, tag_name=tag, attributes=attrs)))
    assert fill.gate.wrote is writes
