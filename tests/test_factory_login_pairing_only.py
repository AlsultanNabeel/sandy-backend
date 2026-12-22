"""The shared factory broker login reaches pairing only, never a paired robot.

Every board carries the same factory login (its factory partition), and esptool reads it
off any one robot. It used to live on `sandy/node/<id>/…` like everything else, so on the
broker it needed `sandy/node/#`: whoever read it off one robot could subscribe to every
customer's robot and publish to its `ir`, `mood` or `ota`. Now a board on the factory login
lives under its own tree, `sandy/pair/<id>/…`, where it sends its heartbeat and takes only
the pairing code and its signed erase. The broker gives that login `sandy/pair/#` and
nothing else; a board moves to `sandy/node/<id>/…` once it has its own login.
"""
from __future__ import annotations

from pathlib import Path

_FW = Path(__file__).resolve().parent.parent / "firmware/brain-core/main/sandy_mqtt.c"


def _fn(src: str, head: str) -> str:
    """The definition, not a forward declaration: the head followed by its open brace."""
    start = next(i for i in range(len(src)) if src.startswith(head, i)
                 and src[i:src.index("\n", i)].rstrip().endswith("{"))
    body = src[start:]
    return body[:body.index("\n}\n")]


# ── The board ────────────────────────────────────────────────────────────────

def test_the_board_on_the_factory_login_lives_under_the_pairing_tree():
    src = _FW.read_text(encoding="utf-8")
    assert '"sandy/pair/%s"' in src and '"sandy/node/%s"' in src
    # Which tree follows the login it connects with, and the will goes with it.
    tree = _fn(src, "static void use_tree(")
    assert "last_will.topic" in tree
    assert "use_tree(on_factory_login(s_user))" in _fn(src, "static void creds_load(")
    assert "use_tree(on_factory_login(s_user))" in _fn(src, "static void creds_revert(")
    # A new login is always the board's own, so trying it moves the board to its node tree.
    assert "use_tree(false)" in _fn(src, "static void _apply_pending_credentials(")


def test_on_the_pairing_tree_the_board_takes_only_the_code_and_its_erase():
    src = _FW.read_text(encoding="utf-8")
    dispatch = _fn(src, "static void _dispatch(")
    gate = dispatch[dispatch.index("s_on_pair_tree"):dispatch.index('!strcmp(out, "mood")')]
    assert '"pair_code"' in gate and '"factory_reset"' in gate and "return;" in gate
    # And sends nothing there but its heartbeat: no event, no IR code.
    assert "s_on_pair_tree" in _fn(src, "bool mqtt_publish_node(")
    assert "s_on_pair_tree" in _fn(src, "static bool send_event(")
