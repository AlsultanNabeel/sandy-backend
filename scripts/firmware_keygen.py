#!/usr/bin/env python3
"""Create the firmware signing key pair — once, ever.

The PRIVATE key signs every release and must never enter the repository or the
server: whoever holds it can install anything on every robot. Keep a backup
somewhere safe (a password manager, an encrypted USB stick). Losing it means no
robot in the field can be updated without a cable.

The PUBLIC key is compiled into the firmware (main/fw_pubkey.pem) and is what a
robot checks every release against.

    python3 scripts/firmware_keygen.py ~/.sandy-signing/firmware-signing-key.pem

The boot key is a second pair, made once before the first robot is prepared for sale with its
boot locked (provision_brain.py --seal): such a robot starts only what this key signed.

    python3 scripts/firmware_keygen.py --boot ~/.sandy-signing/boot-signing-key.pem

Encrypt either one afterwards: openssl pkey -aes256 -in KEY -out KEY.new && mv KEY.new KEY
"""

import os
import pathlib
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa

REPO = pathlib.Path(__file__).resolve().parents[1]
PUBLIC = REPO / "firmware" / "brain-core" / "main" / "fw_pubkey.pem"
BOOT_PUBLIC = PUBLIC.with_name("boot_pubkey.pem")


def main() -> int:
    boot = sys.argv[1:2] == ["--boot"]
    paths = sys.argv[2:] if boot else sys.argv[1:]
    if len(paths) != 1 or paths[0].startswith("-"):
        print(__doc__)
        return 2
    private = pathlib.Path(paths[0]).expanduser()
    public = BOOT_PUBLIC if boot else PUBLIC
    # The boot key's public half is in the repo only once there is one: a second would orphan
    # every robot locked to the first, wherever that one's private half is kept.
    taken = private if private.exists() else public if boot and public.exists() else None
    if taken:
        print(f"refusing: {taken} already exists — a second key would orphan every "
              "robot that trusts the first")
        return 1
    private.parent.mkdir(parents=True, exist_ok=True)
    # RSA 3072 is the one kind the ESP32-S3's boot ROM checks.
    key = (rsa.generate_private_key(public_exponent=65537, key_size=3072) if boot
           else ec.generate_private_key(ec.SECP256R1()))
    fd = os.open(private, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(key.private_bytes(serialization.Encoding.PEM,
                                  serialization.PrivateFormat.PKCS8,
                                  serialization.NoEncryption()))
    public.write_bytes(key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    print(f"private key: {private}  (back it up; never commit it)")
    print(f"public key:  {public}  (commit this; the robots are checked against it)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
