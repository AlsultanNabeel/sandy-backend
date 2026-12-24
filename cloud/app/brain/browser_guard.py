"""What stops the browser on a page whatever it was asked: a password field, a card field, a
captcha, or a payment page (`forbidden`).

It reads a snapshot of the page (`{url, fields, frames, marks}`): the live browser's comes from
`SNAPSHOT_JS`, run before every step of a fill; a page read by a plain request gives the same
from its HTML (`of_html`). A password field is also how a page that wants a sign-in is known
(`tools_browser`): Sandy never types one, he signs in by hand on his phone.

A password field stops the page only while it shows (`shown`, read live; markup alone cannot tell,
so a page read by a plain request counts every one): a contact form under a header's closed
«Sign in» box is not a sign-in page, and the box stops the fill on the step it opens. Whatever
the page, a field that takes a password or a card is never typed in (`secret`, `browser_page._vetted`).

A shop's checkout address alone (`/checkout`, `/payment`) is no payment page: a fill is sent there to
give his delivery details, and many shops here take cash or a transfer on delivery. It stops there
once the page can take money as it is: a payment company's frame on it (`_PAYMENT_FRAMES`), or a
saved card it shows (`saved`, «•••• 4242», «ending in 4242»). A payment company's own address
always stops it, as does a card field anywhere.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

from app.brain import lang

PASSWORD, CARD, CAPTCHA, PAYMENT = "password", "card", "captcha", "payment"

# Run in the page: its fields, frames and the containers captchas draw in, as JSON.
SNAPSHOT_JS = """(() => {
  const label = (el) => {
    if (el.labels && el.labels.length) return el.labels[0].innerText || "";
    return el.getAttribute("aria-label") || "";
  };
  const shown = (el) => {
    const style = getComputedStyle(el);
    return el.getClientRects().length > 0 && style.visibility !== "hidden" && style.display !== "none";
  };
  const fields = [...document.querySelectorAll("input, select, textarea")].map((el) => ({
    type: (el.getAttribute("type") || el.tagName).toLowerCase(), name: el.name || "", id: el.id || "",
    autocomplete: el.getAttribute("autocomplete") || "", placeholder: el.getAttribute("placeholder") || "",
    label: label(el).slice(0, 120), shown: shown(el)}));
  const frames = [...document.querySelectorAll("iframe")].map((f) => f.src || "");
  const saved = SAVED_RE.test((document.body && document.body.innerText) || "");
  const marks = [...document.querySelectorAll(".g-recaptcha, .h-captcha, .cf-turnstile, [data-sitekey]")]
    .map((el) => el.className || "data-sitekey");
  return JSON.stringify({url: location.href, fields, frames, marks, saved});
})()"""

_CARD = re.compile(r"card.?(number|num|no)|cc.?(num|number)|\bcvv\b|\bcvc\b|\bcsc\b|security.?code|expir"
                   r"|رقم\s*البطاق|البطاقة\s*الائتمان|بطاقة\s*ائتمان|تاريخ\s*الانتهاء", re.I)
_CAPTCHA_FRAMES = re.compile(r"recaptcha|hcaptcha|challenges\.cloudflare\.com|turnstile|arkoselabs|funcaptcha"
                             r"|geetest", re.I)
_CAPTCHA_MARKS = re.compile(r"g-recaptcha|h-captcha|cf-turnstile|data-sitekey", re.I)
_PAYMENT_PATH = re.compile(r"/(checkout|payment|payments|pay|billing)(/|$)", re.I)
_PAYMENT_HOSTS = ("paypal.com", "checkout.stripe.com", "pay.google.com")
# A payment company's frame, the card form of a checkout that takes cards here and abroad.
_PAYMENT_FRAMES = re.compile(r"stripe\.com|paypal\.com|braintreegateway\.com|adyen\.com|checkout\.com"
                             r"|squareup\.com|paymob\.com|fawry|moyasar\.com|hyperpay\.com|oppwa\.com"
                             r"|tap\.company|payfort\.com|amazonpay|klarna\.com|pay\.google\.com"
                             r"|valu\.com\.eg|geidea\.net|kashier\.io", re.I)
# A saved card the page shows, ready to be charged: «•••• 4242», «**** 4242», «ending in 4242»,
# «تنتهي بـ 4242». The same pattern in Python (`of_html`) and in the page (`SNAPSHOT_JS`).
_SAVED = re.compile(r"(?:[*\u2022\u25cf]{2,}[ -]*){1,3}\d{4}(?!\d)|end(?:s|ing) (?:in|with) \d{4}(?!\d)"
                    r"|(?:تنتهي|المنتهية|ينتهي)\s*(?:ب|بـ|في)\s*\d{4}(?!\d)", re.I)
SNAPSHOT_JS = SNAPSHOT_JS.replace("SAVED_RE", "/" + _SAVED.pattern + "/i")


def _payment(snapshot: Dict[str, Any]) -> bool:
    """A payment company's page, or a checkout that can take money as it shows."""
    parts = urlsplit(str(snapshot.get("url") or ""))
    host = (parts.hostname or "").lower()
    if any(host == h or host.endswith("." + h) for h in _PAYMENT_HOSTS):
        return True
    if not _PAYMENT_PATH.search(parts.path or "/"):
        return False
    return bool(snapshot.get("saved")) or any(_PAYMENT_FRAMES.search(str(f or "")) for f in snapshot.get("frames") or [])


