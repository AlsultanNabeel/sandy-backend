"""Firmware releases: signed metadata, staged rollout, publish guard."""
import hashlib
import io

import mongomock
import pytest

from app import db as appdb
from app.features import firmware_store as fs


@pytest.fixture
def db():
    d = mongomock.MongoClient().db
    appdb.configure(d)
    yield d
    appdb.reset()


def test_publish_and_manifest_by_rollout(db):
    img = b"\xe9" + b"x" * 1_500_000
    r = fs.publish("0.9.2", img, "ab" * 70, rollout=0, canary=["8421"])
    assert r["ok"] and r["sha256"] == hashlib.sha256(img).hexdigest()

    assert fs.manifest_for("8421", "0.9.1")["version"] == "0.9.2"   # canary
    assert fs.manifest_for("8421", "0.9.2") is None                 # up to date
    others = [f"dev{i}" for i in range(200)]
    assert all(fs.manifest_for(d, "0.9.1") is None for d in others)  # 0 %

    fs.set_rollout("0.9.2", 100)
    assert all(fs.manifest_for(d, "0.9.1") for d in others)
    assert b"".join(fs.image_chunks("0.9.2")) == img                 # multi-chunk


def test_no_downgrade_or_same_version(db):
    fs.publish("0.10.0", b"a" * 10, "ab", rollout=100)
    assert fs.publish("0.9.9", b"b" * 10, "ab")["error"] == "not_newer"
    assert fs.publish("0.10.0", b"b" * 10, "ab")["error"] == "not_newer"
    assert fs.version_key("0.10.0") > fs.version_key("0.9.9")


def test_bucket_is_stable():
    assert fs.bucket("8421") == fs.bucket("8421")
    assert 0 <= fs.bucket("x") < 100


@pytest.fixture
def signer(monkeypatch):
    """A throwaway key pair standing in for the boards' (`fw_pubkey.pem`): sign(version, image)."""
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec

    from app.api import firmware_api

    private = ec.generate_private_key(ec.SECP256R1())
    monkeypatch.setattr(firmware_api, "_public_key", lambda: private.public_key())

    def sign(version, image):
        message = f"sandy-fw|{version}|{len(image)}|{hashlib.sha256(image).hexdigest()}".encode()
        return private.sign(message, ec.ECDSA(hashes.SHA256())).hex()
    return sign


def test_publish_endpoint_needs_the_token(db, monkeypatch, signer):
    from app import config
    from app.api.server import create_app
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setattr(config, "SANDY_FIRMWARE_TOKEN", "t0k", raising=False)
    c = create_app(mongo_db=db).test_client()
    data = {"version": "1.0.0", "signature": signer("1.0.0", b"img"),
            "image": (io.BytesIO(b"img"), "fw.bin")}
    assert c.post("/api/firmware/publish", data=data,
                  content_type="multipart/form-data").status_code == 401
    assert c.post("/api/firmware/publish", headers={"Authorization": "Bearer é"}).status_code == 401
    data["image"] = (io.BytesIO(b"img"), "fw.bin")
    r = c.post("/api/firmware/publish", data=data, content_type="multipart/form-data",
               headers={"Authorization": "Bearer t0k"})
    assert r.status_code == 200, r.get_json()
    assert c.get("/api/firmware/manifest?device_id=a&v=0.9").status_code == 204
    c.post("/api/firmware/rollout", json={"version": "1.0.0", "rollout": 100},
           headers={"Authorization": "Bearer t0k"})
    m = c.get("/api/firmware/manifest?device_id=a&v=0.9").get_json()
    assert m["url"] == "/api/firmware/image/1.0.0"
    assert c.get(m["url"]).data == b"img"


