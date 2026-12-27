"""What the network gate (`browser_gate`) reads in an address or a request: the site it belongs
to, whether it only refreshes an order's total, and every form a value could hide in."""

from __future__ import annotations

import base64
import binascii
import functools
import ipaddress
import re
from typing import List
from urllib.parse import parse_qs, unquote_plus, urlsplit


# The only requests of a page's own scripts that go to its own site once she has written, with her
# values in their body: the ones that refresh an order's total when an address or a shipping choice
# changes. Each is exact, and none of them places an order, books, pays, signs in or makes an
# account: a query key with its one value, or the route a request names (its path's end, or
# WordPress's «rest_route»).
TOTALS_QUERY = (("wc-ajax", "update_order_review"),)   # WooCommerce's classic checkout
TOTALS_ROUTES = ("/wc/store/v1/cart/update-customer",   # WooCommerce's block checkout
                 "/wc/store/v1/cart/select-shipping-rate")
# What could be a value encoded in a request: base64 (and its web form) and hex.
_B64 = re.compile(r"[A-Za-z0-9+/_-]{8,}={0,2}")
_HEX = re.compile(r"(?:[0-9a-fA-F]{2}){4,}")


def readings(raw: str) -> str:
    """Every reading of a request's text a value could hide in, lowercase."""
    once = unquote_plus(raw)
    texts = [raw, once, unquote_plus(once)]
    decoded = []
    for text in texts:
        for token in {piece for found in _B64.findall(text) for piece in (found, *found.split("/")) if piece}:
            for alphabet in (None, b"-_"):
                try:
                    decoded.append(base64.b64decode(token + "=" * (-len(token) % 4), altchars=alphabet))
                except (binascii.Error, ValueError):
                    pass
        for token in _HEX.findall(text):
            decoded.append(bytes.fromhex(token))
    readings = texts + [d.decode("utf-8", "ignore") for d in decoded]
    return "\n".join(readings + [unquote_plus(r) for r in readings[3:]]).lower()


@functools.lru_cache(maxsize=1)
def _suffixes():
    from publicsuffixlist import PublicSuffixList
    # The list's private part too: «a.netlify.app» and «b.netlify.app» are two sites.
    return PublicSuffixList()


def site_of_host(host: str) -> str:
    """The site a host belongs to, by the public suffix list: «forms.example.com» → «example.com»,
    «shop.example.co.uk» → «example.co.uk», «a.netlify.app» → itself; an address is its own."""
    host = (host or "").lower().rstrip(".")
    try:
        ipaddress.ip_address(host.strip("[]"))
        return host
    except ValueError:
        pass
    return _suffixes().privatesuffix(host) or host


def no_fragment(url: str) -> str:
    return str(url or "").split("#", 1)[0]


def root_of(url: str) -> str:
    return site_of_host(urlsplit(str(url or "")).hostname or "")


def refreshes_total(url: str) -> bool:
    """Whether an address names one of the order-total refreshes (`TOTALS_QUERY`, `TOTALS_ROUTES`)
    and nothing else: «wc-ajax» or «rest_route» given once, or no such key and the path's route.
    Any other value, or two of them, is not one («wc-ajax=checkout» places the order)."""
    parts = urlsplit(str(url or ""))
    query = parse_qs(parts.query, keep_blank_values=True)
    keys = {key for key, _ in TOTALS_QUERY}
    named = [(key, value) for key in sorted(keys | {"rest_route"}) for value in query.get(key, [])]
    if len(named) > 1:
        return False
    if named and named[0][0] in keys:
        return named[0] in TOTALS_QUERY
    route = (named[0][1] if named else parts.path).rstrip("/")
    return any(route.endswith(end) for end in TOTALS_ROUTES)


def host_of(url: str) -> str:
    return (urlsplit(str(url or "")).hostname or "").lower().rstrip(".")


def suffixes_in(site: str) -> List[str]:
    """The public suffixes at or under ``site``: a host at or under one is a site of its own
    («b.s3.amazonaws.com» is not «amazonaws.com»'s). What lets the page's guard tell a site
    exactly as `site_of_host` does, with no list of its own."""
    listed = {rule.removeprefix("*.") for rule in _suffixes()._publicsuffix if not rule.startswith("!")}
    inside = {name for name in listed if name.endswith(f".{site}")}
    return sorted(inside | ({site} if _suffixes().privatesuffix(site) is None else set()))
