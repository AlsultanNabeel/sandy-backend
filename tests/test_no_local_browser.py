"""The server never carries or starts a browser of its own: every page a fill or a signed-in read
opens is in a Steel session (measured 2 Nov 2026: browser-use adds about 44 MB to the compressed
slug, the whole near 130 MB of Heroku's 500, and no browser binary)."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_BROWSERS = re.compile(r"^(playwright|pyppeteer|selenium|undetected-chromedriver|chromedriver)", re.I)


def test_no_browser_is_a_requirement():
    lines = [line.strip() for line in (ROOT / "requirements.txt").read_text().splitlines()
             if line.strip() and not line.startswith("#")]
    assert not [line for line in lines if _BROWSERS.match(line)]


def test_the_fills_agent_is_only_ever_given_steels_session():
    driver = "\n".join(p.read_text() for p in sorted((ROOT / "cloud/driver").glob("*.py")))
    assert re.findall(r"BrowserSession\(([^,)]*)", driver) == ['cdp_url=job["cdp_url"]']
    # In this process Steel's own address; on a machine of its own, ours, which leads to Steel's.
    server = "\n".join(p.read_text() for p in sorted((ROOT / "cloud/app").rglob("*.py")))
    assert "BrowserSession(" not in server
    assert re.findall(r'"cdp_url": ([^}]*)}', server) == ['steel_client.connect_url(row["steel_id"])']
    assert re.findall(r'"cdp_url": ([^,]*),', driver) == ["self._server + PAGE_PATH"]
