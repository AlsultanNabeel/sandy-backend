"""The radio's health check, its stream opener and its routes (phase six): two fails in a row bench
a station and one success brings it back, a moved station is found again by its uuid, a redirect
to a private address is refused, the decoder hands the robot 24 kHz mono, and the routes are his
own and gone without the switch."""
from __future__ import annotations

import io
import math
import struct
import wave

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401

from app.features import radio_health as H
from app.features import radio_store as R
from app.features import radio_stream as S
from app.features import web_page
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"radio": ["userA", "userB"], "dev_tools": ["userA"]}')
    monkeypatch.setattr("app.config.SANDY_OWNER_ACCOUNTS", "userA")
    R.init_radio_store(brain_db)
    return brain_db


TARGET = {"uuid": "st1", "url": "https://a.example/live"}


def test_two_fails_in_a_row_bench_a_station_and_one_ok_brings_it_back(on):
    bad = {"ok": False, "error": "dead"}
    good = {"ok": True, "url_now": TARGET["url"], "ms_first_audio": 300, "codec": "mp3", "bitrate": 128}
    first = H.check_one(TARGET, probe=lambda u: bad, moved=lambda uuid: "")
    assert first["fails_in_row"] == 1 and not first["benched"]
    second = H.check_one(TARGET, probe=lambda u: bad, moved=lambda uuid: "")
    assert second["benched"]
    back = H.check_one(TARGET, probe=lambda u: good, moved=lambda uuid: "")
    assert back["ok"] and not back["benched"] and back["fails_in_row"] == 0


def test_a_moved_station_plays_from_its_new_link_and_the_file_stays(on):
    new = "https://b.example/live"
    row = H.check_one(TARGET, probe=lambda u: {"ok": u == new, "url_now": u + "?token=1", "ms_first_audio": 1},
                      moved=lambda uuid: new)
    assert row["ok"] and row["url_now"] == new, "the directory's link, never where it redirected"
    station = {"uuid": "st1", "url": TARGET["url"], "name_ar": "س", "name_en": "S", "backup_uuid": "b1",
               "backup_url": "https://c.example/", "backup_name_ar": "ب", "backup_name_en": "B"}
    assert R.playable(station, R.health_rows(["st1", "b1"]), "en")["url"] == new


def test_check_all_covers_seventy_two_and_the_report_shows_them(on, monkeypatch):
    monkeypatch.setattr(S, "probe", lambda url, *a, **k: {"ok": True, "url_now": url, "ms_first_audio": 5})
    assert H.check_all(moved=lambda uuid: "") == {"checked": 72, "ok": 72, "benched": 0}
    report = H.report()
    assert len(report) == 36 and all(r["ok"] and r["backup"]["ok"] for r in report)


class _Raw(io.BytesIO):
    def read(self, n=-1, decode_content=False):
        return super().read(n)

    def read1(self, n=-1, decode_content=False):
        return super().read1(n)


class _Resp:
    def __init__(self, status=200, headers=None, body=b""):
        self.status_code, self.headers = status, headers or {}
        self.raw = _Raw(body)
        self.is_redirect = status in (301, 302, 307, 308)

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _public_only(host):
    ip = web_page._ip(host)
    if ip is not None and not ip.is_global:
        raise web_page.PageError("private", host)


def test_a_redirect_to_a_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(web_page, "_public", _public_only)
    hops = iter([_Resp(302, {"location": "http://192.168.1.10/stream"})])
    monkeypatch.setattr(S.requests, "get", lambda *a, **k: next(hops))
    with pytest.raises(S.StreamError) as caught:
        S.open_stream("https://radio.example/live")
    assert caught.value.code == "private"


def test_a_youtube_link_or_hls_is_never_opened(monkeypatch):
    monkeypatch.setattr(web_page, "_public", _public_only)
    for url, code in (("https://www.youtube.com/watch?v=1", "blocked"), ("https://r.example/a.m3u8", "hls")):
        with pytest.raises(S.StreamError) as caught:
            S.open_stream(url)
        assert caught.value.code == code


