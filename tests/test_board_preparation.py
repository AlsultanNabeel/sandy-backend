"""Preparing a robot for sale (scripts/provision_brain.py): a key of its own each time, a lock
that a robot in use can never get, and nothing in the published image that changes a board for good."""
from __future__ import annotations

import importlib
import json
import re
import sys
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parents[1]
BRAIN = ROOT / "firmware" / "brain-core"
NEW_BOARD = {"boot": False, "flash": False, "store": "USER/EMPTY"}
BLANK = b"\xff" * 64


@pytest.fixture
def prep(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    for name in ("publish_firmware", "provision_brain"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    p = importlib.import_module("provision_brain")
    monkeypatch.setattr(p, "BOARDS", tmp_path / "boards")
    monkeypatch.setenv("SANDY_FIRMWARE_TOKEN", "t0k")
    return p


def _run(p, monkeypatch, tmp_path, answer, *more):
    """One unlocked preparation to a file; what the server and the partition were given."""
    given = {}

    def post(url, token, body, _type):
        given.update(json.loads(body), url=url, token=token)
        return answer

    def image(work, values, _size, store_key=""):
        given["values"], given["store_key"] = values, store_key
        (work / "x").write_bytes(b"image")
        return work / "x"
    monkeypatch.setattr(p.release, "_post", post)
    monkeypatch.setattr(p, "_identity_image", image)
    out = tmp_path / "out.bin"
    monkeypatch.setattr(sys, "argv", ["provision_brain.py", "--pair", "SANDY-9", "--voice",
                                      "wss://a.test/voice", "--out", str(out), *more])
    try:
        return given, p.main(), out
    except SystemExit as stop:
        return given, str(stop.code), out


def test_each_robot_gets_a_key_of_its_own_and_the_server_gets_the_same_one(prep, monkeypatch, tmp_path):
    seen = set()
    for _ in range(2):
        given, code, out = _run(prep, monkeypatch, tmp_path, {"ok": True})
        assert code == 0 and out.exists()
        assert given["url"] == "https://a.test/api/firmware/board-key" and given["token"] == "t0k"
        assert given["pair"] == "SANDY-9" and given["replace"] is False
        assert given["key"] == given["values"]["hmac"] and len(bytes.fromhex(given["key"])) == 32
        assert given["store_key"] == ""                        # not locked, so not encrypted
        seen.add(given["key"])
        assert not list(prep.BOARDS.iterdir()), "a finished robot's key stayed on the Mac"
    assert len(seen) == 2


@pytest.mark.parametrize("why, said", [("paired", "in use"), ("exists", "--replace"),
                                       ("unauthorized", "did not take")])
def test_a_key_the_server_refuses_goes_on_no_board(prep, monkeypatch, tmp_path, why, said):
    _, code, out = _run(prep, monkeypatch, tmp_path, {"ok": False, "error": why})
    assert said in code and "Nothing was written" in code
    assert not out.exists()


def test_a_preparation_that_stopped_goes_on_with_the_same_key(prep, monkeypatch, tmp_path):
    first, _, _ = _run(prep, monkeypatch, tmp_path, {"ok": False, "status": 503})
    kept = next(prep.BOARDS.iterdir())
    assert kept.stat().st_mode & 0o077 == 0
    again, code, _ = _run(prep, monkeypatch, tmp_path, {"ok": True})
    assert code == 0 and again["key"] == first["key"]


# ── The lock ──

SECURITY_INFO = """Security Information:
=====================
Flags: 0x00000000 (0b0)
Key Purposes: (0, 0, 0, 0, 0, 0, 12)
  BLOCK_KEY0 - USER/EMPTY
  BLOCK_KEY5 - {store}
Secure Boot: {boot}
Flash Encryption: {flash}
"""


def test_what_is_burned_into_the_chip_is_read_from_esptool(prep):
    info = SECURITY_INFO.format(store="USER/EMPTY", boot="Disabled", flash="Disabled")
    assert prep.lock_state(info) == NEW_BOARD
    info = SECURITY_INFO.format(store="HMAC_UP", boot="Enabled", flash="Enabled")
    assert prep.lock_state(info) == {"boot": True, "flash": True, "store": "HMAC_UP"}
    with pytest.raises(SystemExit):
        prep.lock_state("something else")


def test_only_a_board_that_never_ran_is_locked(prep):
    assert prep.seal_refused(NEW_BOARD, BLANK, False) == ""
    ran = b"\xfe" + BLANK
    assert "has run" in prep.seal_refused(NEW_BOARD, ran, False)
    assert "has run" in prep.seal_refused(NEW_BOARD, ran, True)
    assert "already" in prep.seal_refused({**NEW_BOARD, "boot": True}, BLANK, False)
    assert "already" in prep.seal_refused({**NEW_BOARD, "flash": True}, BLANK, True)
    burned = {**NEW_BOARD, "store": "HMAC_UP"}
    assert "not in" in prep.seal_refused(burned, BLANK, False)
    assert prep.seal_refused(burned, BLANK, True) == ""         # this preparation's own, taken up
    assert prep.seal_refused({**NEW_BOARD, "store": "XTS_AES_128_KEY"}, BLANK, True)
    assert prep.seal_refused({**NEW_BOARD, "store": ""}, BLANK, True)


@pytest.fixture
def bench(prep, monkeypatch, tmp_path):
    """A lock with the board, the builds and the server stood in; what was done to the board."""
    done = []
    monkeypatch.setattr(prep.release, "BOOT_PUBLIC", BRAIN / "partitions.csv")   # any that exists
    monkeypatch.setattr(prep, "_refuse_locking", lambda *_: dict(NEW_BOARD))
    monkeypatch.setattr(prep, "_identity_image", lambda work, *_: work / "fctry.bin")
    monkeypatch.setattr(prep, "_retail_parts", lambda _w: ["0x20000", "app.bin"])
    monkeypatch.setattr(prep, "_locking_bootloader", lambda _w: b"boot")
    monkeypatch.setattr(prep, "_register", lambda *_: done.append("register"))
    monkeypatch.setattr(prep, "_tool", lambda tool, _port, *args, **_: done.append(
        next(a for a in args if a in ("burn-key", "erase-flash", "write-flash"))) or "")
    monkeypatch.setattr(prep, "_read_state", lambda _p: {"boot": True, "flash": True, "store": "HMAC_UP"})
    monkeypatch.setattr(sys, "argv", ["provision_brain.py", "--pair", "SANDY-9", "--voice",
                                      "wss://a.test/voice", "--port", "p", "--seal"])
    return prep, done


def test_a_lock_goes_register_then_burn_then_write(bench, monkeypatch):
    prep, done = bench
    monkeypatch.setattr("builtins.input", lambda _p: "SANDY-9")
    assert prep.main() == 0
    assert done == ["register", "burn-key", "erase-flash", "write-flash", "write-flash"]
    assert not list(prep.BOARDS.iterdir())


def test_a_robot_in_use_is_never_burned(bench, monkeypatch):
    prep, done = bench
    monkeypatch.setattr("builtins.input", lambda _p: "SANDY-9")
    monkeypatch.setattr(prep, "_register", lambda *_: sys.exit("belongs to an account"))
    with pytest.raises(SystemExit):
        prep.main()
    assert done == []


def test_nothing_is_done_until_its_code_is_typed_again(bench, monkeypatch):
    prep, done = bench
    monkeypatch.setattr("builtins.input", lambda _p: "yes")
    with pytest.raises(SystemExit):
        prep.main()
    assert done == []


def test_a_board_that_did_not_lock_is_not_called_ready(bench, monkeypatch):
    prep, _ = bench
    monkeypatch.setattr("builtins.input", lambda _p: "SANDY-9")
    monkeypatch.setattr(prep, "_read_state", lambda _p: {"boot": True, "flash": False, "store": "HMAC_UP"})
    with pytest.raises(SystemExit) as stop:
        prep.main()
    assert "NOT locked" in str(stop.value.code)
    assert list(prep.BOARDS.iterdir()), "its keys went before it was finished"


# ── The published image, the same for every robot ──

def test_a_build_that_would_burn_a_board_is_never_published(prep, tmp_path):
    pf = prep.release
    (tmp_path / "config").mkdir()
    asked = [ln.split("=", 1) for ln in (BRAIN / "sdkconfig.defaults").read_text().splitlines()
             if ln.startswith("CONFIG_")]
    good = "".join('set(%s "%s")\n' % (k, v.strip('"')) for k, v in asked)

    def refused(extra):
        (tmp_path / "config" / "sdkconfig.cmake").write_text(good + extra)
        try:
            pf.refuse_stale(tmp_path / "x.bin")
        except SystemExit as stop:
            return str(stop.code)
        return ""
    assert refused("") == ""
    for option in pf.BURNING_OPTIONS:
        assert option in refused(f'set({option} "y")\n')


def test_the_app_has_no_lock_in_it_and_the_build_says_so():
    options = (BRAIN / "sdkconfig.defaults").read_text()
    assert "CONFIG_SECURE_" not in options and "CONFIG_NVS_SEC_KEY_PROTECT_NONE=y" in options
    guard = (BRAIN / "CMakeLists.txt").read_text()
    assert "AND NOT SANDY_SEAL" in guard and "FATAL_ERROR" in guard
    seal = (BRAIN / "sdkconfig.seal").read_text()
    # Unsigned it burns nothing, so one flashed by mistake does no harm.
    assert "CONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES=n" in seal
    for path in (BRAIN / "main").glob("*.c"):
        text = path.read_text(encoding="utf-8")
        assert "esp_efuse_write" not in text and "nvs_flash_generate_keys" not in text, path.name
        # ESP-IDF's own opening makes a key when it finds none; every store is opened in one place.
        opened = set(re.findall(r"nvs_flash_init\w*", re.sub(r"//.*", "", text)))
        assert opened == ({"nvs_flash_init_partition"} if path.name == "sandy_nvs.c" else set()), path.name


# ── The boot key ──

@pytest.fixture
def boot_key(prep, monkeypatch, tmp_path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    private, public = tmp_path / "boot.pem", tmp_path / "boot_pubkey.pem"
    private.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.BestAvailableEncryption(b"pw")))
    public.write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    monkeypatch.setattr(prep.release, "BOOT_KEY", private)
    monkeypatch.setattr(prep.release, "BOOT_PUBLIC", public)
    return prep.release


def test_with_no_locked_robot_the_image_is_published_as_it_is(boot_key):
    boot_key.BOOT_PUBLIC.unlink()
    assert boot_key.boot_signed(b"\xe9" * 5000) == b"\xe9" * 5000


def test_with_locked_robots_an_image_without_the_boot_key_is_not_published(boot_key):
    boot_key.BOOT_KEY.unlink()
    with pytest.raises(SystemExit):
        boot_key.boot_signed(b"\xe9" * 5000)


def test_the_boot_signature_is_a_sector_after_the_image(boot_key, monkeypatch):
    """The block itself is espsecure's; without it here, that it is asked for and where it goes."""
    import types
    asked = []

    def block(keys, contents):
        asked.append((b"ENCRYPTED" in keys[0].read(), len(contents)))
        return b"\xe7" * 1216
    monkeypatch.setitem(sys.modules, "espsecure",
                        types.SimpleNamespace(generate_signature_block_using_private_key=block))
    signed = boot_key.boot_signed(b"\xe9" * 5000, ask=lambda: "pw")
    assert asked == [(False, 8192)]
    assert len(signed) == 8192 + 4096 and signed[:5000] == b"\xe9" * 5000
    assert signed[8192:8192 + 1216] == b"\xe7" * 1216


def test_a_second_boot_key_is_never_made(prep, monkeypatch, tmp_path):
    import firmware_keygen as keygen
    monkeypatch.setattr(keygen, "BOOT_PUBLIC", tmp_path / "boot_pubkey.pem")
    monkeypatch.setattr(sys, "argv", ["k", "--boot", str(tmp_path / "a.pem")])
    assert keygen.main() == 0
    public = keygen.BOOT_PUBLIC.read_bytes()
    key = serialization.load_pem_private_key((tmp_path / "a.pem").read_bytes(), None)
    assert key.key_size == 3072
    monkeypatch.setattr(sys, "argv", ["k", "--boot", str(tmp_path / "b.pem")])
    assert keygen.main() == 1
    assert keygen.BOOT_PUBLIC.read_bytes() == public and not (tmp_path / "b.pem").exists()
