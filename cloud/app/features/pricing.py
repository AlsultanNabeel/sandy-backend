"""What a model call costs: the one place the prices live.

US dollars per million tokens, as each provider publishes them: ``in`` for the prompt,
``cached`` for the part of the prompt the provider served from its cache, ``out`` for the
answer. Change a price here and move ``PRICES_UPDATED`` with it. A name is matched whole,
then by the longest name it starts with (a dated deployment, «gpt-4.1-2025-04-14», is
priced as «gpt-4.1»). A model not listed costs nothing and is logged once; one priced from
`UNCONFIRMED` is counted and logged once too, until the bill confirms it.

The live voice models are priced at their audio rates: a call is mostly audio.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Dict, Optional

logger = logging.getLogger(__name__)

PRICES_UPDATED = date(2026, 12, 25)

PRICES: Dict[str, Dict[str, float]] = {
    "gpt-4.1": {"in": 2.00, "cached": 0.50, "out": 8.00},
    "gpt-4.1-mini": {"in": 0.40, "cached": 0.10, "out": 1.60},
    "gpt-4.1-nano": {"in": 0.10, "cached": 0.025, "out": 0.40},
    "gpt-4o": {"in": 2.50, "cached": 1.25, "out": 10.00},
    "gpt-4o-mini": {"in": 0.15, "cached": 0.075, "out": 0.60},
    # OpenAI's own prices for them; what Azure bills is not seen yet (see UNCONFIRMED).
    "gpt-6-luna": {"in": 0.10, "cached": 0.01, "out": 0.50},
    "gpt-6.1-terra": {"in": 1.00, "cached": 0.05, "out": 5.00},
    "gemini-2.5-flash-native-audio": {"in": 3.00, "cached": 0.75, "out": 12.00},
    "gemini-3.1-flash-live": {"in": 3.00, "cached": 0.75, "out": 12.00},
    # Its audio rates, Google's page (see UNCONFIRMED); it lists no cached rate, taken to be a
    # quarter, as for the live models before it.
    "gemini-3.8-live": {"in": 3.00, "cached": 0.75, "out": 12.00},
    # Listening mode's transcriber (`integrations/gemini_stt`), its audio input rates,
    # aistudio.google.com/docs/pricing (paid tier, standard), 8 Dec 2026.
    "gemini-2.5-flash-lite": {"in": 0.30, "cached": 0.03, "out": 0.40},
    "gemini-3.5-flash-lite": {"in": 0.30, "cached": 0.03, "out": 2.50},
    # Her voice reading a text (`integrations/gemini_tts`): text in, audio out (see UNCONFIRMED).
    "gemini-3.1-flash-tts": {"in": 1.00, "cached": 1.00, "out": 20.00},
    # `integrations/embeddings`: only input is billed.
    "text-embedding-3-small": {"in": 0.02, "cached": 0.02, "out": 0.0},
}

# What a call to a service that is not a model costs, in US dollars a call (or an hour, for
# `steel_hour`), as its provider publishes it.
FEES: Dict[str, float] = {
    # Steel's Browser Tools (scrape, screenshot): $5 per 1,000 calls on Launch and Scale,
    # docs.steel.dev/overview/browser-tools/overview, 1 Nov 2026.
    "steel_tool": 0.005,
    # A web search with its pages' text, up to ten results (we ask for eight): $7 per 1,000,
    # exa.ai/pricing, 25 Dec 2026.
    "exa_search": 0.007,
    # A browser session, by the hour: $0.10 on Launch, steel.dev/pricing, 1 Nov 2026.
    "steel_hour": 0.10,
    # The browser's own machine, by the hour: a Basic dyno is $7 a month at most, billed by the
    # second (help.heroku.com/2XZEBC20, 25 Dec 2026).
    "driver_hour": 0.01,
    # One picture of about a megapixel (all of ours are 1024x1024): $0.03 for the first, and an
    # edit sends one more in at $0.015; Microsoft's Foundry blog on FLUX.2, read 23 Dec 2026.
    "flux_image": 0.03,
    "flux_edit": 0.045,
    # The fallback's picture: OpenAI's own page for a medium square one, 23 Dec 2026. We leave the
    # quality to the model, so a bill can show more (high is 0.167).
    "openai_image": 0.042,
    # The robot's radio stream, by the hour (`voice_ws/radio_relay`). Heroku bills neither the
    # CPU nor the bytes on their own: the real cost is capacity (a thread and memory for hours).
    # Zero until the owner sets it from what a stream is seen to use, 9 Dec 2026.
    "radio_hour": 0.0,
}

# Prices no bill of ours has shown yet, and where each was read: checked against the first
# official invoice that bills it (Azure's, Google's), then taken off this list.
UNCONFIRMED: Dict[str, str] = {
    "gpt-6-luna": "OpenAI's pricing page, the same as azurespeed.com's for Azure, 25 Dec 2026",
    "gpt-6.1-terra": "OpenAI's pricing page, the same as azurespeed.com's for Azure, 25 Dec 2026",
    "gemini-3.1-flash-tts": "Google's pricing page, 25 Dec 2026",
    "gemini-3.8-live": "Google's pricing page (audio rates), 25 Dec 2026",
}

_unpriced_seen: set = set()
_unconfirmed_seen: set = set()


def _listed(model: str) -> Optional[str]:
    """The name in `PRICES` the model is priced by."""
    name = (model or "").strip().lower().removeprefix("models/")
    if name in PRICES:
        return name
    starts = [k for k in PRICES if name.startswith(k)]
    return max(starts, key=len) if starts else None


def cost(model: str, *, tokens_in: int, tokens_out: int, tokens_cached: int = 0) -> float:
    listed = _listed(model)
    if listed is None:
        if model not in _unpriced_seen:
            _unpriced_seen.add(model)
            logger.warning("[pricing] no price for model %r — counted as free", model)
        return 0.0
    if listed in UNCONFIRMED and listed not in _unconfirmed_seen:
        _unconfirmed_seen.add(listed)
        logger.warning("[pricing] %s is priced from an unconfirmed source (%s); check it "
                       "against the first bill", listed, UNCONFIRMED[listed])
    price = PRICES[listed]
    cached = min(max(tokens_cached, 0), max(tokens_in, 0))
    return ((tokens_in - cached) * price["in"] + cached * price["cached"]
            + tokens_out * price["out"]) / 1_000_000


def fee(name: str) -> float:
    """What one call of a service in `FEES` costs; 0 for one not listed (logged once)."""
    if name in FEES:
        return FEES[name]
    if name not in _unpriced_seen:
        _unpriced_seen.add(name)
        logger.warning("[pricing] no fee for %r — counted as free", name)
    return 0.0
