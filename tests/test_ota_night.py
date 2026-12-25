"""An update goes in at night on the owner's clock, never while he uses the robot, and what is
new waits for him as a card (`features/ota_night`, `features/robot_news`).

What the tests pin: a day's ask is answered «nothing», his own ask goes in at any hour, a robot
nobody owns is never held, the night's turn tells only the robots it should, and account B never
reads or closes account A's card.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import mongomock
import pytest
from pymongo.errors import PyMongoError

from app import db as appdb
from app.brain import lang
from app.features import (firmware_store, focus_store, hub, node_store, ota_check, ota_night,
                          radio_store, robot_events, robot_news, users_store)
from app.integrations.robot_link import Sent
from app.utils.user_profiles import active_user_profile_context, as_user

AGREED = {users_store.AI_CONSENT_FIELD: {"version": users_store.AI_CONSENT_VERSION}}
# 01:30 UTC is 03:30 in Cairo (winter) and 20:30 the evening before in New York.
NIGHT = datetime(2026, 12, 25, 1, 30, tzinfo=timezone.utc)
NOON = datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc)


@pytest.fixture()
def robots(monkeypatch):
    d = mongomock.MongoClient().db
    node_store.init_node_store(d)
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.delenv("SANDY_FLAGS", raising=False)
    monkeypatch.setattr(ota_check, "_memory", {})
    monkeypatch.setattr("app.utils.time._cache", {})
    d["sandy_users"].insert_many([
        {"_id": "cairo", **AGREED, "timezone": "Africa/Cairo"},
        {"_id": "york", **AGREED, "timezone": "America/New_York"}])
    d["sandy_nodes"].insert_many([
        {"node_id": "8421", "user_id": "cairo", "online": True, "firmware_version": "0.13.25",
         "last_seen": datetime.now(timezone.utc)},
        {"node_id": "9999", "user_id": "york", "online": True, "firmware_version": "0.13.25",
         "last_seen": datetime.now(timezone.utc)}])
    d["sandy_firmware"].insert_one({
        "_id": "0.14.0", "version": "0.14.0", "size": 1, "sha256": "00", "signature": "ab",
        "rollout": 100, "canary": [], "news": {"ar": "بتتحدّث بالليل", "en": "Updates at night"}})
    d.sent = []

    class _Link:
        def send_service(self, address, payload):
            d.sent.append((address, payload))
            return Sent(True)

    monkeypatch.setattr("app.integrations.robot_link.get_robot_link", lambda: _Link())
    yield d
    appdb.reset()


def _at(monkeypatch, now):
    real = ota_night.may_offer
    monkeypatch.setattr(ota_night, "may_offer", lambda node_id: real(node_id, now))


def _manifest(db, node_id="8421"):
    from app.api.server import create_app
    return create_app(mongo_db=db).test_client().get(
        f"/api/firmware/manifest?device_id={node_id}&v=0.13.25").status_code


def test_a_robot_asking_by_day_is_told_nothing_waits_and_by_night_gets_it(robots, monkeypatch):
    with monkeypatch.context() as m:
        _at(m, NOON)
        assert _manifest(robots) == 204
    _at(monkeypatch, NIGHT)
    assert _manifest(robots) == 200


def test_the_night_is_the_owners_own(robots):
    assert ota_night.may_offer("8421", NIGHT)
    assert not ota_night.may_offer("9999", NIGHT)          # evening in New York
    assert ota_night.may_offer("9999", NIGHT + timedelta(hours=8))


def test_a_robot_nobody_owns_is_never_held(robots):
    assert ota_night.may_offer("7777", NOON)


def test_what_he_asked_for_goes_in_at_noon_for_an_hour(robots, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({ota_check.FLAG: ["cairo"]}))
    with active_user_profile_context(as_user("cairo")):
        assert ota_check.check_now("8421", "cairo")["ok"]
    assert ota_night.may_offer("8421", NOON)
    assert not ota_night.may_offer("9999", NOON)           # his ask, his robot
    ota_check._memory.clear()                              # another process reads it from Mongo
    assert ota_night.may_offer("8421", NOON)
    robots["sandy_ota_asks"].update_one({"_id": "8421:let"}, {"$set": {
        "expire_at": datetime.now(timezone.utc) - timedelta(seconds=1)}})
    assert not ota_night.may_offer("8421", NOON)


def test_an_ask_the_robot_never_took_lets_nothing_through(robots, monkeypatch):
    class _Dead:
        def send_service(self, *_):
            return Sent(False, "no_answer")
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({ota_check.FLAG: ["cairo"]}))
    monkeypatch.setattr("app.integrations.robot_link.get_robot_link", lambda: _Dead())
    with active_user_profile_context(as_user("cairo")):
        assert not ota_check.check_now("8421", "cairo")["ok"]
    assert not ota_night.may_offer("8421", NOON)


def _on_call(m, _db):
    m.setattr("app.api.voice_ws.calls.live", lambda account: account == "cairo")


def _in_focus(m, _db):
    m.setattr(focus_store, "active_focus", lambda: {"state": "active"})


def _radio_on(_m, db):
    db[radio_store.COLLECTION].insert_one({"user_id": "cairo", "now": {
        "state": radio_store.PLAYING, "station": {"name": "x"}}})


def _reminder_soon(_m, db):
    db["sandy_schedules"].insert_one({"user_id": "cairo", "kind": "reminder", "status": "pending",
                                      "text": "دوا", "fire_at": NIGHT + timedelta(minutes=5)})


def _unreadable(m, _db):
    def broken():
        raise PyMongoError("down")
    m.setattr(focus_store, "active_focus", broken)


@pytest.mark.parametrize("using", [_on_call, _in_focus, _radio_on, _reminder_soon, _unreadable])
def test_never_while_he_uses_it(robots, monkeypatch, using):
    using(monkeypatch, robots)
    assert not ota_night.may_offer("8421", NIGHT)
    assert ota_night.tick(robots, NIGHT) == 0 and robots.sent == []


def test_the_nights_turn_tells_only_who_sleeps_and_once_an_hour(robots):
    assert ota_night.tick(robots, NIGHT) == 1
    assert robots.sent == [("8421/ota", "")]
    assert ota_night.tick(robots, NIGHT) == 0              # the next minute


@pytest.mark.parametrize("change", ["current", "offline", "went_back", "switch_off"])
def test_the_nights_turn_leaves_the_rest_alone(robots, monkeypatch, change):
    if change == "current":
        robots["sandy_nodes"].update_many({}, {"$set": {"firmware_version": "0.14.0"}})
    elif change == "offline":
        robots["sandy_nodes"].update_many({}, {"$set": {"online": False}})
    elif change == "went_back":
        robots[robot_events.COLL].insert_one({"user_id": "cairo", "node_id": "8421", "kind": "update",
                                              "why": "rolled_back", "detail": "0.14.0"})
    else:
        monkeypatch.setenv("SANDY_FLAGS", json.dumps({"night_update": []}))
        assert ota_night.may_offer("8421", NOON)           # as before: whenever it asks
    assert ota_night.tick(robots, NIGHT) == 0 and robots.sent == []


# ── What is new ──────────────────────────────────────────────────────────────

def _comes_up(version):
    node_store.ingest_status("8421", online=True, firmware_version=version, came_up=True)


def _card(uid="cairo", language="ar"):
    with active_user_profile_context(as_user(uid)), lang.using(language):
        return robot_news.current()


def test_a_newer_version_leaves_a_card_in_his_language_until_he_saw_it(robots):
    assert _card() is None
    _comes_up("0.14.0")
    assert _card()["text"] == "بتتحدّث بالليل" and _card(language="en")["text"] == "Updates at night"
    _comes_up("0.14.0")                                    # its next link says the same
    with active_user_profile_context(as_user("cairo")):
        assert robot_news.seen("0.14.0")
    _comes_up("0.14.0")
    assert _card() is None


def test_no_card_for_a_first_word_or_an_update_it_went_back_on(robots):
    robots["sandy_nodes"].update_one({"node_id": "8421"}, {"$set": {"firmware_version": ""}})
    _comes_up("0.13.25")
    assert _card() is None
    _comes_up("0.14.0")
    _comes_up("0.13.25")
    assert _card() is None


def test_an_old_card_goes_by_itself(robots):
    _comes_up("0.14.0")
    with active_user_profile_context(as_user("cairo")):
        assert robot_news.current(datetime.now(timezone.utc) + timedelta(days=8)) is None


def test_another_account_neither_reads_nor_closes_it(robots):
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    _comes_up("0.14.0")
    assert _card("york") is None
    client = create_app(mongo_db=robots).test_client()

    def seen(uid):
        return client.post("/api/robot/news/seen", json={"version": "0.14.0"},
                           headers={"Authorization": f"Bearer {make_token('user', uid)}"}).status_code
    assert seen("york") == 404 and _card() is not None
    assert seen("cairo") == 200 and _card() is None


def test_the_card_is_in_the_hub(robots):
    _comes_up("0.14.0")
    with active_user_profile_context(as_user("cairo")), lang.using("ar"):
        item = hub.read("cairo")["results"][0]
    assert item["kind"] == "robot_news" and item["id"] == "0.14.0"
    assert item["line"] == "بتتحدّث بالليل" and item["actions"] == ["open", "seen"]


def test_a_release_with_its_news_in_one_language_is_refused(robots):
    r = firmware_store.publish("0.15.0", b"\xe9x", "ab", news={"ar": "جديد", "en": " "})
    assert r == {"ok": False, "error": "news_needs_both"}
    assert firmware_store.publish("0.15.0", b"\xe9x", "ab")["ok"]
