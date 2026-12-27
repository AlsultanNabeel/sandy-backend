"""An app or robot older than the server serves is told to update, with what it already has
(`app/api/compat.py`). Today the window holds every app and robot out there, so each test
moves it on, as the next release will."""
from __future__ import annotations

import json
import re
from pathlib import Path

import mongomock
import pytest

from app import db as appdb
from app.api import compat
from app.api import auth_handlers
from app.api.server import create_app
from contracts import surface


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setattr(compat, "_told", {})
    d = mongomock.MongoClient().db
    appdb.configure(d)
    yield d
    appdb.reset()


@pytest.fixture
def next_release(monkeypatch):
    """The app after this one is out: 3 current, 2 the one before, the silent app too old."""
    monkeypatch.setattr(compat, "APP_CURRENT", 3)
    monkeypatch.setattr(compat, "APP_PREVIOUS", 2)


def _get(db, path, **headers):
    c = create_app(mongo_db=db).test_client()
    return c.get(path, headers={"Authorization": f"Bearer {auth_handlers.make_token('user', 'u1')}", **headers})


def test_today_the_app_that_says_no_version_is_served(db):
    assert _get(db, "/api/features").status_code == 200


@pytest.mark.parametrize("lang,line", [("ar", "حدّثه"), ("en", "Update it")])
def test_an_app_too_old_is_told_in_its_language(db, next_release, lang, line):
    r = _get(db, "/api/features", **{"X-Lang": lang})
    assert r.status_code == 426
    body = r.get_json()
    assert body["error"] == "update_app" and line in body["message"]


def test_the_app_one_before_the_current_is_still_served(db, next_release):
    assert _get(db, "/api/features", **{compat.APP_HEADER: "2"}).status_code == 200
    assert _get(db, "/api/features", **{compat.APP_HEADER: "1"}).status_code == 426


def test_an_old_robot_still_fetches_its_update(db, next_release, monkeypatch):
    monkeypatch.setattr(compat, "ROBOT_PREVIOUS", "9.0.0")
    c = create_app(mongo_db=db).test_client()
    assert c.get("/api/firmware/manifest?device_id=8421&v=0.1.0").status_code == 204
    assert c.get("/health").status_code != 426


def test_every_route_no_app_calls_never_asks_its_version():
    for path, (_methods, users) in surface.ROUTES.items():
        concrete = path.replace("<", "x").replace(">", "")
        asks = compat.asks_the_app(concrete)
        if "app" in users:
            assert asks or not path.startswith("/api/"), f"{path} is the app's: it must ask"
        else:
            assert not asks, f"{path} is called by {', '.join(users)}, never the app: put it in NOT_THE_APP"


# ── The voice socket ─────────────────────────────────────────────────────────

class _WS:
    def __init__(self, hello):
        self._hello = json.dumps(hello)
        self.sent = []
        self.environ = {}

    def receive(self, timeout=None):
        return self._hello

    def send(self, data):
        self.sent.append(json.loads(data))


def _call(db, **extra):
    from app.api.voice_ws import handshake
    appdb.configure(db)
    ws = _WS({"type": "hello", "token": auth_handlers.make_token("user", "u1"), **extra})
    return handshake._authenticate(ws, "test"), ws.sent[-1]


def test_an_app_too_old_is_told_on_the_call(db, next_release):
    assert _call(db) == (False, {"type": "error", "msg": "update_app"})


def test_a_preflight_is_never_asked_a_version(db, next_release):
    c = create_app(mongo_db=db).test_client()
    assert c.open("/api/features", method="OPTIONS").status_code != 426


def test_the_current_app_opens_its_call(db, next_release):
    ok, frame = _call(db, app=3)
    assert ok and frame["type"] == "auth_ok"


# ── The robot's control link ─────────────────────────────────────────────────

class _Link:
    def __init__(self, limited=False):
        self.node_id, self.limited, self.sent = "8421", limited, []
        self.owner = "" if limited else "u1"

    def command(self, channel, value):
        self.sent.append((channel, value))


@pytest.mark.parametrize("lang,line", [("ar", "قديمة"), ("en", "too old")])
def test_an_old_robot_is_shown_the_line_and_checks_for_its_update(db, lang, line):
    from app.features import users_store
    appdb.configure(db)
    db["sandy_nodes"].insert_one({"node_id": "8421", "user_id": "u1"})
    db["sandy_users"].insert_one({"_id": "u1"})
    users_store.set_language("u1", lang)
    _an_update_waits()
    link = _Link()
    assert compat.told_robot_to_update(link, "0.13.23")
    (screen, text), ota = link.sent
    assert screen == "screen" and text.startswith("text:") and line in text
    assert len(text.encode()) < 256   # the face's text buffer (`TEXT_MAX`)
    assert ota == ("ota", "")