@pytest.mark.parametrize("signed", [
    lambda sign: "",                                   # none
    lambda sign: "zz",                                 # not hex
    lambda sign: "ab" * 70,                            # hex, not a signature
    lambda sign: sign("2.0.0", b"another image"),      # a real one, of another image
    lambda sign: sign("2.0.1", b"img"),                # a real one, of another version
])
def test_a_release_no_board_would_accept_is_refused_before_it_is_stored(db, monkeypatch, signer, signed):
    """The token alone published anything: a release signed wrong was stored and offered, and
    every robot in the rollout downloaded it only to throw it away."""
    from app import config
    from app.api.server import create_app
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setattr(config, "SANDY_FIRMWARE_TOKEN", "t0k", raising=False)
    c = create_app(mongo_db=db).test_client()
    data = {"version": "2.0.0", "signature": signed(signer), "rollout": "100",
            "image": (io.BytesIO(b"img"), "fw.bin")}
    r = c.post("/api/firmware/publish", data=data, content_type="multipart/form-data",
               headers={"Authorization": "Bearer t0k"})
    assert r.status_code == 400 and r.get_json()["error"] == "bad_signature"
    assert fs.latest_release() is None


def test_the_boards_public_key_ships_with_the_server():
    """The check reads the key the firmware is built with, from the repo the dyno runs."""
    from cryptography.hazmat.primitives.asymmetric import ec

    from app.api import firmware_api
    firmware_api._public_key.cache_clear()
    key = firmware_api._public_key()
    assert isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name == "secp256r1"
    assert not firmware_api.signature_ok("1.0.0", b"img", "ab" * 70)


def _retired_release(db, board, version, data):
    """A release of the camera or the room board, as published before they were removed."""
    key = f"{board}:{version}"
    db["sandy_firmware"].insert_one({"_id": key, "board": board, "version": version,
                                     "size": len(data), "sha256": "x", "signature": "cd",
                                     "rollout": 100, "canary": []})
    db["sandy_firmware_chunks"].insert_one({"version": key, "n": 0, "data": data})


def test_a_retired_boards_releases_are_kept_and_never_offered(db):
    """The camera and the room board were removed; their releases stay in the database,
    and nothing reads them: not the robot's manifest, not its image, not its newest."""
    _retired_release(db, "cam", "9.0.0", b"camera")
    fs.publish("1.0.0", b"brain", "ab", rollout=100)
    assert fs.manifest_for("x", "0.9")["version"] == "1.0.0"
    assert fs.latest_release()["version"] == "1.0.0"
    assert fs.image_chunks("9.0.0") is None and fs.release("9.0.0") is None
    fs.publish("1.1.0", b"brain", "ab", rollout=100)        # prunes 1.0.0, not the camera's
    assert db["sandy_firmware"].find_one({"_id": "cam:9.0.0"}) is not None


def test_an_old_board_asking_by_name_is_refused(db, monkeypatch):
    """A camera or room board still flashed with old firmware asks with `board=`; it is
    refused, never handed the brain's image."""
    from app import config
    from app.api.server import create_app
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setattr(config, "SANDY_FIRMWARE_TOKEN", "t0k", raising=False)
    _retired_release(db, "room", "0.5.0", b"roomimg")
    fs.publish("1.0.0", b"img", "ab", rollout=100)
    c = create_app(mongo_db=db).test_client()
    for board in ("room", "cam", "evil"):
        assert c.get(f"/api/firmware/manifest?board={board}&device_id=a&v=0.4.0").status_code == 400
        assert c.get(f"/api/firmware/image/0.5.0?board={board}").status_code == 400
    assert c.get("/api/firmware/manifest?board=brain&device_id=a&v=0.9").get_json()["version"] == "1.0.0"
    assert c.get("/api/firmware/image/0.5.0").status_code == 404
    data = {"version": "2.0.0", "signature": "ab", "board": "cam", "rollout": "100",
            "image": (io.BytesIO(b"x"), "fw.bin")}
    r = c.post("/api/firmware/publish", data=data, content_type="multipart/form-data",
               headers={"Authorization": "Bearer t0k"})
    assert r.status_code == 400 and r.get_json()["error"] == "bad_board"


