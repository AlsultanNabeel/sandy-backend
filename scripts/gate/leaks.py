"""Secrets in what git holds: in a file's name and in its words, now and in the history.

A finding is the file, the line and the kind of secret, never the value: the report is read by
people and kept by CI, and a key printed there is a key published.
"""

from __future__ import annotations

import hashlib
import math
import re
import subprocess
from pathlib import Path

# A file that is a secret by its name, whatever it holds.
NAME = re.compile(r"(^|/)\.env($|\.)|.*(gcloud|service[-_]account).*key.*\.json$"
                  r"|.*\.(pem|p12|pfx|key|keystore|jks|mobileprovision|p8)$|(^|/)id_(rsa|ed25519)$",
                  re.I)

# The kinds, each a pattern its issuer gives its keys.
KINDS: list[tuple[str, re.Pattern]] = [
    ("a private key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED )?PRIVATE KEY")),
    ("an AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{50,})\b")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("an OpenAI or Anthropic key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{32,}\b")),
    ("a Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}\b")),
    ("a Stripe key", re.compile(r"\b[rs]k_live_[A-Za-z0-9]{20,}\b")),
    ("a Telegram bot token", re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_\-]{33}\b")),
    ("a database address with its password",
     re.compile(r"mongodb(?:\+srv)?://[^:\s/@\"']+:([^@\s\"']{6,})@")),
    ("a signed token (JWT)", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}")),
]
# A value given to a name that says it is secret: «PASSWORD = "…"», «"api_key": "…"».
_NAMED = re.compile(r"""(?ix)
    (?:secret|password|passwd|api[_-]?key|access[_-]?key|private[_-]?key|token|auth[_-]?key)
    [A-Za-z0-9_]*["']?\s*[:=]\s*["']([^"'\s]{16,})["']""")

# The few values that look like secrets and are not, each with its reason.
NOT_SECRET = re.compile(r"(?i)(example|placeholder|dummy|fake|test|changeme|your[_-]|xxxx|<|\$\{|"
                        r"\$[a-z_]|\{\{|0000000|1234567|abcdef|forged)")
# Saved pages of other sites, kept as they were served: their form tokens are theirs, public.
NOT_OURS = ("tests/fixtures/pages/",)
# What the history scan found and a person read, by file and a fingerprint of the line (in every
# commit that carries it): none is a secret.
REVIEWED = {
    ("tests/test_env_guard_staging_off.py", "e03870713239ad88"): "a four-letter fake key in a test",
    ("firmware/brain-core/managed_components/espressif__esp_websocket_client/tests/"
     "autobahn-testsuite/README.md", "f96dadd8ab684137"): "a placeholder in Espressif's readme",
    ("tests/test_uptime_check.py", "227ca844bf565ccd"):
        "685f63bbd669 line 26: a made-up mail password for the uptime test, checked against .env "
        "and the local settings on 25 Dec 2026; the test now builds it from words",
    ("ios/SandyAppUITests/WalkTests.swift", "7f2c23514382315a"):
        "a30ee409ba75 line 134: a made-up sign-in that says only user_id walk, signed by nobody; "
        "the app's stand-in server now builds it itself",
}


def fingerprint(line: str) -> str:
    return hashlib.sha256(line.strip().encode()).hexdigest()[:16]


TEXT_SUFFIXES = {".py", ".swift", ".c", ".h", ".md", ".json", ".yml", ".yaml", ".toml", ".txt",
                 ".ini", ".cfg", ".sh", ".js", ".html", ".plist", ".entitlements", ".xcconfig",
                 ".pbxproj", ".cpp", ".csv", ".env", ".example", ""}
_MAX_BYTES = 2_000_000


def _entropy(value: str) -> float:
    counts = {c: value.count(c) for c in set(value)}
    return -sum(n / len(value) * math.log2(n / len(value)) for n in counts.values())


def in_text(text: str) -> list[tuple[int, str]]:
    """(line, kind) for each secret in the text; never the value."""
    found = []
    for n, line in enumerate(text.split("\n"), 1):
        if "gate: not a secret" in line:
            continue
        for kind, pattern in KINDS:
            m = pattern.search(line)
            if m and not NOT_SECRET.search(m.group(0)):
                found.append((n, kind))
                break
        else:
            m = _NAMED.search(line)
            if m and not NOT_SECRET.search(m.group(1)) and _entropy(m.group(1)) >= 3.5:
                found.append((n, "a value named as a secret"))
    return found


def readable(path: str) -> bool:
    p = Path(path)
    return p.suffix.lower() in TEXT_SUFFIXES or p.name.startswith(".env")


# The public halves of the firmware and boot keys, in the repo on purpose.
PUBLIC_KEYS = ("fw_pubkey.pem", "boot_pubkey.pem")


def in_tree(root: Path, files: list[str]) -> list[tuple[str, int | None, str]]:
    """(path, line or None, kind) for every secret in the files as they are now."""
    out = []
    for path in files:
        if path.startswith(NOT_OURS):
            continue
        full = root / path
        if NAME.match(path) and not path.endswith(".env.example"):
            if not (path.endswith(PUBLIC_KEYS)
                    and "PRIVATE KEY" not in full.read_text(errors="replace")):
                out.append((path, None, "a file that is a secret by its name"))
                continue
        if not readable(path) or not full.is_file() or full.stat().st_size > _MAX_BYTES:
            continue
        out += [(path, n, kind) for n, kind in in_text(full.read_text(errors="replace"))]
    return out


def in_history(root: Path, revs: tuple[str, ...] = ("--all",)) -> list[tuple[str, str, int | None, str]]:
    """(commit, path, line, kind) for every secret any commit ever added, by one pass over
    `git log -p`: each added line is read once, so the whole history takes seconds. ``revs``
    narrows it, as fast does to the branch's own commits (`base..HEAD`)."""
    proc = subprocess.Popen(["git", "log", *revs, "-p", "--no-color", "--unified=0",
                             "--format=commit %H"], cwd=root, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, errors="replace")
    out, seen = [], set()
    sha = path = ""
    line = 0
    for raw in proc.stdout:
        if raw.startswith("commit "):
            sha = raw.split()[1][:12]
        elif raw.startswith("+++ "):
            path = raw[6:].strip() if raw.startswith("+++ b/") else ""
            if path and NAME.match(path) and not path.endswith(".env.example") \
                    and not path.endswith(PUBLIC_KEYS) and (path, None) not in seen:
                seen.add((path, None))
                out.append((sha, path, None, "a file that is a secret by its name"))
        elif raw.startswith("@@"):
            m = re.search(r"\+(\d+)", raw)
            line = int(m.group(1)) if m else 0
        elif raw.startswith("+") and path and readable(path) and not path.startswith(NOT_OURS):
            reviewed = (path, fingerprint(raw[1:])) in REVIEWED
            for _, kind in [] if reviewed else in_text(raw[1:]):
                key = (path, kind, raw[1:].strip()[:200])
                if key not in seen:
                    seen.add(key)
                    out.append((sha, path, line, kind))
            line += 1
    proc.wait()
    return out
