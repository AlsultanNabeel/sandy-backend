#!/usr/bin/env python3
"""Sign a firmware build and publish it to the robots.

    python3 scripts/publish_firmware.py --canary 8421 [--rollout 0] [--notes "…"]
        [--news-ar "…" --news-en "…"]   what its owner reads after it installs («شو الجديد»)

Reads the version from main/include/config.h (SANDY_FW_VERSION) and the image
from firmware/brain-core/build-retail/sandy-brain-s3.bin (the sale build). Signs
``sandy-fw|<version>|<size>|<sha256>`` with the private key (ECDSA P-256), checks
the signature against the public key compiled into the firmware — a release the
robots would refuse is caught here, not in the field — and uploads.

The private key is ~/.sandy-signing/firmware-signing-key.pem (outside iCloud, encrypted;
``--key`` names another); its password is asked for. Needs SANDY_API_BASE (e.g.
https://…herokuapp.com) and SANDY_FIRMWARE_TOKEN in the environment (or in
~/.sandy-signing/.sandy-publish.env as KEY=value lines).

Once a robot is prepared for sale with its boot locked (provision_brain.py --seal), it starts
only what the boot key signed: main/boot_pubkey.pem is then in the repo, and every published
image carries that signature too (any other robot ignores it). That needs the ESP-IDF shell.

Widen a release later:
    python3 scripts/publish_firmware.py --rollout-only 0.9.2 --rollout 25

Flash the owner's dev build over the LAN (its /update takes only signed images):
    idf.py -B build-dev -DSANDY_DEV=1 build
    python3 scripts/publish_firmware.py --flash-lan 192.168.1.100
"""

import argparse
import getpass
import hashlib
import io
import json
import os
import pathlib
import re
import sys
import urllib.request
import uuid

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

REPO = pathlib.Path(__file__).resolve().parents[1]
FW = REPO / "firmware" / "brain-core"
# The sale build (idf.py -B build-retail -DSANDY_RETAIL=1 build): LAN upload
# server off. Only this image is ever published — a dev image would hand every
# sold robot an unauthenticated flash port.
IMAGE = FW / "build-retail" / "sandy-brain-s3.bin"
# The owner's dev build (-DSANDY_DEV=1): flashed over the LAN with --flash-lan, never published.
DEV_IMAGE = FW / "build-dev" / "sandy-brain-s3.bin"
# The owner's dev build without secrets.h, for --dev-to (its LAN log, through the server):
#   idf.py -B build-devota -DSANDY_DEV=1 -DSANDY_NO_SECRETS=1 build
DEVOTA_IMAGE = FW / "build-devota" / "sandy-brain-s3.bin"
BOARD_ID = "board-id: sandy-brain-s3"
CONFIG_H = FW / "main" / "include" / "config.h"
PUBLIC = FW / "main" / "fw_pubkey.pem"
# Off the iCloud-synced Desktop, in a folder only the owner can read (the transfer steps).
SIGNING_DIR = pathlib.Path("~/.sandy-signing").expanduser()
DEFAULT_KEY = SIGNING_DIR / "firmware-signing-key.pem"
# The boot key of robots prepared for sale (firmware_keygen.py --boot makes both halves).
BOOT_KEY = SIGNING_DIR / "boot-signing-key.pem"
BOOT_PUBLIC = FW / "main" / "boot_pubkey.pem"
FLASH_SECTOR = 4096
ENV_FILE = SIGNING_DIR / ".sandy-publish.env"

_SECRET_NAME = re.compile(r"PASS|KEY|PAIR|USER|SSID|TOKEN|HOST", re.I)


def _secret_values(sketch: pathlib.Path) -> list:
    """The identity values in the real secrets.h: pairing code, hosts,
    Wi-Fi, keys. Anything that belongs to one robot and not to all."""
    f = sketch / "secrets.h"
    if not f.exists():
        return []
    text = f.read_text()
    pairs = re.findall(r'#define\s+(\w+)\s+"([^"\n]*)"', text)
    pairs += re.findall(r'char\s*\*\s*(\w+)\s*=\s*"([^"\n]*)"', text)
    public_hosts = ("herokuapp.com",)   # the server's address is not a secret
    return [v.encode() for name, v in pairs
            if _SECRET_NAME.search(name) and not name.endswith("HOSTNAME") and len(v) >= 6
            and not v.startswith("YOUR_") and "XXXX" not in v
            and not v.endswith(public_hosts)]


