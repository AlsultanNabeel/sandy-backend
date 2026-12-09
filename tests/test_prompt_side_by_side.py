"""The chat prompt's blocks are read side by side and put where they always stood; the first
one that fails leaves it and the blocks after it out, as when they ran one after another."""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import entries, items
from app.brain import context
from app.utils.user_profiles import active_user_profile_context


def test_the_blocks_keep_their_order(brain_db, monkeypatch):  # noqa: F811
    for name in ("skills_block", "profile_block"):
        monkeypatch.setattr(context, name, lambda _uid, n=name: f"<{n}>")
    monkeypatch.setattr("app.features.rules_store.rules_block", lambda _uid: "<rules>")
    monkeypatch.setattr(context, "facts_block", lambda: "<facts>")
    with active_user_profile_context(A):
        items.add("tasks", "اشتري خبز")
        system = "\n\n".join(context.build_system("userA", "شو عندي اليوم يا ساندي", []))
    order = [system.index(m) for m in ("<skills_block>", "<rules>", "<profile_block>", "<facts>",
                                       "اشتري خبز", "الآن")]
    assert order == sorted(order)


def test_a_failing_block_leaves_it_and_the_rest_out(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(context, "profile_block", lambda _uid: "<profile>")

    def broken():
        raise RuntimeError("facts unreadable")
    monkeypatch.setattr(context, "facts_block", broken)
    with active_user_profile_context(A):
        items.add("tasks", "اشتري خبز")
        system = "\n\n".join(context.build_system("userA", "شو عندي اليوم يا ساندي", []))
    assert "<profile>" in system and "اشتري خبز" not in system
    assert "الآن" in system  # the clock and the language are not memory: they always come


def test_what_his_tasks_found_failing_still_fails_the_turn(brain_db, monkeypatch):  # noqa: F811
    def broken(*_a, **_k):
        raise RuntimeError("results unreadable")
    monkeypatch.setattr(context, "untold_results", broken)
    with active_user_profile_context(A), pytest.raises(RuntimeError):
        "\n\n".join(context.build_system("userA", "مرحبا", []))


def test_each_block_reads_in_the_turns_tenant(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(entries, "embed_text", lambda text: None)
    with active_user_profile_context(A):
        entries.add("fact", "بحب القهوة السادة", {})
        items.add("tasks", "اتصل بالبنك")
        system = "\n\n".join(context.build_system("userA", "مرحبا", []))
    assert "القهوة السادة" in system and "اتصل بالبنك" in system

