"""The robot and the server derive her id from the pairing code the same way.

If they disagree the robot connects under another id, and the symptom is "she is
offline" with no error anywhere.
"""
from __future__ import annotations

import re
from pathlib import Path

from app.features.node_store import code_to_node_id

_IDENTITY = Path(__file__).resolve().parent.parent / "firmware/brain-core/main/sandy_identity.c"


def test_the_brain_derives_the_node_id_like_the_server():
    """Lowercase, alphanumerics only, from the pairing code."""
    src = _IDENTITY.read_text(encoding="utf-8")
    assert re.search(r"c\s*-\s*'A'\s*\+\s*'a'", src), (
        "the brain no longer lowercases the pairing code")
    assert re.search(r"c >= 'a' && c <= 'z'\) \|\| \(c >= '0' && c <= '9'", src), (
        "the brain no longer strips the pairing code to alphanumerics")
    assert code_to_node_id("SANDY-84 21") == "sandy8421"
