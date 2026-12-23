"""The tools the gate runs, each at one pinned version, and where it finds them.

Python tools are pinned in requirements-dev.txt and read from there. The rest are pinned here:
CI and a laptop run the same binary, because a new SwiftLint can bring a rule that fails a file
nobody touched.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import urllib.request
import zipfile
from pathlib import Path

from core import ROOT

SWIFTLINT_VERSION = "0.65.1"
SWIFTLINT_URL = (f"https://github.com/realm/SwiftLint/releases/download/{SWIFTLINT_VERSION}/"
                 "portable_swiftlint.zip")
SWIFTLINT_SHA256 = "c1e429b0599cf1b516f369a2d9ec04eaf0e436f3c12b637df8851fa52ff694d0"

# The ESP-IDF the owner builds and flashes with (firmware/brain-core/dependencies.lock).
# tests.yml names it too, for the build action: keep the two in step.
IDF_VERSION = "v6.0.1"
IDF_ACTIVATE = Path.home() / ".espressif/tools/activate_idf_v6.0.1.sh"

TOOLS_DIR = ROOT / ".gate-tools"


def pinned_python(name: str, root: Path = ROOT) -> str | None:
    text = (root / "requirements-dev.txt").read_text(encoding="utf-8")
    m = re.search(rf"^{re.escape(name)}==(\S+)", text, re.M)
    return m.group(1) if m else None


def python_tool_version(python: str, module: str) -> str | None:
    try:
        out = subprocess.run([python, "-m", module, "--version"], capture_output=True,
                             text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if out.returncode != 0:
        return None
    m = re.search(r"(\d+\.\d+(?:\.\d+)?)", out.stdout + out.stderr)
    return m.group(1) if m else None


def python_tool_problem(python: str, module: str, package: str | None = None) -> str | None:
    """Why this tool cannot be trusted here, or None when it is the pinned one."""
    want = pinned_python(package or module)
    have = python_tool_version(python, module)
    if have is None:
        return f"{module} is not installed for {python}"
    if want and have != want:
        return f"{module} {have} here, {want} pinned"
    return None


def swiftlint() -> str | None:
    """The pinned SwiftLint: the one `gate tools` fetched, or one on the PATH at that version."""
    fetched = TOOLS_DIR / f"swiftlint-{SWIFTLINT_VERSION}" / "swiftlint"
    if fetched.is_file() and os.access(fetched, os.X_OK):
        return str(fetched)
    found = shutil.which("swiftlint")
    if found:
        try:
            out = subprocess.run([found, "version"], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if out.stdout.strip() == SWIFTLINT_VERSION:
            return found
    return None


def fetch_swiftlint() -> str:
    target = TOOLS_DIR / f"swiftlint-{SWIFTLINT_VERSION}"
    target.mkdir(parents=True, exist_ok=True)
    archive = target / "swiftlint.zip"
    with urllib.request.urlopen(SWIFTLINT_URL, timeout=120) as response:
        archive.write_bytes(response.read())
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != SWIFTLINT_SHA256:
        archive.unlink()
        raise SystemExit(f"SwiftLint download does not match its pinned hash ({digest})")
    with zipfile.ZipFile(archive) as z:
        z.extract("swiftlint", target)
    archive.unlink()
    binary = target / "swiftlint"
    binary.chmod(0o755)
    return str(binary)


def idf_command() -> list[str] | None:
    """How to run idf.py here: straight, when it is on the PATH (CI's ESP-IDF image), or through
    the owner's activation script."""
    if shutil.which("idf.py"):
        return ["sh", "-c", 'idf.py "$@"', "idf.py"]
    if IDF_ACTIVATE.is_file():
        # The script reads the arguments it is sourced with, so it is sourced with none, and it
        # tells sourced from run by the shell's name, so the name is bash's own.
        return ["bash", "-c", f'a=("$@"); set --; . "{IDF_ACTIVATE}" >/dev/null 2>&1 && idf.py "${{a[@]}}"',
                "bash"]
    return None
