"""The server installs the same packages every time: each one it uses, and each one those bring, is at
one version (`requirements.txt`, `constraints.txt`)."""
from __future__ import annotations

import importlib.metadata as md
import re
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

# Judged as Heroku and CI install: what only a Mac needs is no part of the server.
SERVER = {"sys_platform": "linux", "platform_system": "Linux", "os_name": "posix"}
ROOT = Path(__file__).resolve().parent.parent


def _lines(name):
    for line in (ROOT / name).read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if line and not line.startswith("-"):
            yield Requirement(line)


def _pins(name):
    """Without the label of a wheel we remade (`scripts/vendor_browser_use.py`): the constraints keep
    PyPI's own version, the one the list of known holes is asked about."""
    return {canonicalize_name(r.name): str(r.specifier).split("+")[0] for r in _lines(name)}


@pytest.mark.parametrize("name", ["requirements.txt", "requirements-dev.txt", "constraints.txt"])
def test_every_line_is_one_version(name):
    assert [str(r) for r in _lines(name) if not re.fullmatch(r"==[\w.]+(\+[\w.]+)?", str(r.specifier))] == []


@pytest.mark.parametrize("name", ["requirements.txt", "requirements-dev.txt"])
def test_both_files_read_the_constraints_and_agree_with_them(name):
    assert "-c constraints.txt" in (ROOT / name).read_text(encoding="utf-8").splitlines()
    held = _pins("constraints.txt")
    assert {n: v for n, v in _pins(name).items() if held.get(n, v) != v} == {}


def test_what_the_packages_bring_is_held_too():
    """Walked from requirements.txt over what is installed here."""
    held = _pins("constraints.txt")
    todo, seen, loose = list(_lines("requirements.txt")), set(), set()
    while todo:
        r = todo.pop()
        name = canonicalize_name(r.name)
        if (name, frozenset(r.extras)) in seen:
            continue
        seen.add((name, frozenset(r.extras)))
        try:
            brings = md.requires(name) or []
        except md.PackageNotFoundError:
            continue                    # another platform's, or a laptop that has not installed it
        if name not in held:
            loose.add(name)
        for text in brings:
            one = Requirement(text)
            if one.marker is None or any(one.marker.evaluate({**SERVER, "extra": e}) for e in (r.extras or {""})):
                todo.append(one)
    assert loose == set()