def test_an_image_must_fit_the_slot(db):
    assert fs.publish("1.0.0", b"x" * (fs.MAX_IMAGE_BYTES + 1), "ab")["error"] == "bad_size"


def test_the_publisher_refuses_an_image_that_carries_a_secret(tmp_path):
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("pf", root / "scripts" / "publish_firmware.py")
    pf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pf)
    (tmp_path / "secrets.h").write_text(
        'const char* WIFI_SSID = "HomeNet123";\n'
        '#define SANDY_LOG_HOST "logs.example.net"\n'
        '#define SANDY_PAIR_CODE "SANDY-8421"\n'
        '#define SANDY_UPLOAD_HOST "x.herokuapp.com"\n'
        '#define OTA_HOSTNAME "sandy-brain"\n'
        '#define SANDY_WS_HMAC_KEY "YOUR_SHARED_UPLOAD_KEY"\n')
    found = set(pf._secret_values(tmp_path))
    assert found == {b"HomeNet123", b"logs.example.net", b"SANDY-8421"}


def test_the_publisher_refuses_a_dev_stale_or_secret_brain_image():
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("pf", root / "scripts" / "publish_firmware.py")
    pf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pf)
    good = b"\xe9" + b"x" * 64 + b"0.11.4\x00" + b"y" * 64
    assert pf.brain_image_refused(good, "0.11.4", []) == ""
    for marker in pf.BRAIN_DEV_MARKERS:
        assert "dev build" in pf.brain_image_refused(good + marker, "0.11.4", [])
    assert "not built from this source" in pf.brain_image_refused(good, "0.11.5", [])
    assert "secrets.h" in pf.brain_image_refused(good + b"SANDY-8421", "0.11.4", [b"SANDY-8421"])
    assert "not an ESP32" in pf.brain_image_refused(b"\x00" + good, "0.11.4", [])


def test_a_dev_image_goes_to_one_named_robot_only_and_never_with_secrets():
    # The owner's robot gets a dev build (LAN log) through the server, without a cable:
    # one device by name, rollout 0, and still no value from secrets.h inside it.
    import importlib.util
    from pathlib import Path
    from types import SimpleNamespace as NS
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("pf", root / "scripts" / "publish_firmware.py")
    pf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pf)
    good = b"\xe9" + b"x" * 64 + b"0.11.4\x00" + b"y" * 64
    dev = good + pf.BRAIN_DEV_MARKERS[0]
    assert pf.brain_image_refused(dev, "0.11.4", [], dev_ok=True) == ""
    assert "secrets.h" in pf.brain_image_refused(dev + b"SANDY-8421", "0.11.4", [b"SANDY-8421"],
                                                 dev_ok=True)
    assert pf.dev_publish_refused(NS(dev_to="8421", rollout=0, canary="")) == ""
    assert "rollout" in pf.dev_publish_refused(NS(dev_to="8421", rollout=5, canary=""))
    assert "one robot" in pf.dev_publish_refused(NS(dev_to="8421,9000", rollout=0, canary=""))
    assert "canary" in pf.dev_publish_refused(NS(dev_to="8421", rollout=0, canary="9000"))


def test_a_held_canary_does_not_hide_the_stable_release(db):
    """Only the newest release was looked at: a canary published at 0 % left every board
    that was behind on the stable one where it was, for as long as the canary stayed held."""
    fs.publish("0.11.5", b"\xe9" + b"s" * 100, "ab", rollout=100)
    fs.publish("0.11.6", b"\xe9" + b"c" * 100, "ab", rollout=0, canary=["8421"])
    assert fs.manifest_for("dev-behind", "0.11.4")["version"] == "0.11.5"
    assert fs.manifest_for("dev-current", "0.11.5") is None
    assert fs.manifest_for("8421", "0.11.4")["version"] == "0.11.6"


