"""A watched price is the product's own, and a page's total is a number (film demos, 10 Dec 2026).

The price: a shop's page says its price for machines (schema.org Product, JSON-LD or microdata,
or Open Graph). Its words also carry an old price, a sale's, and the products shown beside it;
with six of those side by side, the page was compared as a listing of their links, so the watched
product's own price was never compared and a neighbour's showing up was told as news. Now what
the page sells and at what price (`page_offers.offers_of`) is read and compared first.

The total: «the stock's value» is each row's quantity times its price, summed. A stat could only
sum one field, so the page carried a note instead of a number. Now an aggregate may multiply two
of his number fields in each row first (`times`), worked out by the code, on a page and in
`table_query` alike, in both languages."""
from __future__ import annotations

import json

import pytest
from board_fixtures import FLAGS, load, set_up
from brain_fakes import A, B, brain_db  # noqa: F401

from app.blocks import board_view, boards, table_query, tables
from app.brain import lang, task_diff, tools
from app.brain.ctx import TurnCtx
from app.features import web_page
from app.utils.user_profiles import active_user_profile_context

# ── the price ────────────────────────────────────────────────────────────────

_RELATED = "".join(
    f'<div class="card"><a href="/p/{n}"><h3>Related product number {n} with a long name</h3></a>'
    f'<span class="price">{n * 10} SAR</span></div>' for n in range(201, 207))


def _product(price, *, related=_RELATED, ld=True):
    data = {"@context": "https://schema.org", "@type": "Product", "name": "Espresso Machine Deluxe",
            "offers": {"@type": "Offer", "price": price, "priceCurrency": "SAR",
                       "availability": "https://schema.org/InStock"}}
    script = f'<script type="application/ld+json">{json.dumps(data)}</script>' if ld else ""
    return (f"<html><head><title>Espresso Machine Deluxe</title>{script}</head><body><main>"
            "<h1>Espresso Machine Deluxe</h1><p>Was <s>1,499 SAR</s> now on sale. A machine for "
            "home espresso with a steam wand and a grinder built in, ready in a minute.</p>"
            f'<section class="related"><h2>You may also like</h2>{related}</section></main></body></html>')


def _seen(markup):
    page = web_page.extract(markup, "https://shop.example.com/p/espresso")
    return web_page.for_compare({**page, "warning": False})


def test_a_product_page_is_compared_by_its_own_price_not_its_neighbours():
    seen = _seen(_product("1,299.00"))
    assert seen["offers"] == [{"name": "Espresso Machine Deluxe", "price": 1299.0, "currency": "SAR",
                               "availability": "InStock"}]
    assert "links" not in seen and "text" not in seen


def test_its_price_moving_is_the_change_and_its_neighbours_moving_is_none():
    before = _seen(_product("1,299.00"))
    moved = task_diff.compute(before, _seen(_product("1,149.00")))
    assert [(c["before"]["price"], c["after"]["price"], c["fields"]) for c in moved["changed"]] == [
        (1299.0, 1149.0, ["price"])]
    assert not moved["added"] and not moved["removed"]
    others = _RELATED.replace("/p/203", "/p/299").replace("number 203", "number 299")
    assert task_diff.empty(task_diff.compute(before, _seen(_product("1,299.00", related=others))))