def _an_update_waits():
    from app.features import firmware_store
    firmware_store.publish("9999.0", b"\xe9" + b"x" * 100, "ab" * 70, rollout=100)


def test_an_old_robot_with_no_update_waiting_is_promised_none(db):
    db["sandy_nodes"].insert_one({"node_id": "8421", "user_id": "u1"})
    link = _Link()
    assert not compat.told_robot_to_update(link, "0.13.23") and link.sent == []


@pytest.mark.parametrize("version", [compat.ROBOT_CURRENT, compat.ROBOT_PREVIOUS, ""])
def test_a_robot_the_server_serves_is_told_nothing(version):
    link = _Link()
    assert not compat.told_robot_to_update(link, version) and link.sent == []


def test_a_robot_nobody_paired_is_told_nothing():
    link = _Link(limited=True)
    assert not compat.told_robot_to_update(link, "0.1.0") and link.sent == []


def test_the_robots_info_frame_is_where_it_is_told(db, monkeypatch):
    """`control_ws._info` hands each robot's version to the rule, off the ingest worker."""
    from app.api import control_ws
    from app.features import node_store
    from app.integrations.robot_link import Link
    node_store.init_node_store(db)
    heard = []
    monkeypatch.setattr("app.utils.thread_pool.submit_background",
                        lambda fn, *a, _label=None, **k: heard.append((fn, a)))
    control_ws._info(Link(None, "8421", "u1"), {"firmware_version": "0.13.23"})
    (fn, (link, version)), = heard
    assert fn is compat.told_robot_to_update and version == "0.13.23" and link.node_id == "8421"


# ── The app says which it is ─────────────────────────────────────────────────

IOS = Path(__file__).resolve().parents[2] / "ios"
SAYS_ITS_VERSION = {   # every place that builds a request, and how it names the header
    "SandyApp/Core/Networking/APIClient.swift": "forHTTPHeaderField: Self.wireHeader)",
    "SandyWidget/SandyTasksWidget.swift": 'forHTTPHeaderField: "X-Sandy-App")',
    "SandyShareExtension/ShareAPI.swift": 'forHTTPHeaderField: "X-Sandy-App")',
}


@pytest.mark.parametrize("where", ["SandyApp/App/AppLinks.swift", *list(SAYS_ITS_VERSION)[1:]])
def test_every_copy_of_the_apps_version_is_the_servers_current(where):
    said = re.search(r"static let wire = (\d+)", (IOS / where).read_text()).group(1)
    assert int(said) == compat.APP_CURRENT, (
        f"{where} says {said}, compat.APP_CURRENT is {compat.APP_CURRENT}: move them together")


@pytest.mark.parametrize("where", sorted(SAYS_ITS_VERSION))
def test_every_request_the_app_builds_says_its_version(where):
    assert SAYS_ITS_VERSION[where] in (IOS / where).read_text()
    assert f'wireHeader = "{compat.APP_HEADER}"' in (IOS / "SandyApp/Core/Networking/APIClient.swift").read_text()


def test_the_apps_call_says_its_version_and_hears_update_app():
    live = (IOS / "SandyApp/Services/GeminiLiveManager.swift").read_text()
    assert f'"{compat.APP_HELLO_FIELD}": AppInfo.wire' in live
    assert "APIClient.updateCode" in live or '"update_app"' in live


def test_an_old_robot_is_told_once_per_update_not_on_every_reconnect(db):
    db["sandy_nodes"].insert_one({"node_id": "8421", "user_id": "u1"})
    _an_update_waits()
    first, again = _Link(), _Link()
    assert compat.told_robot_to_update(first, "0.13.23") and len(first.sent) == 2
    assert not compat.told_robot_to_update(again, "0.13.23") and again.sent == []


@pytest.mark.parametrize("why,told", [("rolled_back", False), ("buried", False), ("power_cut", True)])
def test_an_update_the_robot_went_back_on_is_not_promised_again(db, why, told):
    """`sandy_ota.c` keeps an update whose trial failed out for good (`rolled_back`,
    `buried`); after a power cut it tries again."""
    from app.features import robot_events
    db["sandy_nodes"].insert_one({"node_id": "8421", "user_id": "u1"})
    _an_update_waits()
    db[robot_events.COLL].insert_one({"node_id": "8421", "user_id": "u1", "kind": "update",
                                      "why": why, "detail": "9999.0"})
    link = _Link()
    assert compat.told_robot_to_update(link, "0.13.23") is told