# Strings only a dev brain carries: the remote log task, the LAN upload task and page.
BRAIN_DEV_MARKERS = (b"logsrv\x00", b"http_up\x00", b"Sandy brain-core &middot;")


def brain_image_refused(image: bytes, version: str, secrets: list, dev_ok: bool = False) -> str:
    """Why this brain image must not be published, or "" when it may. ``dev_ok`` is --dev-to's:
    a dev image for one named robot, still never with a secret inside."""
    if image[:1] != b"\xe9":
        return "not an ESP32 app image"
    # The sale build compiles ENABLE_REMOTE out; a dev image would hand every sold
    # robot an unauthenticated flash port and its log on the LAN.
    for marker in BRAIN_DEV_MARKERS:
        if marker in image and not dev_ok:
            return (f"a dev build ({marker.rstrip(bytes(1)).decode()!r} is inside: LAN upload "
                    "or remote log) — build with: idf.py -B build-retail -DSANDY_RETAIL=1 build")
    # A stale build-retail labelled with today's version would install, report the
    # old version, and be offered again for ever.
    if version.encode() + b"\x00" not in image:
        return (f"it was not built from this source: version {version} is not inside "
                "— rebuild build-retail")
    # The sale build compiles secrets.example.h, so one robot's pairing code or keys
    # never ship to all of them. Belt and braces: refuse one that somehow does.
    for secret in secrets:
        if secret in image:
            return ("it contains a value from main/secrets.h — it would be public and "
                    "every robot would take this one's identity. Rebuild build-retail clean.")
    return ""


def stale_options(defaults: str, built: str) -> list:
    """Options sdkconfig.defaults asks for and the build (its config/sdkconfig.cmake) does not
    have: the generated sdkconfig is shared by the build folders and in no repo, so one made
    before a change of the defaults keeps the old options with nothing said."""
    have = dict(re.findall(r'^set\((CONFIG_\w+) "(.*)"\)$', built, re.M))
    asked = (line.split("=", 1) for line in defaults.splitlines() if line.startswith("CONFIG_"))
    return [name for name, value in asked if (have.get(name) or "n") != value.strip().strip('"')]


# Options that write the chip's eFuses, for good, on whatever board the build starts on.
# firmware/brain-core/CMakeLists.txt refuses to build with one; this is the second lock.
BURNING_OPTIONS = ("CONFIG_SECURE_BOOT", "CONFIG_SECURE_FLASH_ENC_ENABLED",
                   "CONFIG_BOOTLOADER_APP_ANTI_ROLLBACK", "CONFIG_NVS_SEC_KEY_PROTECT_USING_HMAC")


def burning_options(built: str) -> list:
    """The options in BURNING_OPTIONS a build (its config/sdkconfig.cmake) has on."""
    have = dict(re.findall(r'^set\((CONFIG_\w+) "(.*)"\)$', built, re.M))
    return [name for name in BURNING_OPTIONS if have.get(name) == "y"]


def refuse_stale(path: pathlib.Path) -> None:
    built = (path.parent / "config" / "sdkconfig.cmake").read_text()
    burning = burning_options(built)
    if burning:
        sys.exit(f"{path}: built with {', '.join(burning)}, which would change every robot it "
                 "reaches for good. Never published")
    stale = stale_options((FW / "sdkconfig.defaults").read_text(), built)
    if stale:
        sys.exit(f"{path}: built without {', '.join(stale)} from sdkconfig.defaults. "
                 "Delete firmware/brain-core/sdkconfig and build again")


def dev_publish_refused(a) -> str:
    """Why --dev-to may not go, or "": one robot by name, rollout 0, no other canary."""
    if not a.dev_to or "," in a.dev_to or not a.dev_to.strip():
        return "--dev-to takes one robot's id, only one robot"
    if a.rollout:
        return "a dev build never goes out by rollout: --rollout must be 0"
    if a.canary and a.canary != a.dev_to:
        return "--dev-to is the canary: drop --canary"
    return ""


def _env(name: str) -> str:
    if os.environ.get(name):
        return os.environ[name].strip()
    if ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == name:
                return v.strip()
    sys.exit(f"missing {name} (environment or {ENV_FILE})")