def secret(field: Dict[str, Any]) -> Optional[str]:
    """`PASSWORD` or `CARD` when ``field`` takes one (its type, autocomplete, name, id, placeholder
    or label), else None."""
    autocomplete = str(field.get("autocomplete") or "").lower()
    if str(field.get("type") or "").lower() == "password" or autocomplete in ("current-password", "new-password"):
        return PASSWORD
    if autocomplete.startswith("cc-"):
        return CARD
    words = " ".join(str(field.get(k) or "") for k in ("name", "id", "placeholder", "label"))
    return CARD if _CARD.search(words) else None


def forbidden(snapshot: Dict[str, Any]) -> Optional[str]:
    """Why the browser stops on this page, or None."""
    fields = [f for f in snapshot.get("fields") or [] if isinstance(f, dict)]
    if any(str(f.get("type", "")).lower() == "password" and f.get("shown", True) is not False for f in fields):
        return PASSWORD
    if any(secret(f) == CARD for f in fields):
        return CARD
    if any(_CAPTCHA_FRAMES.search(str(s or "")) for s in snapshot.get("frames") or []) or \
            any(_CAPTCHA_MARKS.search(str(m or "")) for m in snapshot.get("marks") or []):
        return CAPTCHA
    if _payment(snapshot):
        return PAYMENT
    return None


def of_html(markup: Any, url: str) -> Dict[str, Any]:
    """The snapshot of a page read by a plain request."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(markup or "", "html.parser")
    labels = {str(lab.get("for")): lab.get_text(" ", strip=True) for lab in soup.find_all("label") if lab.get("for")}
    fields = [{"type": str(el.get("type") or el.name).lower(), "name": str(el.get("name") or ""),
               "id": str(el.get("id") or ""), "autocomplete": str(el.get("autocomplete") or ""),
               "placeholder": str(el.get("placeholder") or ""),
               "label": labels.get(str(el.get("id") or ""), str(el.get("aria-label") or ""))}
              for el in soup.find_all(["input", "select", "textarea"])]
    frames = [str(f.get("src") or "") for f in soup.find_all("iframe")]
    marks = [" ".join(el.get("class") or []) or "data-sitekey"
             for el in soup.select(".g-recaptcha, .h-captcha, .cf-turnstile, [data-sitekey]")]
    saved = bool(_SAVED.search(soup.get_text(" ", strip=True)))
    return {"url": url, "fields": fields, "frames": frames, "marks": marks, "saved": saved}


def told(why: str, site: str) -> str:
    """The stop, said to him in his language."""
    return lang.say(f"browser_forbidden_{why}", site=site)