def test_a_playlist_is_read_for_its_first_link(monkeypatch):
    monkeypatch.setattr(web_page, "_public", _public_only)
    hops = iter([_Resp(200, {"content-type": "audio/x-scpls"}, b"[playlist]\nFile1=https://s.example/live\n"),
                 _Resp(200, {"content-type": "audio/mpeg"})])
    asked = []
    monkeypatch.setattr(S.requests, "get", lambda url, **k: asked.append(url) or next(hops))
    _, final = S.open_stream("https://r.example/listen.pls")
    assert final == "https://s.example/live" and asked[-1] == final


def _wav(seconds=1.0, rate=16000, channels=2):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(struct.pack("<h", int(3000 * math.sin(2 * math.pi * 440 * n / rate))) * channels
                          for n in range(int(seconds * rate)))
        w.writeframes(frames)
    out.seek(0)
    return out


def test_the_decoder_hands_the_robot_24k_mono_in_40ms_chunks():
    pytest.importorskip("av")
    info = {}
    chunks = list(S.pcm_chunks(_wav(), info=info))
    assert chunks and all(len(c) == S.CHUNK_BYTES for c in chunks)
    total = sum(map(len, chunks)) / S.BYTES_PER_S
    assert 0.9 <= total <= 1.0 and info["codec"].startswith("pcm")


def test_garbage_is_a_decode_error():
    pytest.importorskip("av")
    with pytest.raises(S.StreamError) as caught:
        list(S.pcm_chunks(io.BytesIO(b"\x00not audio at all" * 100)))
    assert caught.value.code == "decode"


# ── the routes ──

def _app(monkeypatch):
    from flask import Flask

    from app.api import radio_api
    app = Flask(__name__)
    for module in ("_common", "radio_api"):
        monkeypatch.setattr(f"app.api.{module}.require_tenant", lambda f: f)
    radio_api.register_radio_api(app)
    return app


def test_the_routes_are_his_own_and_gone_without_the_switch(on, monkeypatch):
    monkeypatch.setattr(R, "count_play", lambda uuid: None)
    app = _app(monkeypatch)
    with app.test_request_context(json={"action": "stop"}):
        now, control = app.view_functions["api_radio_now"], app.view_functions["api_radio"]
        with active_user_profile_context(A):
            R.start({"uuid": "u", "name": "One", "url": "https://one.example/"}, R.PHONE)
            assert now(claims={"user_id": "userA"})[0].json["now"]["station"]["name"] == "One"
        with active_user_profile_context(B):
            assert now(claims={"user_id": "userB"})[0].json["now"] is None
            assert not control(claims={"user_id": "userB"})[0].json["ok"]
        with active_user_profile_context(A):
            assert control(claims={"user_id": "userA"})[0].json["radio"]["action"] == "stop"
        monkeypatch.setenv("SANDY_FLAGS", "{}")
        with active_user_profile_context(A):
            assert now(claims={"user_id": "userA"})[1] == 404


def test_the_phones_dead_station_is_marked_and_the_next_comes_back(on, monkeypatch):
    monkeypatch.setattr(R, "count_play", lambda uuid: None)
    app = _app(monkeypatch)
    with active_user_profile_context(A):
        first = R.mood_stations("sleep", "ar")[0]
        on[R.HEALTH].insert_one({"_id": first["uuid"], "ok": True})     # its check's row
        R.start(first, R.PHONE)
    with app.test_request_context(json={"event": "dead", "uuid": first["uuid"]}):
        with active_user_profile_context(A):
            out = app.view_functions["api_radio_event"](claims={"user_id": "userA"})[0].json
    assert out["radio"]["station"]["uuid"] != first["uuid"]
    assert on[R.HEALTH].find_one({"_id": first["uuid"]})["phone_dead"] == 1


def test_the_owners_pages_are_his_alone(on, monkeypatch):
    app = _app(monkeypatch)
    with app.test_request_context():
        with active_user_profile_context(B):
            assert app.view_functions["api_owner_radio_health"](claims={"user_id": "userB"})[1] == 404
            assert app.view_functions["api_owner_radio_kill"](claims={"user_id": "userB"})[1] == 404
        with active_user_profile_context(A):
            assert len(app.view_functions["api_owner_radio_health"](claims={"user_id": "userA"})[0].json["stations"]) == 36
            R.start({"uuid": "u", "name": "One", "url": "https://one.example/"}, R.ROBOT, node_id="n1")
            assert app.view_functions["api_owner_radio_kill"](claims={"user_id": "userA"})[1] == 200
            assert R.playing()["kill"] == 1