def _version() -> str:
    m = re.search(r'#define\s+SANDY_FW_VERSION\s+"([^"]+)"', CONFIG_H.read_text())
    if not m:
        sys.exit("SANDY_FW_VERSION not found in config.h")
    return m.group(1)


def _post(url: str, token: str, body: bytes, content_type: str) -> dict:
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": content_type})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read() or b"{}"
        try:
            body = json.loads(raw)
        except ValueError:
            # An error page (Heroku's 503 is HTML): say what came back, not a traceback.
            return {"ok": False, "status": e.code, "body": raw[:300].decode("utf-8", "replace")}
        return {"ok": False, "status": e.code, **(body if isinstance(body, dict) else {})}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--key", help=f"the private key (default {DEFAULT_KEY})")
    ap.add_argument("--rollout", type=int, default=0)
    ap.add_argument("--canary", default="")
    ap.add_argument("--notes", default="")
    ap.add_argument("--news-ar", default="", help="what is new, in his words, on the app's card")
    ap.add_argument("--news-en", default="", help="the same in English (both or neither)")
    ap.add_argument("--rollout-only", metavar="VERSION")
    ap.add_argument("--check", action="store_true",
                    help="run every refusal on build-retail, then stop (no key, no upload)")
    ap.add_argument("--flash-lan", metavar="ROBOT_IP",
                    help="sign build-dev (or --image) and flash it to the robot on the LAN")
    ap.add_argument("--allow-older", action="store_true",
                    help="with --flash-lan: put back a version older than the one she runs")
    ap.add_argument("--image", help=f"the image for --flash-lan (default {DEV_IMAGE})")
    ap.add_argument("--dev-to", metavar="DEVICE_ID",
                    help=f"publish {DEVOTA_IMAGE.parent.name} (dev, no secrets) to this one robot")
    a = ap.parse_args()

    if a.flash_lan:
        return _flash_lan(a)

    if a.check:
        refuse_stale(IMAGE)
        image = IMAGE.read_bytes()
        refused = brain_image_refused(image, _version(), _secret_values(FW / "main"))
        if refused:
            sys.exit(f"{IMAGE}: {refused}")
        print(f"{IMAGE}: {_version()}, {len(image)} bytes — would be published")
        return 0

    if bool(a.news_ar.strip()) != bool(a.news_en.strip()):
        sys.exit("--news-ar and --news-en go together: every robot's owner reads one of them")
    base = _env("SANDY_API_BASE").rstrip("/")
    token = _env("SANDY_FIRMWARE_TOKEN")

    if a.rollout_only:
        r = _post(f"{base}/api/firmware/rollout", token,
                  json.dumps({"version": a.rollout_only, "rollout": a.rollout}).encode(),
                  "application/json")
        print(r)
        return 0 if r.get("ok") else 1

    if not (pathlib.Path(a.key).expanduser() if a.key else DEFAULT_KEY).exists():
        sys.exit(f"no signing key at {a.key or DEFAULT_KEY} — pass --key")
    version = _version()
    path, dev_ok = IMAGE, False
    if a.dev_to:
        refused = dev_publish_refused(a)
        if refused:
            sys.exit(refused)
        path, dev_ok, a.canary = DEVOTA_IMAGE, True, a.dev_to
        a.notes = f"DEV build for {a.dev_to} only, never widen. {a.notes}".strip()
    refuse_stale(path)
    image = path.read_bytes()
    refused = brain_image_refused(image, version, _secret_values(FW / "main"), dev_ok)
    if refused:
        sys.exit(f"{path}: {refused}")
    return _sign_and_upload(a, base, token, version, boot_signed(image))


def boot_signed(image: bytes, ask=lambda: getpass.getpass("boot key password: ")) -> bytes:
    """The image with the boot key's signature after it (ESP-IDF's secure boot v2 block, in a
    sector of its own), or as it is while no robot has its boot locked."""
    if not BOOT_PUBLIC.exists():
        return image
    if not BOOT_KEY.exists():
        sys.exit(f"no boot key at {BOOT_KEY}: robots with a locked boot would refuse this image")
    try:
        from espsecure import generate_signature_block_using_private_key
    except ImportError:
        sys.exit("signing for a locked boot needs esptool: run this from the ESP-IDF shell")
    key = load_signing_key(BOOT_KEY, ask)
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    if public != BOOT_PUBLIC.read_bytes():
        sys.exit(f"{BOOT_KEY} does not match {BOOT_PUBLIC}: a locked boot would refuse this image")
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    image += b"\xff" * (-len(image) % FLASH_SECTOR)
    block = generate_signature_block_using_private_key([io.BytesIO(pem)], image)
    return image + block.ljust(FLASH_SECTOR, b"\xff")


