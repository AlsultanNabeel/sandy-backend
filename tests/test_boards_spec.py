"""A page's description (`board_spec.clean_spec`): the eight pieces in their shapes, anything it does
not know refused at every level with a code and a sentence in both languages, a blank key the
model filled dropped, the limits before any write, bindings kept by ids and shown by names, his
words kept as plain text, and five hundred broken descriptions refused with nothing saved."""
from __future__ import annotations

import copy
import json
import random

import pytest
from board_fixtures import FLAGS, build, load, set_up, specs
from brain_fakes import A, B, brain_db  # noqa: F401

from app import config
from app.blocks import board_spec, board_view, boards, tables, table_fields, tasks
from app.blocks.boards import BoardError
from app.brain import lang
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", FLAGS)
    return brain_db


def _stock():
    set_up(load("01_stock"))


def _clean(raw):
    return board_spec.clean_spec(raw)[0]


def _refused(raw, code=None):
    with pytest.raises(BoardError) as got:
        _clean(raw)
    if code:
        assert got.value.code == code, got.value.code
    for language in ("ar", "en"):
        with lang.using(language):
            assert got.value.message()
    return got.value


def _page(*pieces):
    return {"schema": 1, "title": "صفحة", "pieces": list(pieces)}


def test_each_of_the_eight_pieces_is_accepted_in_its_shape(on):
    with active_user_profile_context(A):
        for name in ("01_stock", "04_task_results", "05_spending", "07_words_only"):
            set_up(load(name))
        kinds = set()
        for name in ("01_stock", "04_task_results", "05_spending", "07_words_only", "08_buttons"):
            spec = _clean(load(name)["spec"])
            kinds |= {p["type"] for p in spec["pieces"]}
        set_up(load("03_freelancer"))
        kinds |= {p["type"] for p in _clean(load("03_freelancer")["spec"])["pieces"]}
    assert kinds == set(boards.PIECES)


def test_an_unknown_piece_is_refused_naming_the_known_ones(on):
    with active_user_profile_context(A), lang.using("ar"):
        err = _refused(_page({"type": "map"}), "bad_piece")
        assert "«map»" in err.message() and "رسم بياني" in err.message()
        assert err.kind == "bad_piece"
    with lang.using("en"):
        assert "chart" in err.message() and "«map»" in err.message()


def test_an_unknown_key_is_refused_on_the_page_the_piece_the_source_and_a_condition(on):
    with active_user_profile_context(A):
        _stock()
        good = load("01_stock")["spec"]
        page = {**copy.deepcopy(good), "theme": "dark"}
        assert _refused(page, "bad_key").slots["part"] == "theme"
        piece = copy.deepcopy(good)
        piece["pieces"][0]["color"] = "red"
        assert _refused(piece, "bad_key").slots["part"] == "color"
        source = copy.deepcopy(good)
        source["pieces"][0]["source"]["join"] = "x"
        assert _refused(source, "bad_key").slots["part"] == "join"
        cond = copy.deepcopy(good)
        cond["pieces"][2]["source"]["where"][0]["script"] = "1"
        assert _refused(cond, "bad_key").slots["part"] == "script"
        cond["pieces"][2]["source"]["where"][0] = "الكمية < 3"   # a condition that is no object
        _refused(cond, "bad_value")


def test_a_blank_key_of_another_piece_is_dropped_and_a_filled_one_refused(on):
    with active_user_profile_context(A):
        spec = _clean(_page({"type": "heading", "text": "مرحبا", "x": "", "style": None, "args": []}))
        assert spec["pieces"][0] == {"id": "p1", "type": "heading", "text": "مرحبا", "level": 1}
        assert _refused(_page({"type": "heading", "text": "مرحبا", "x": "الصنف"}), "bad_key").slots["part"] == "x"


@pytest.mark.parametrize("piece,code", [
    ({"type": "heading", "text": "x", "level": 3}, "bad_value"),
    ({"type": "heading", "text": "x", "level": "1"}, "bad_value"),
    ({"type": "heading", "text": ["x"]}, "bad_value"),
    ({"type": "heading", "text": "x" * 61}, "too_long"),
    ({"type": "text", "text": "x" * 1001}, "too_long"),
    ({"type": "chart", "style": "pie", "source": {"table": "المخزون", "x": "الصنف", "y": "الكمية", "op": "sum"}}, "bad_value"),
    ({"type": "table", "source": {"table": "المخزون", "limit": "ten"}}, "bad_value"),
    ({"type": "button", "label": "x" * 31, "tool": "list_add", "args": []}, "too_long"),
])
def test_a_wrong_type_is_refused(on, piece, code):
    with active_user_profile_context(A):
        _stock()
        _refused(_page(piece), code)