def test_releases_older_than_the_stable_one_are_deleted(db):
    """Every release's image stayed in the database for ever (seven megabytes a release);
    the owner's rule: keep the newest release out to everyone and everything newer."""
    fs.publish("0.11.3", b"\xe9" + b"a" * 100, "ab", rollout=100)
    fs.publish("0.11.4", b"\xe9" + b"b" * 100, "ab", rollout=100)
    fs.publish("0.11.5", b"\xe9" + b"c" * 100, "ab", rollout=0, canary=["8421"])
    kept = sorted(d["version"] for d in db["sandy_firmware"].find())
    assert kept == ["0.11.4", "0.11.5"]
    assert set(db["sandy_firmware_chunks"].distinct("version")) == {"0.11.4", "0.11.5"}
    fs.set_rollout("0.11.5", 100)
    assert [d["version"] for d in db["sandy_firmware"].find()] == ["0.11.5"]
    assert fs.image_chunks("0.11.4") is None


def test_the_chunks_are_indexed(db):
    from app import bootstrap
    bootstrap.ensure_indexes()
    keys = [list(i["key"]) for i in db["sandy_firmware_chunks"].list_indexes()]
    assert ["version", "n"] in keys


def _publisher():
    import importlib.util
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("pf", root / "scripts" / "publish_firmware.py")
    pf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pf)
    return pf


def test_an_error_page_from_the_server_prints_its_status(monkeypatch):
    """A 503 from Heroku is an HTML page, not JSON: the script died on a traceback
    instead of saying what the server answered."""
    import io
    import urllib.error
    import urllib.request

    pf = _publisher()

    def _fail(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", {},
                                     io.BytesIO(b"<html>Application error</html>"))
    monkeypatch.setattr(urllib.request, "urlopen", _fail)
    out = pf._post("https://x.test/api/firmware/publish", "t", b"{}", "application/json")
    assert out["ok"] is False and out["status"] == 503
    assert "Application error" in out["body"]


def test_no_requirement_nobody_imports():
    from pathlib import Path
    req = (Path(__file__).resolve().parent.parent / "requirements.txt").read_text()
    assert "google-cloud-texttospeech" not in req


def _key_file(tmp_path, password):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    enc = (serialization.BestAvailableEncryption(password.encode()) if password
           else serialization.NoEncryption())
    path = tmp_path / "firmware-signing-key.pem"
    path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
                                       serialization.PrivateFormat.PKCS8, enc))
    return path


def test_the_signing_key_is_read_from_outside_icloud_and_asks_its_password(tmp_path):
    """The owner moved the key off the synced Desktop and encrypted it; the script read
    only an unencrypted key from the Desktop."""
    pf = _publisher()
    assert ".sandy-signing" in str(pf.DEFAULT_KEY) and "Desktop" not in str(pf.DEFAULT_KEY)
    assert "Desktop" not in str(pf.ENV_FILE)

    asked = []
    key = pf.load_signing_key(_key_file(tmp_path, "سر-طويل"),
                              ask=lambda: asked.append(1) or "سر-طويل")
    assert key is not None and asked == [1]


def test_a_wrong_password_stops_the_publish(tmp_path):
    pf = _publisher()
    with pytest.raises(SystemExit):
        pf.load_signing_key(_key_file(tmp_path, "صح"), ask=lambda: "غلط")


def test_the_publisher_reads_the_version_config_h_declares_and_it_moved_past_the_last_release():
    """0.12.1 was published; a build still saying 0.12.1 is refused (`not_newer`) and a robot
    on 0.12.1 is never offered it. The publisher and the sign-for-LAN path read config.h."""
    import importlib.util
    import re
    from pathlib import Path

    from app.features.firmware_store import version_key
    root = Path(__file__).resolve().parent.parent
    spec = importlib.util.spec_from_file_location("pf", root / "scripts" / "publish_firmware.py")
    pf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pf)
    declared = re.search(r'#define SANDY_FW_VERSION "([^"]+)"', pf.CONFIG_H.read_text()).group(1)
    assert pf._version() == declared
    assert version_key(declared) > version_key("0.12.1")
