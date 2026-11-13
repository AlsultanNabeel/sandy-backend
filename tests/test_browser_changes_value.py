"""A click that sets a value with no typing (a checkbox, a radio, a dropdown option) counts as
writing, so the gate seals the site to her values (`browser_job._changes_value`)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.features.browser_job import _changes_value


def _node(tag, **attrs):
    return SimpleNamespace(tag_name=tag, attributes=attrs)


@pytest.mark.parametrize("node, writes", [
    (_node("input", type="checkbox"), True),
    (_node("input", type="radio"), True),
    (_node("select"), True),
    (_node("option"), True),
    (_node("input", type="text"), False),
    (_node("button"), False),
    (_node("a", href="/next"), False),
    (_node("div"), False),
])
def test_only_a_value_changing_click_counts_as_writing(node, writes):
    assert _changes_value(node) is writes
