"""Known holes in the libraries Sandy ships: the server's pins, the app's packages and the robot's
framework and components, asked of the public OSV list (api.osv.dev) in one batch.

Critical or high with a fixed version: failed. High with no fix: failed until vuln_exceptions.json
holds it with an end date and a reason, then a warning until that date. A fix held back by another
library waits the same way: its own id, an end date, a reason; a new hole still blocks. Medium and low: said,
never failed. When the list cannot be reached, or answers what is not its answer: blocked, never
passed.
"""

from __future__ import annotations

import json
import math
import re
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

OSV = "https://api.osv.dev/v1"
TIMEOUT = 30

# The robot's parts by the repository OSV knows them by (lower case, as OSV keys them), and the
# version tag to ask about: dependencies.lock names them by Espressif's registry.
_ROBOT_REPOS = {
    "idf": "https://github.com/espressif/esp-idf",
    "espressif/cjson": "https://github.com/davegamble/cjson",
    "lvgl/lvgl": "https://github.com/lvgl/lvgl",
    "espressif/esp-dsp": "https://github.com/espressif/esp-dsp",
    "espressif/esp-sr": "https://github.com/espressif/esp-sr",
    "espressif/esp_websocket_client": "https://github.com/espressif/esp-protocols",
    "espressif/led_strip": "https://github.com/espressif/idf-extra-components",
}


def packages(root: Path) -> list[dict]:
    """Every library with its version: {part, name, ecosystem, version}."""
    out = []
    for line in (root / "constraints.txt").read_text().splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;#]+)", line.strip())
        if m:
            out.append({"part": "server", "name": m.group(1).lower(), "ecosystem": "PyPI",
                        "version": m.group(2)})
    resolved = root / "ios/SandyApp.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved"
    if resolved.exists():
        for pin in json.loads(resolved.read_text()).get("pins", []):
            version = (pin.get("state") or {}).get("version")
            name = re.sub(r"^https?://|\.git$", "", pin.get("location", ""))
            if version and name:
                out.append({"part": "app", "name": name, "ecosystem": "SwiftURL",
                            "version": version})
    lock = root / "firmware/brain-core/dependencies.lock"
    if lock.exists():
        current = None
        for line in lock.read_text().splitlines():
            top = re.match(r"^  ([A-Za-z0-9_./\-]+):\s*$", line)
            if top:
                current = top.group(1)
                continue
            m = re.match(r"^    version: '?([0-9][^'~\s]*)", line)
            if current and m and current in _ROBOT_REPOS:
                out.append({"part": "robot", "name": _ROBOT_REPOS[current], "ecosystem": "GIT",
                            "version": "v" + m.group(1)})
                current = None
    return out


# ── How bad: the vector's own score ──────────────────────────────────────────

_V3 = {"AV": {"N": .85, "A": .62, "L": .55, "P": .2}, "AC": {"L": .77, "H": .44},
       "UI": {"N": .85, "R": .62}, "C": {"H": .56, "L": .22, "N": 0},
       "I": {"H": .56, "L": .22, "N": 0}, "A": {"H": .56, "L": .22, "N": 0}}


def _roundup(x: float) -> float:
    return math.ceil(x * 10 - 1e-9) / 10


def cvss3(vector: str) -> float:
    m = dict(part.split(":") for part in vector.split("/")[1:])
    changed = m["S"] == "C"
    pr = {"N": .85, "L": .68 if changed else .62, "H": .5 if changed else .27}[m["PR"]]
    iss = 1 - (1 - _V3["C"][m["C"]]) * (1 - _V3["I"][m["I"]]) * (1 - _V3["A"][m["A"]])
    impact = 7.52 * (iss - .029) - 3.25 * (iss - .02) ** 15 if changed else 6.42 * iss
    if impact <= 0:
        return 0.0
    exploit = 8.22 * _V3["AV"][m["AV"]] * _V3["AC"][m["AC"]] * pr * _V3["UI"][m["UI"]]
    return _roundup(min(1.08 * (impact + exploit), 10) if changed else min(impact + exploit, 10))