def test_the_limits_refuse_before_writing(on, monkeypatch):
    with active_user_profile_context(A):
        _stock()
        heading = {"type": "heading", "text": "x"}
        _refused(_page(*[heading] * (config.BOARD_PIECES_MAX + 1)), "limit_pieces")
        button = {"type": "button", "label": "x", "tool": "list_add",
                  "args": [{"name": "list", "value": "shopping"}, {"name": "text", "value": "حليب"}]}
        _refused(_page(*[button] * (config.BOARD_BUTTONS_MAX + 1)), "limit_buttons")
        _refused(_page(*[{"type": "text", "text": "x" * 1000}] * 18), "limit_size")
        for n in range(config.BOARD_SOURCES_MAX + 1):
            tables.create(f"جدول {n}", [{"name": "الاسم", "type": "text"}])
        many = [{"type": "table", "source": {"table": f"جدول {n}"}} for n in range(config.BOARD_SOURCES_MAX + 1)]
        _refused(_page(*many), "limit_sources")
        monkeypatch.setattr(config, "BOARDS_MAX", 2)
        boards.create(_page(heading))
        boards.create({**_page(heading), "title": "تانية"})
        with pytest.raises(BoardError) as got:
            boards.create({**_page(heading), "title": "تالتة"})
        assert got.value.code == "limit_boards"
        assert len(boards.all_boards()) == 2
        with pytest.raises(BoardError) as same:
            boards.create(_page(heading))
        assert same.value.code in ("exists", "limit_boards")


def test_a_binding_is_kept_by_ids_and_shown_by_names(on):
    with active_user_profile_context(A):
        board = build("01_stock")
        low = board["spec"]["pieces"][2]
        t = tables.find("المخزون")
        assert low["source"]["table"] == t["id"]
        assert low["source"]["where"] == [{"field": "f2", "op": "lte", "than_field": "f3"}]
        shown = board_spec.named(board["spec"])["pieces"][2]
        assert shown["source"]["table"] == "المخزون"
        assert shown["source"]["where"] == [{"field": "الكمية", "op": "lte", "than_field": "الحد الأدنى"}]


def test_renaming_a_table_or_field_breaks_no_board(on):
    with active_user_profile_context(A):
        board = build("01_stock")
        t = tables.find("المخزون")
        tables.change(t["id"], rename="المحل", rename_fields=[{"field": "الكمية", "name": "العدد"}])
        data = {d["id"]: d for d in board_view.resolve(boards.get(board["id"]), "userA")}
        assert all("data" in d for d in data.values())
        assert board_spec.named(boards.get(board["id"])["spec"])["pieces"][3]["source"]["y"] == "العدد"


def test_a_sum_on_a_text_field_and_a_chart_on_a_text_y_are_refused(on):
    with active_user_profile_context(A):
        _stock()
        _refused(_page({"type": "stat", "source": {"table": "المخزون", "aggregate": {"op": "sum", "field": "الصنف"}}}),
                 "bad_binding")
        err = _refused(_page({"type": "chart", "style": "bar",
                              "source": {"table": "المخزون", "x": "الكمية", "y": "الصنف", "op": "sum"}}), "bad_field")
        with lang.using("en"):
            assert "number field" in err.message()


def test_another_users_task_or_table_is_not_found(on):
    from datetime import datetime, timedelta, timezone
    with active_user_profile_context(A):
        _stock()
        mine = tables.find("المخزون")["id"]
        task = tasks.add("مستقل", {"instructions": "x", "notify_when": "x", "lang": "ar", "urgent": False,
                                   "probe": {"tool": "web_search", "args": {"query": "x"}}, "tools": ["web_search"]},
                         every_minutes=60, first_at=datetime.now(timezone.utc) + timedelta(hours=1))
    with active_user_profile_context(B):
        _refused(_page({"type": "table", "source": {"table": mine}}), "no_table")
        _refused(_page({"type": "list", "source": {"task": task}}), "no_task")
        _refused(_page({"type": "list", "source": {"task": "مستقل"}}), "no_task")
        assert boards.all_boards() == []