def load_signing_key(path: pathlib.Path, ask=lambda: getpass.getpass("signing key password: ")):
    """The private key, its password asked for when it is encrypted (it should be)."""
    raw = pathlib.Path(path).expanduser().read_bytes()
    try:
        key = serialization.load_pem_private_key(raw, password=None)
        print(f"warning: {path} is not encrypted — encrypt it with a password "
              "(openssl pkey -aes256)", file=sys.stderr)
        return key
    except TypeError:
        pass  # encrypted: needs the password
    try:
        return serialization.load_pem_private_key(raw, password=ask().encode())
    except ValueError:
        sys.exit("wrong password for the signing key")


def _sign(a, version: str, image: bytes) -> tuple:
    """The release signature over the image, checked against the robots' public key."""
    sha = hashlib.sha256(image).hexdigest()
    message = f"sandy-fw|{version}|{len(image)}|{sha}".encode()

    private = load_signing_key(pathlib.Path(a.key) if a.key else DEFAULT_KEY)
    signature = private.sign(message, ec.ECDSA(hashes.SHA256()))

    # The same check the robot will make, against the key built into it.
    public = serialization.load_pem_public_key(PUBLIC.read_bytes())
    try:
        public.verify(signature, message, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        sys.exit("this key does not match main/fw_pubkey.pem — the robots would refuse it")
    return sha, signature


def _flash_lan(a) -> int:
    """POST a signed image to the dev brain's /update, after checking it is the brain."""
    path = pathlib.Path(a.image).expanduser() if a.image else DEV_IMAGE
    if not path.exists():
        sys.exit(f"no image at {path} — build it: idf.py -B build-dev -DSANDY_DEV=1 build")
    if not (pathlib.Path(a.key).expanduser() if a.key else DEFAULT_KEY).exists():
        sys.exit(f"no signing key at {a.key or DEFAULT_KEY} — pass --key")
    image = path.read_bytes()
    if image[:1] != b"\xe9":
        sys.exit(f"{path}: not an ESP32 app image")
    url = f"http://{a.flash_lan}"
    try:
        with urllib.request.urlopen(url + "/", timeout=10) as r:
            page = r.read().decode("utf-8", "replace")
    except OSError as e:
        sys.exit(f"{url}: no answer ({e}) — is it a dev build on this network?")
    if BOARD_ID not in page:
        sys.exit(f"{url} is not a Sandy brain ({BOARD_ID!r} missing from its page)")
    version = _version()
    sha, signature = _sign(a, version, image)
    req = urllib.request.Request(url + "/update", data=image, method="POST", headers={
        "Content-Type": "application/octet-stream",
        "X-Sandy-Version": version, "X-Sandy-Signature": signature.hex(),
        **({"X-Sandy-Allow-Older": "1"} if a.allow_older else {})})
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            print(r.read().decode("utf-8", "replace").strip())
    except urllib.error.HTTPError as e:
        sys.exit(f"refused: HTTP {e.code} {e.read()[:200].decode('utf-8', 'replace')}")
    except OSError as e:
        sys.exit(f"upload failed: {e}")
    print(f"brain {version}, {len(image)} bytes, sha256 {sha[:16]}… flashed to {a.flash_lan}")
    return 0


def _sign_and_upload(a, base: str, token: str, version: str, image: bytes) -> int:
    sha, signature = _sign(a, version, image)

    boundary = uuid.uuid4().hex
    parts = []
    for name, value in (("version", version),
                        ("signature", signature.hex()),
                        ("rollout", str(a.rollout)), ("canary", a.canary),
                        ("notes", a.notes),
                        ("news_ar", a.news_ar), ("news_en", a.news_en)):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
                     f"\r\n\r\n{value}\r\n".encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="image"; '
                 f'filename="fw.bin"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode()
                 + image + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    r = _post(f"{base}/api/firmware/publish", token, b"".join(parts),
              f"multipart/form-data; boundary={boundary}")
    print(f"brain {version}, {len(image)} bytes, sha256 {sha[:16]}…")
    print(r)
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
