"""Model prices (`features/pricing.py`): one place, with the date they were last checked."""
from __future__ import annotations

from datetime import date

from app.features import pricing


def test_prices_carry_the_date_they_were_last_checked():
    assert isinstance(pricing.PRICES_UPDATED, date)
    assert pricing.PRICES, "no prices"
    for name, p in pricing.PRICES.items():
        assert set(p) == {"in", "out", "cached"}, name


def test_cost_per_million_tokens():
    pricing.PRICES["test-model"] = {"in": 2.0, "out": 8.0, "cached": 0.5}
    try:
        # 1M in (of which 200k cached) and 100k out
        usd = pricing.cost("test-model", tokens_in=1_000_000, tokens_out=100_000,
                           tokens_cached=200_000)
        assert round(usd, 6) == round(0.8 * 2.0 + 0.2 * 0.5 + 0.1 * 8.0, 6)
    finally:
        del pricing.PRICES["test-model"]


def _a_million_each(model):
    return pricing.cost(model, tokens_in=1_000_000, tokens_out=1_000_000)


def test_a_dated_deployment_name_finds_its_model():
    p = pricing.PRICES["gpt-4.1"]
    assert _a_million_each("gpt-4.1-2025-04-14") == p["in"] + p["out"] > 0


def test_an_unknown_model_costs_nothing_and_never_raises():
    assert pricing.cost("no-such-model", tokens_in=10, tokens_out=10) == 0.0


def test_gpt_6_luna_is_priced_and_marked_unconfirmed():
    # The name Azure answers with is dated; the price came from outside and waits on the bill.
    assert pricing.PRICES["gpt-6-luna"] == {"in": 0.10, "cached": 0.01, "out": 0.50}
    assert _a_million_each("gpt-6-luna-2026-09-22") == 0.10 + 0.50
    assert "gpt-6-luna" in pricing.UNCONFIRMED


def test_the_big_model_in_production_is_priced_and_marked_unconfirmed():
    # gpt-6.1-terra answers the tool turns and was counted as free.
    assert _a_million_each("gpt-6.1-terra-2026-10-26") == 1.00 + 5.00
    assert "gpt-6.1-terra" in pricing.UNCONFIRMED


def test_a_cost_from_an_unconfirmed_price_is_a_warning_once(caplog, monkeypatch):
    # Nothing read UNCONFIRMED but this file's test (review of 29 Oct 2026): a cost from a
    # price that waits on the bill now says so in the log, once a process, not every call.
    monkeypatch.setattr(pricing, "_unconfirmed_seen", set())
    with caplog.at_level("WARNING", logger="app.features.pricing"):
        for name in ("gpt-6-luna-2026-09-22", "gpt-6-luna", "gpt-4.1"):
            pricing.cost(name, tokens_in=10, tokens_out=10)
    said = [r.getMessage() for r in caplog.records if "unconfirmed" in r.getMessage()]
    assert len(said) == 1 and "gpt-6-luna" in said[0] and "azurespeed.com" in said[0]


def test_the_live_voice_model_is_priced_and_marked_unconfirmed():
    # Every voice turn of 29 Oct 2026 cost nothing: the live model had no price.
    assert pricing.cost("gemini-3.8-live", tokens_in=1_000_000, tokens_out=0) == 3.00
    assert "gemini-3.8-live" in pricing.UNCONFIRMED