def test_markup_and_app_links_are_kept_as_plain_text(on):
    with active_user_profile_context(A):
        board = build("07_words_only")
    words = board["spec"]["pieces"][1]["text"]
    assert "**مش عريض**" in words and "<b>مش HTML</b>" in words and "sandy://boards/x" in words


# ── the automatic test: five hundred broken pages, none saved ────────────────

def _mutations(spec, rng):
    """One broken copy of ``spec``: a way a description can be wrong."""
    s = copy.deepcopy(spec)
    pieces = s["pieces"]
    p = rng.choice(pieces) if pieces else None
    kind = rng.randrange(14)
    if kind == 0 and p:
        p["type"] = rng.choice(["map", "video", "html", "", 7, None])
    elif kind == 1:
        s[rng.choice(["theme", "script", "onload", "style"])] = "x"
    elif kind == 2 and p:
        p[rng.choice(["color", "onclick", "html", "url", "js"])] = "x"
    elif kind == 3 and p and p.get("source"):
        p["source"][rng.choice(["join", "sql", "query", "eval"])] = "x"
    elif kind == 4 and p and (p.get("source") or {}).get("where"):
        p["source"]["where"][0][rng.choice(["script", "regex", "lambda"])] = "x"
    elif kind == 5:
        s["schema"] = rng.choice([2, 0, "1", True, 99])
    elif kind == 6:
        s["title"] = rng.choice(["x" * 61, 5, ["a"], {"a": 1}, ""])
    elif kind == 7 and p:
        p["title"] = rng.choice(["x" * 61, 5, ["a"], {"a": 1}])
    elif kind == 8:
        s["pieces"] = pieces * (config.BOARD_PIECES_MAX // max(1, len(pieces)) + 1)
    elif kind == 9 and p and p.get("source", {}).get("table"):
        p["source"]["table"] = rng.choice(["ما في هيك جدول", "f" * 32, 12])
    elif kind == 10:
        pieces.append({"type": "button", "label": "x", "tool": rng.choice(
            ["page_fill", "page_read", "web_search", "image", "table_create", "board_delete", "task_create",
             "skill_write", "rule_save", "undo", "nothing"]), "args": []})
    elif kind == 11:
        pieces.append({"type": "button", "label": "x", "tool": "list_add",
                       "args": [{"name": "list", "value": "shopping"}, {"name": "text", "value": "{row}"}]})
    elif kind == 12:
        s["pieces"] = {"0": pieces[0]} if pieces else "pieces"
    elif kind == 13 and p and p.get("source", {}).get("table"):
        key = rng.choice(["columns", "x", "y", "field", "detail"])
        target = p if key == "detail" else p["source"]
        target[key] = ["ما في حقل"] if key == "columns" else "ما في حقل"
    else:
        s["pieces"] = "x"
    return s


def test_five_hundred_mutated_specs_are_refused_and_none_saved(on):
    rng = random.Random(4)
    with active_user_profile_context(A):
        for name in ("01_stock", "02_student", "03_freelancer", "04_task_results", "06_grades", "09_empty_table"):
            set_up(load(name))
        good = [s for s in specs() if s["title"] not in ("الأسعار",)]
        for spec in good:
            _clean(copy.deepcopy(spec))         # every good page is good here
        broken = 0
        while broken < 500:
            bad = _mutations(rng.choice(good), rng)
            if json.dumps(bad, sort_keys=True, ensure_ascii=False) in {
                    json.dumps(g, sort_keys=True, ensure_ascii=False) for g in good}:
                continue
            try:
                boards.create(bad)
            except BoardError as exc:
                assert exc.code and exc.message()
                broken += 1
                continue
            except table_fields.TableError as exc:  # pragma: no cover - only a BoardError may come back
                pytest.fail(f"a table's error came back: {exc.code}")
            pytest.fail(f"saved: {json.dumps(bad, ensure_ascii=False)[:300]}")
        assert boards.all_boards() == []
        assert on["sandy_board_versions"].count_documents({}) == 0
