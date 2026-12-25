#!/usr/bin/env python3
"""Prepare one robot, once, before it is sold. The buyer needs no cable.

    python3 scripts/provision_brain.py --pair SANDY-8421 --port /dev/cu.usbmodem1101

Makes this robot a first key of its own, registers it with the server, and writes the `fctry`
partition (firmware/brain-core/partitions.csv) with its pairing code, server and that key, in the
namespace the firmware reads (`sandy_id`, main/sandy_identity.c). The app image flashed next to
it is the same retail image for every robot, the one the server also hands out as an update, so
nothing private is ever in a published file. `--out` writes the partition image and skips flashing.

    python3 scripts/provision_brain.py --pair SANDY-8421 --port /dev/cu.usbmodem1101 --seal

Does the whole of a new board, and locks it FOR GOOD: its flash is encrypted, only what the boot
key signed starts, and from then on it is updated over the air only. It takes a board that never
ran (its settings are blank) and that no account holds, so a robot in use is refused twice.
Needs build-retail (idf.py -B build-retail -DSANDY_RETAIL=1 build) and the boot key
(scripts/firmware_keygen.py --boot).

Stopped halfway, the same command goes on from there: the robot's keys wait in
~/.sandy-signing/boards/ until it is finished, and are deleted then.

Needs the ESP-IDF shell (esp-idf-nvs-partition-gen, esptool), and SANDY_FIRMWARE_TOKEN as
scripts/publish_firmware.py does. The server address defaults to the one in
firmware/brain-core/main/secrets.h.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import pathlib
import re
import secrets
import subprocess
import sys
import tempfile

import publish_firmware as release

FW = release.FW
SECRETS = FW / "main" / "secrets.h"
PARTITIONS = FW / "partitions.csv"
RETAIL = release.IMAGE.parent
BOARDS = release.SIGNING_DIR / "boards"
NAMESPACE = "sandy_id"
PAIR_RE = re.compile(r"^[A-Za-z0-9-]{4,23}$")
SERVER_RE = re.compile(r"^wss://([^/]+)/voice$")
# Where main/sandy_nvs.c looks for the key of an encrypted store.
STORE_KEY_BLOCK = "BLOCK_KEY5"


def _known_server() -> str:
    if not SECRETS.exists():
        return ""
    found = re.search(r'#define\s+SANDY_VOICE_WS_URI\s+"([^"\n]*)"', SECRETS.read_text())
    return found.group(1) if found and "YOUR_" not in found.group(1) else ""


def _partition(name: str) -> tuple[int, int]:
    for row in csv.reader(ln for ln in PARTITIONS.read_text().splitlines()
                          if ln.strip() and not ln.lstrip().startswith("#")):
        cells = [c.strip() for c in row]
        if cells and cells[0] == name:
            return int(cells[3], 16), int(cells[4], 16)
    sys.exit(f"no '{name}' partition in {PARTITIONS}")


# ── The robot's keys, kept until it is finished ──

def _board_file(pair: str) -> pathlib.Path:
    return BOARDS / f"{re.sub(r'[^a-z0-9]', '', pair.lower())}.json"


def board_keys(pair: str) -> dict:
    """`first`: the key it signs with until it is paired. `store`: the one its encrypted stores
    are locked with (--seal). Made once, and the same again when a preparation is taken up."""
    path = _board_file(pair)
    if path.exists():
        return json.loads(path.read_text())
    keys = {"first": secrets.token_hex(32), "store": secrets.token_hex(32)}
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(keys, f)
    return keys


def _note_burned(pair: str, keys: dict) -> None:
    """Written before the store key is burned: a board found with one is this one's own."""
    _board_file(pair).write_text(json.dumps({**keys, "burned": True}))


def _register(server: str, pair: str, key: str, replace: bool) -> None:
    base = "https://" + SERVER_RE.match(server).group(1)
    r = release._post(f"{base}/api/firmware/board-key", release._env("SANDY_FIRMWARE_TOKEN"),
                      json.dumps({"pair": pair, "key": key, "replace": replace}).encode(),
                      "application/json")
    if r.get("ok"):
        return
    sys.exit({
        "paired": f"{pair} belongs to an account: it is a robot in use. Nothing was written",
        "exists": f"{pair} was prepared before with another key. Nothing was written. If that "
                  "board is the one in your hand, or is gone, add --replace",
    }.get(r.get("error"), f"the server did not take the robot's key: {r}. Nothing was written"))


# ── What goes on the board ──

