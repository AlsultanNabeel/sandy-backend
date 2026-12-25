"""The privacy policy, the terms and the support address the app links to are real.

Apple rejects an app whose privacy policy link is missing (guideline 5.1.1), and the
links were empty. The pages live in `site/`, published to GitHub Pages by
`.github/workflows/pages.yml`, so each link must name a page that is there, and every page must give the same support
address the app's «Email us» writes to: one address, changed in one place.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LINKS = (ROOT / "ios" / "SandyApp" / "App" / "AppLinks.swift").read_text(encoding="utf-8")
SITE = ROOT / "site"


def _const(name):
    m = re.search(rf'static let {name}\s*=\s*(.+)', LINKS)
    assert m, name
    site = re.search(r'static let site\s*=\s*"([^"]*)"', LINKS)
    expr = m.group(1).strip()
    literal = re.search(r'"([^"]*)"', expr).group(1)
    return f"{site.group(1)}/{literal}" if expr.startswith("page(") else literal


def test_the_policy_and_terms_links_name_pages_that_exist():
    site = _const("site")
    assert site.startswith("https://") and not site.endswith("/")
    for name in ("privacyPolicy", "terms"):
        url = _const(name)
        assert url.startswith(site + "/"), name
        assert (SITE / url[len(site) + 1:]).is_file(), url


def test_every_page_gives_the_app_s_support_address():
    address = _const("supportEmail")
    assert re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]+", address)
    for page in SITE.glob("*.html"):
        found = set(re.findall(r'mailto:([^"]+)"', page.read_text(encoding="utf-8")))
        assert found == {address}, page.name


def test_only_the_site_folder_is_published():
    # `docs/` is the owner's local notes, kept out of git, and must never be what is published.
    flow = (ROOT / ".github" / "workflows" / "pages.yml").read_text(encoding="utf-8")
    assert re.findall(r"^\s*path: (\S+)\s*$", flow, re.M) == ["site"]


def test_the_pages_carry_both_languages_and_no_dashes():
    for name in ("privacy.html", "terms.html"):
        text = (SITE / name).read_text(encoding="utf-8")
        assert 'id="ar"' in text and 'id="en"' in text, name
        assert "\u2014" not in text and "\u2013" not in text, name
