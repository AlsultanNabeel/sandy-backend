"""Every tool he may hear of is said in people's words, in Arabic and English alike: a skill's
question, its summary and the Skills screen never show a raw tool name («أداة table_query»)."""
from __future__ import annotations

import re

import pytest

from app.brain import lang, tools
from app.brain import tools_skills as SK

_RAW = re.compile(r"\b[a-z]+_[a-z_]+\b")


@pytest.mark.parametrize("language", [lang.AR, lang.EN])
def test_every_tool_has_a_human_name_in_both_languages(language):
    for name in tools.HANDLERS:
        assert f"tool_said_{name}" in lang.PHRASES, name
        with lang.using(language):
            said = SK.tool_said(name)
        assert said and not _RAW.search(said), (name, said)


@pytest.mark.parametrize("language", [lang.AR, lang.EN])
def test_a_tool_she_does_not_know_is_never_said_by_its_raw_name(language):
    with lang.using(language):
        said = SK.tool_said("send_wire_transfer")
    assert "send_wire_transfer" not in said and not _RAW.search(said)


@pytest.mark.parametrize("language", [lang.AR, lang.EN])
def test_a_skill_question_that_reads_a_table_names_his_tables_not_the_tool(language):
    with lang.using(language):
        line = SK._uses(["recall", "table_query", "weather"])
    assert "table_query" not in line
    assert lang.PHRASES["tool_said_table_query"][language] in line