def _identity_image(work: pathlib.Path, values: dict, size: int, store_key: str = "") -> pathlib.Path:
    """The fctry partition; encrypted as main/sandy_nvs.c opens it when given ``store_key``."""
    rows, out = work / "fctry.csv", work / "fctry.bin"
    with rows.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["key", "type", "encoding", "value"])
        w.writerow([NAMESPACE, "namespace", "", ""])
        for k, v in values.items():
            w.writerow([k, "data", "string", v])
    how = ["generate"]
    if store_key:
        (work / "store.key").write_bytes(bytes.fromhex(store_key))
        how = ["encrypt", "--keygen", "--key_protect_hmac", "--kp_hmac_inputkey",
               str(work / "store.key"), "--outdir", str(work)]
    # Its output names the keys' files only, but it is not for the screen either.
    subprocess.run([sys.executable, "-m", "esp_idf_nvs_partition_gen", *how,
                    str(rows), out.name if store_key else str(out), hex(size)],
                   check=True, stdout=subprocess.DEVNULL)
    return out


def _tool(tool: str, port: str, *args: str, capture: bool = False) -> str:
    done = subprocess.run([sys.executable, "-m", tool, "--chip", "esp32s3", "--port", port, *args],
                          check=True, text=True, stdout=subprocess.PIPE if capture else None)
    return done.stdout or ""


def lock_state(security_info: str) -> dict:
    """From `esptool get-security-info`: what is already burned into the chip."""
    def on(what: str) -> bool:
        found = re.search(rf"^{what}: (\w+)", security_info, re.M)
        if not found:
            sys.exit(f"esptool did not say whether {what} is on. Nothing was written")
        return found.group(1) == "Enabled"
    block = re.search(rf"^\s*{STORE_KEY_BLOCK} - (.+)$", security_info, re.M)
    return {"boot": on("Secure Boot"), "flash": on("Flash Encryption"),
            "store": block.group(1).strip() if block else ""}


def seal_refused(state: dict, settings: bytes, resumed: bool) -> str:
    """Why this board must not be locked, or "". ``settings`` is its nvs partition as read."""
    if state["boot"] or state["flash"]:
        return "it is locked already"
    if settings.strip(b"\xff"):
        return ("it has settings saved: a robot that has run, not a new board. Only a board that "
                "never ran is locked")
    if state["store"] == "HMAC_UP":
        return "" if resumed else "it has a store key that is not in ~/.sandy-signing/boards"
    if state["store"] != "USER/EMPTY":
        return f"{STORE_KEY_BLOCK} holds something else ({state['store'] or 'unknown'})"
    return ""


def _read_state(port: str) -> dict:
    return lock_state(_tool("esptool", port, "get-security-info", capture=True))


def _refuse_locking(port: str, work: pathlib.Path, resumed: bool) -> dict:
    state = _read_state(port)
    settings = b""
    if not (state["boot"] or state["flash"]):    # a locked one cannot be read, nor need it be
        offset, size = _partition("nvs")
        _tool("esptool", port, "read-flash", hex(offset), hex(size), str(work / "nvs.bin"),
              capture=True)
        settings = (work / "nvs.bin").read_bytes()
    why = seal_refused(state, settings, resumed)
    if why:
        sys.exit(f"this board is not locked: {why}. Nothing was written")
    return state


def _locking_bootloader(work: pathlib.Path) -> bytes:
    """Built here each time and signed here: no folder ever holds one to flash by mistake."""
    build = work / "bootloader"
    subprocess.run(["idf.py", "-B", str(build), "-DSANDY_SEAL=1", f"-DSDKCONFIG={work / 'sdkconfig'}",
                    "-DSDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.seal", "bootloader"],
                   cwd=FW, check=True, stdout=subprocess.DEVNULL)
    return release.boot_signed((build / "bootloader" / "bootloader.bin").read_bytes())


def _retail_parts(work: pathlib.Path) -> list[str]:
    """The retail build's own flash list, without its bootloader and with its app signed."""
    release.refuse_stale(release.IMAGE)
    app = release.IMAGE.read_bytes()
    refused = release.brain_image_refused(app, release._version(),
                                          release._secret_values(FW / "main"))
    if refused:
        sys.exit(f"{release.IMAGE}: {refused}")
    (work / "app.bin").write_bytes(release.boot_signed(app))
    parts = []
    for line in (RETAIL / "flash_args").read_text().splitlines():
        offset, _, name = line.partition(" ")
        if not offset.startswith("0x") or name.startswith("bootloader/"):
            continue
        parts += [offset, str(work / "app.bin" if name == release.IMAGE.name else RETAIL / name)]
    if str(work / "app.bin") not in parts:
        sys.exit(f"{RETAIL / 'flash_args'} does not name {release.IMAGE.name}: build it again")
    return parts


