"""A PDF he can send, made from talk (`brain/tools_files`, `features/pdf_file`)."""
from __future__ import annotations

import io

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from pypdf import PdfReader

from app.blocks import tables
from app.brain import lang, tools
from app.brain.ctx import TurnCtx
from app.features import attachments, pdf_file
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def on(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.brain.tools_tables.offered", lambda uid: True)
    with active_user_profile_context(A):
        yield brain_db


def _run(source="chat", **args):
    ctx = TurnCtx(user_id="userA", message="x", source=source)
    return tools.execute("pdf_make", args, ctx), ctx


def _text(data: bytes) -> str:
    return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(data)).pages)


def _offers():
    t = tables.create("عروض الشغل", [{"name": "الزبون"}, {"name": "السعر", "type": "number", "unit": "دولار"}])
    tables.add_rows(t, [{"الزبون": "أحمد", "السعر": 400}, {"الزبون": "خالد", "السعر": 2000}])


def test_his_table_is_read_by_the_code_and_goes_out_with_the_reply(on):
    _offers()
    out, ctx = _run(title="", table="عروض الشغل")
    assert out["ok"] and out["rows"] == 2
    item, = ctx.artifacts["files"]
    assert item["name"] == "عروض الشغل.pdf" and item["mime"] == "application/pdf"
    kept = attachments.get(item["id"])
    assert bytes(kept["data"]).startswith(b"%PDF")
    assert "خالد | 2,000 دولار" in kept["text"]


def test_only_the_rows_he_asked_for(on):
    _offers()
    out, _ = _run(title="المبعوت", table="عروض الشغل", where=[{"field": "الزبون", "op": "eq", "value": "خالد"}])
    assert out["rows"] == 1


def test_an_invoice_is_multiplied_and_added_by_the_code(on):
    out, ctx = _run(title="Invoice", items=[{"name": "Design", "price": 500}, {"name": "Build", "qty": 2, "price": 750.10},
                                            {"name": "Discount", "price": -0.2}], currency="USD")
    assert out["total"] == "2,000 USD"
    page = _text(bytes(attachments.get(ctx.artifacts["files"][0]["id"])["data"]))
    assert "1,500.2 USD" in page and "Total" in page and "المجموع" not in page


def test_an_offers_own_words_are_in_the_files_language_not_the_chats(on):
    with lang.using(lang.EN):
        out, ctx = _run(title="عرض سعر", items=[{"name": "تصميم", "price": 5}])
    assert "المجموع" in attachments.get(ctx.artifacts["files"][0]["id"])["text"] and "Here's" in out["reply"]


@pytest.mark.parametrize("args, says", [
    ({"title": "فاضي"}, "pdf_empty"), ({"title": "x", "table": "ما في هيك"}, None),
    ({"title": "عرض", "items": [{"name": "تصميم", "price": "كتير"}]}, "pdf_bad_line"),
    ({"title": "名前", "text": "x"}, "pdf_letters")])
def test_what_cannot_be_made_is_refused_and_no_file_goes_out(on, args, says):
    out, ctx = _run(**args)
    assert out["ok"] is False and out["reply"] and not ctx.artifacts.get("files")
    if says:
        assert out["reply"].startswith(lang.PHRASES[says]["ar"].split("{")[0])


def test_on_a_call_no_file_is_claimed(on):
    out, ctx = _run(source="voice", title="عرض", text="كلام")
    assert out["ok"] is False and not ctx.artifacts.get("files")


def test_another_accounts_table_is_not_his_to_print(on):
    with active_user_profile_context({"chat_id": "userB"}):
        t = tables.create("سري", [{"name": "اسم"}])
        tables.add_rows(t, [{"اسم": "مخفي"}])
    out, ctx = _run(title="x", table=t["id"])
    assert out["ok"] is False and not ctx.artifacts.get("files")


@pytest.mark.parametrize("words, rtl", [
    ("عرض سعر لتطبيق iOS و Android", True), ("Invoice for Khaled (خالد), phase one", False), ("خالد", True), ("123", True)])
def test_the_page_goes_the_way_most_of_its_words_do(words, rtl):
    assert pdf_file.reads_right_to_left(words) is rtl


def test_arabic_letters_are_joined_and_the_first_column_is_on_the_right():
    data = pdf_file.make("جدول", "", pdf_file.Grid(["الزبون", "السعر"], [["خالد", "77"]]))
    at = {}

    def seen(text, _cm, tm, _font, _size):
        for c in text.split():
            at.setdefault(c, tm[4])
    page = PdfReader(io.BytesIO(data)).pages[0]
    page.extract_text(visitor_text=seen)
    assert at["77"] < page.mediabox.width / 2
    # «خالد» unjoined is wider than joined: the shaping ran.
    p = pdf_file._began("x", True, False)
    p.set_font("plex", size=11)
    joined = p.get_string_width("سسسس")
    p.set_text_shaping(False)
    assert joined != p.get_string_width("سسسس")


def test_ordinary_signs_in_his_words_are_kept_and_an_emoji_leaves_no_box():
    page = _text(pdf_file.make("Note", "mail: a__b@example.com -- **now** 🤍 ok"))
    assert "a__b@example.com -- now" in page and "ok" in page


def test_too_big_a_table_is_refused_not_cut():
    with pytest.raises(pdf_file.CannotWrite):
        pdf_file.make("كبير", "", pdf_file.Grid(["أ"], [["ب"]] * (pdf_file.MAX_CELLS + 1)))
