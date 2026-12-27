"""The prices a page states in its own data (`web_page`): schema.org offers, in JSON or in its marks."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

from app.utils.nlp_normalizer import LATIN_DIGITS

# What a page sells, as it says so for machines (schema.org, Open Graph): at most this many.
MAX_OFFERS = 20
_AMOUNT = re.compile(r"\d+(?:\.\d+)?")


def _amount(raw: Any) -> Optional[float]:
    """A price as a number: «1,299.00», «١٬٢٩٩٫٥», 45; None when it is not one."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw) if raw == raw and raw not in (float("inf"), float("-inf")) else None
    text = str(raw or "").strip().translate(LATIN_DIGITS).replace("٫", ".")
    text = re.sub(r"(?<=\d)[٬,\s](?=\d{3}(?!\d))", "", text)
    found = _AMOUNT.search(text)
    return float(found.group(0)) if found else None


def _typed(node: Dict[str, Any], kind: str) -> bool:
    said = node.get("@type")
    return any(str(t).rsplit("/", 1)[-1] == kind for t in (said if isinstance(said, list) else [said]))


def _nodes(data: Any, depth: int = 0) -> List[Dict[str, Any]]:
    """Every object in a JSON-LD block, however it nests (`@graph`, an ItemList's items)."""
    if depth > 8:
        return []
    if isinstance(data, list):
        return [n for v in data for n in _nodes(v, depth + 1)]
    if not isinstance(data, dict):
        return []
    return [data, *[n for v in data.values() for n in _nodes(v, depth + 1)]]


def _offer_of(name: Any, offer: Any, url: Any = None) -> Optional[Dict[str, Any]]:
    if not isinstance(offer, dict):
        return None
    price = _amount(offer.get("price") if offer.get("price") not in (None, "") else offer.get("lowPrice"))
    if price is None:
        spec = offer.get("priceSpecification")
        spec = spec[0] if isinstance(spec, list) and spec else spec
        price = _amount(spec.get("price")) if isinstance(spec, dict) else None
        offer = {**offer, "priceCurrency": offer.get("priceCurrency") or (spec or {}).get("priceCurrency")
                 } if isinstance(spec, dict) else offer
    if price is None:
        return None
    out: Dict[str, Any] = {"name": re.sub(r"\s+", " ", str(name or "")).strip()[:200], "price": price}
    if offer.get("priceCurrency"):
        out["currency"] = str(offer["priceCurrency"]).strip()[:8]
    if offer.get("availability"):
        out["availability"] = str(offer["availability"]).rsplit("/", 1)[-1][:40]
    if isinstance(url, str) and url.startswith(("http://", "https://")):
        out["url"] = url
    return out


def _prop(tag: Any, name: str) -> Any:
    """The first element under ``tag`` with this microdata property, or None."""
    # A parsed page, not the database (بلا .limit()): one element.
    return tag.find(attrs={"itemprop": name})


def offers_of(soup: Any, base_url: str) -> List[Dict[str, Any]]:
    """The products the page sells and their prices as it states them for machines: its schema.org
    Product blocks (JSON-LD, microdata), else its Open Graph price. Read before its scripts are
    dropped. The words on the screen may carry an old price, a sale's, or a neighbour's: these
    name the product each price is of."""
    out: List[Dict[str, Any]] = []
    for tag in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.I)}):
        try:
            data = json.loads(tag.string or tag.get_text() or "")
        except ValueError:
            continue
        for node in _nodes(data):
            if not _typed(node, "Product"):
                continue
            offers = node.get("offers")
            url = urljoin(base_url, node["url"]) if isinstance(node.get("url"), str) else None
            for offer in offers if isinstance(offers, list) else [offers]:
                found = _offer_of(node.get("name"), offer, url)
                if found:
                    out.append(found)
    if not out:
        for item in soup.find_all(attrs={"itemtype": re.compile(r"schema\.org/Product$", re.I)}):
            name = _prop(item, "name")
            for offer in item.find_all(attrs={"itemprop": "offers"}) or [item]:
                values = {p: (t.get("content") or t.get("href") or t.get_text(" ", strip=True))
                          for p in ("price", "lowPrice", "priceCurrency", "availability")
                          for t in [_prop(offer, p)] if t is not None}
                found = _offer_of((name.get("content") or name.get_text(" ", strip=True)) if name else "",
                                  values)
                if found:
                    out.append(found)
    if not out:
        meta = {str(m.get("property") or m.get("name") or "").lower(): m.get("content")
                for m in soup.find_all("meta") if m.get("content")}
        price = meta.get("product:price:amount") or meta.get("og:price:amount")
        if price:
            found = _offer_of(meta.get("og:title") or "", {
                "price": price, "priceCurrency": meta.get("product:price:currency") or meta.get(
                    "og:price:currency"), "availability": meta.get("product:availability")})
            if found:
                out.append(found)
    unique: Dict[Tuple[Any, ...], Dict[str, Any]] = {}
    for o in out:
        unique.setdefault((o["name"], o.get("url"), o["price"], o.get("currency")), o)
    return list(unique.values())[:MAX_OFFERS]