def _seal(a, values: dict, keys: dict, work: pathlib.Path) -> None:
    offset, size = _partition("fctry")
    state = _refuse_locking(a.port, work, bool(keys.get("burned")))
    # Everything that can fail without the board comes first.
    image = _identity_image(work, values, size, keys["store"])
    parts = _retail_parts(work)
    (work / "boot.bin").write_bytes(_locking_bootloader(work))
    print(f"\nThis locks the board on {a.port} as {a.pair}, FOR GOOD. No cable will read it or "
          "write to it again.")
    if input(f"Type {a.pair} to go on: ").strip() != a.pair:
        sys.exit("stopped. Nothing was written")
    _register(values["voice"], a.pair, keys["first"], a.replace)
    if state["store"] != "HMAC_UP":
        _note_burned(a.pair, keys)
        _tool("espefuse", a.port, "--do-not-confirm", "burn-key", STORE_KEY_BLOCK,
              str(work / "store.key"), "HMAC_UP")
    # Emptied first and the bootloader last: until that is there, the board cannot start, and so
    # cannot lock a half-written flash.
    _tool("esptool", a.port, "--after", "no-reset", "erase-flash")
    _tool("esptool", a.port, "--after", "no-reset", "write-flash", *parts, hex(offset), str(image))
    _tool("esptool", a.port, "write-flash", "0x0", str(work / "boot.bin"))
    print("\nIt is encrypting itself now. DO NOT UNPLUG IT and do not press its buttons: cut in "
          "the middle, the board is lost.")
    input("When her face is on the screen, hold BOOT, press RESET, let go of BOOT, then press Enter: ")
    state = _read_state(a.port)
    if not (state["boot"] and state["flash"]):
        sys.exit(f"{a.pair} is NOT locked: secure boot {state['boot']}, flash encryption "
                 f"{state['flash']}. Do not sell it")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--pair", required=True, help="the pairing code on the box")
    ap.add_argument("--voice", help="server (wss://…/voice); default from secrets.h")
    ap.add_argument("--port", help="serial port to flash")
    ap.add_argument("--out", help="write the partition image here instead of flashing")
    ap.add_argument("--replace", action="store_true",
                    help="give a code that was prepared before a new key")
    ap.add_argument("--seal", action="store_true",
                    help="the whole of a new board, locked for good")
    a = ap.parse_args()

    if not PAIR_RE.match(a.pair) or "XXXX" in a.pair:
        sys.exit("the pairing code should look like SANDY-8421")
    server = a.voice or _known_server()
    if not SERVER_RE.match(server):
        sys.exit("no server: pass --voice wss://…/voice or set SANDY_VOICE_WS_URI in secrets.h")
    if a.seal and (a.out or not a.port):
        sys.exit("--seal does a board on --port, never a file")
    if a.seal and not release.BOOT_PUBLIC.exists():
        sys.exit("no boot key yet: scripts/firmware_keygen.py --boot (once, then commit its public half)")
    if not a.port and not a.out:
        sys.exit("--port is required to flash (or pass --out)")

    keys = board_keys(a.pair)
    values = {"pair": a.pair, "voice": server, "hmac": keys["first"]}
    with tempfile.TemporaryDirectory() as tmp:
        work = pathlib.Path(tmp)
        if a.seal:
            _seal(a, values, keys, work)
        else:
            offset, size = _partition("fctry")
            image = _identity_image(work, values, size)
            _register(server, a.pair, keys["first"], a.replace)
            if a.out:
                pathlib.Path(a.out).write_bytes(image.read_bytes())
                print(f"wrote {a.out}: flash it at {hex(offset)}, then delete it (the robot's key is in it)")
            else:
                _tool("esptool", a.port, "write-flash", hex(offset), str(image))
    _board_file(a.pair).unlink()
    print(f"{a.pair}: ready" + (", locked." if a.seal else ". Its identity is read on the next boot."))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except subprocess.CalledProcessError as failed:
        name = failed.cmd[2] if failed.cmd[1] == "-m" else failed.cmd[0]
        sys.exit(f"{name} failed (above). The same command goes on from here")