@pytest.mark.parametrize("markup, price, currency", [
    # Microdata, its price in Arabic digits with an Arabic thousands mark.
    ('<div itemscope itemtype="https://schema.org/Product"><h1 itemprop="name">ماكينة قهوة</h1>'
     '<div itemprop="offers" itemscope itemtype="https://schema.org/Offer">'
     '<span itemprop="price" content="١٬٢٩٩">١٬٢٩٩</span><meta itemprop="priceCurrency" content="SAR"></div></div>',
     1299.0, "SAR"),
    # Open Graph only.
    ('<head><meta property="og:title" content="Kettle"><meta property="product:price:amount" content="89.50">'
     '<meta property="product:price:currency" content="USD"></head><body><p>Kettle</p></body>', 89.5, "USD"),
    # A JSON-LD graph, the price a number.
    ('<script type="application/ld+json">{"@graph": [{"@type": "WebPage"}, {"@type": ["Product"], '
     '"name": "Lamp", "offers": [{"@type": "Offer", "price": 40, "priceCurrency": "EUR"}]}]}</script>',
     40.0, "EUR"),
])
def test_a_price_is_read_however_the_page_states_it(markup, price, currency):
    offers = web_page.extract(f"<html>{markup}</html>", "https://shop.example.com/x")["offers"]
    assert [(o["price"], o["currency"]) for o in offers] == [(price, currency)]


def test_a_page_with_no_stated_price_is_compared_as_before():
    seen = _seen(_product("1,299.00", ld=False))
    assert "offers" not in seen and seen["links"]
    assert web_page.extract("<html><script type='application/ld+json'>{not json</script></html>",
                            "https://x.example.com/")["offers"] == []


# ── the total ────────────────────────────────────────────────────────────────

# 12 × 300 + 3 × 450 + 1 × 380
STOCK_VALUE = 5330


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", FLAGS)
    with active_user_profile_context(A):
        set_up(load("01_stock"))
    return brain_db


def _run(tool, language="ar", user=A, uid="userA", **args):
    with active_user_profile_context(user), lang.using(language):
        return tools.execute(tool, args, TurnCtx(user_id=uid))


TOTAL = {"type": "stat", "title": "قيمة المخزون", "table": "المخزون", "op": "sum", "field": "الكمية",
         "times": "السعر", "unit": "جنيه"}


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_total_of_quantity_times_price_is_a_number_on_the_page_and_in_a_query(on, language):
    made = _run("board_create", language, title="المخزون", pieces=[TOTAL])
    assert made["ok"], made
    with active_user_profile_context(A), lang.using(language):
        data = {d["id"]: d for d in board_view.resolve(boards.find("المخزون"), "userA")}
    assert data["p1"]["data"]["value"] == STOCK_VALUE and "error" not in data["p1"]
    asked = _run("table_query", language, table="المخزون",
                 aggregate={"op": "sum", "field": "الكمية", "times": "السعر"})
    assert asked["value"] == STOCK_VALUE and asked["times"] == "السعر"


def test_a_total_skips_a_row_missing_one_of_its_numbers(on):
    with active_user_profile_context(A):
        t = tables.find("المخزون")
        tables.add_rows(t, [[{"field": "الصنف", "value": "يمني"}, {"field": "الكمية", "value": 4}]])
        found = table_query.select(t, {"aggregate": {"op": "sum", "field": "الكمية", "times": "السعر"}})
    assert found["value"] == STOCK_VALUE


def test_times_on_a_field_that_is_not_a_number_is_refused_in_his_language(on):
    for language, said in (("ar", "مش رقم"), ("en", "")):
        out = _run("board_create", language, title="غلط", pieces=[{**TOTAL, "times": "الصنف"}])
        assert not out["ok"] and said in (out.get("reply") or out.get("error") or "")


def test_dropping_the_times_field_fails_its_piece_alone(on):
    _run("board_create", title="المخزون", pieces=[TOTAL, {**TOTAL, "title": "الكمية", "times": ""}])
    with active_user_profile_context(A), lang.using("ar"):
        tables.change(tables.find("المخزون")["id"], drop_fields=["السعر"])
        data = {d["id"]: d for d in board_view.resolve(boards.find("المخزون"), "userA")}
    assert data["p1"]["error"]["code"] == "piece_gone" and "السعر" in data["p1"]["error"]["message"]
    assert data["p2"]["data"]["value"] == 16


def test_another_account_cannot_total_his_table(on):
    out = _run("table_query", user=B, uid="userB", table="المخزون",
               aggregate={"op": "sum", "field": "الكمية", "times": "السعر"})
    assert not out.get("value")