def cvss4_level(vector: str) -> str:
    """CVSS 4 has no formula, only a table; this reads the vector the cautious way, never lower
    than the table would."""
    m = dict(part.split(":") for part in vector.split("/")[1:])
    high = [k for k in ("VC", "VI", "VA", "SC", "SI", "SA") if m.get(k) == "H"]
    low = [k for k in ("VC", "VI", "VA", "SC", "SI", "SA") if m.get(k) == "L"]
    easy = m.get("AV") == "N" and m.get("PR") == "N" and m.get("UI") == "N"
    if high and easy and m.get("AC") == "L" and m.get("AT") == "N" and len(high) >= 2:
        return "critical"
    if high:
        return "high"
    return "medium" if low and m.get("AV") in ("N", "A") else "low" if low else "low"


def level(vuln: dict) -> str:
    """critical, high, medium or low; a hole whose list says nothing of it counts as high."""
    said = str((vuln.get("database_specific") or {}).get("severity") or "").lower()
    if said in ("critical", "high", "low"):
        return said
    if said in ("moderate", "medium"):
        return "medium"
    for s in vuln.get("severity") or []:
        if s.get("type") == "CVSS_V3":
            score = cvss3(s["score"])
            return ("critical" if score >= 9 else "high" if score >= 7
                    else "medium" if score >= 4 else "low")
        if s.get("type") == "CVSS_V4":
            return cvss4_level(s["score"])
    return "high"


def has_fix(vuln: dict) -> bool:
    return any("fixed" in e for a in vuln.get("affected", []) for r in a.get("ranges", [])
               for e in r.get("events", []))


# ── Asking ───────────────────────────────────────────────────────────────────

def _post(url: str, body: dict) -> dict:
    req = urllib.request.Request(url, json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "sandy-gate"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # nosec B310 — a fixed https URL
        return json.load(r)


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "sandy-gate"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # nosec B310 — a fixed https URL
        return json.load(r)


def ask(pkgs: list[dict], post=None, get=None) -> list[dict]:
    """Every known hole in pkgs: {part, name, version, id, level, fix, summary}. Raises
    LookupError when the list cannot be reached or answers what is not its answer."""
    post, get = post or _post, get or _get
    try:
        answer = post(f"{OSV}/querybatch", {"queries": [
            {"package": {"name": p["name"], "ecosystem": p["ecosystem"]}, "version": p["version"]}
            for p in pkgs]})
        results = answer["results"]
        if len(results) != len(pkgs):
            raise LookupError(f"the list answered {len(results)} of {len(pkgs)} libraries")
        found, details = [], {}
        for pkg, result in zip(pkgs, results):
            for v in result.get("vulns") or []:
                if v["id"] not in details:
                    details[v["id"]] = get(f"{OSV}/vulns/{v['id']}")
                d = details[v["id"]]
                found.append({"part": pkg["part"], "name": pkg["name"], "version": pkg["version"],
                              "id": v["id"], "level": level(d), "fix": has_fix(d),
                              "summary": (d.get("summary") or d.get("details") or "")[:90]})
        return found
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as exc:
        raise LookupError(f"the vulnerability list could not be read: {exc}") from None


def exceptions(root: Path) -> dict[str, dict]:
    path = root / "scripts/gate/vuln_exceptions.json"
    return json.loads(path.read_text()) if path.exists() else {}


def judged(found: list[dict], allowed: dict[str, dict], today: date | None = None):
    """(blocking, warnings, reported): each a list of (hole, why)."""
    today = today or date.today()
    blocking, warnings, reported = [], [], []
    for hole in found:
        if hole["level"] in ("medium", "low"):
            reported.append((hole, f"{hole['level']}, reported only"))
            continue
        given = allowed.get(hole["id"]) or {}
        if hole["fix"] and not given:
            blocking.append((hole, f"{hole['level']} with a fix: raise {hole['name']}"))
            continue
        until = given.get("until")
        try:
            ends = date.fromisoformat(until) if until else None
        except ValueError:
            ends = None
        if ends and ends >= today and str(given.get("why") or "").strip():
            held = "with its fix held back" if hole["fix"] else "with no fix"
            warnings.append((hole, f"{hole['level']} {held}, allowed until {until}"))
        elif ends:
            blocking.append((hole, f"its exception ended on {until}, or gives no reason"))
        else:
            blocking.append((hole, f"{hole['level']} with no fix: add it to vuln_exceptions.json "
                                   "with an end date and a reason"))
    return blocking, warnings, reported
