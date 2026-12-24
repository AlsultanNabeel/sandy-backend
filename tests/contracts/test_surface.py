"""The contract map (`surface.py`) and the server's real routes agree, both ways.

A route the server registers that the map does not list fails (say who calls it); a route
the map lists that the server lost fails with who still calls it.
"""
from __future__ import annotations

import pytest

from app.api.server import create_app
from contracts import surface


@pytest.fixture(scope="module")
def rules():
    out: dict[str, set[str]] = {}
    for r in create_app().url_map.iter_rules():
        out.setdefault(r.rule, set()).update(r.methods - {"HEAD", "OPTIONS"})
    return out


@pytest.mark.parametrize("path", sorted(surface.ROUTES))
def test_a_mapped_route_is_registered_with_its_methods(rules, path):
    methods, users = surface.ROUTES[path]
    assert path in rules, f"{path} is gone but {', '.join(users)} still calls it"
    assert methods <= rules[path], f"{path} lost {methods - rules[path]}, used by {', '.join(users)}"


def test_every_registered_route_is_on_the_map(rules):
    missing = sorted(p for p in rules if p not in surface.ROUTES)
    assert not missing, f"not on the map (tests/contracts/surface.py), say who calls them: {missing}"
    grown = sorted(p for p in rules if rules[p] - surface.ROUTES[p][0])
    assert not grown, f"methods the map does not list: {[(p, rules[p] - surface.ROUTES[p][0]) for p in grown]}"


@pytest.mark.parametrize("path", surface.GONE)
def test_an_old_feature_route_is_gone(rules, path):
    assert path not in rules


def test_every_socket_is_a_route(rules):
    for path in surface.SOCKETS:
        assert path in rules and surface.ROUTES[path][1] == surface.SOCKETS[path]["users"]
