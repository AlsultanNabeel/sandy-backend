"""Make the browser-use wheel the server installs (``cloud/vendor``): 0.13.14 from PyPI, its code
byte for byte, with the pins that held back security fixes loosened.

browser-use 0.13.14 is the last of its line and names one exact version of nearly all it needs, so
pip refuses the fixed pillow, pypdf, anyio and mcp beside it. Its command line's browser-harness
holds pillow back the same way; nothing the server imports uses it, so it is no longer asked for. 1.x is no way out for the server: its
agent writes Python and runs it on this machine, driven by the page it reads, and that Python can
read the server's own environment (its MIGRATING.md, «Trust model»). So only the list of what it
needs changes here, and the version says so (``+sandy.1``).

    python3 scripts/vendor_browser_use.py

It downloads the wheel by its hash and writes the same bytes every time. To loosen another pin, add
it to ``LOOSENED``, raise ``LABEL`` (requirements.txt and `browser_job.PROVEN` name it), run this and
the suite, and commit the new wheel in place of the old.
"""

from __future__ import annotations

import base64
import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

VERSION = "0.13.14"
LABEL = "sandy.1"
URL = ("https://files.pythonhosted.org/packages/a0/4f/38a786733ed276b361890893687f90829d6d979ae0d06fdaa2124ab4f974/"
       f"browser_use-{VERSION}-py3-none-any.whl")
SHA256 = "0023721820b32a71f209955960eb771f7683cde4ddc2071f36b1641b04925095"
# Each held back a fix: from the first version with every known high hole closed. None: not needed.
LOOSENED = {
    "browser-harness==0.1.13": None,
    "anyio==4.12.1": "anyio>=4.14.2",
    "mcp==2.1.1": "mcp>=2.2.0",
    "pillow==12.3.0": "pillow>=13.0.0",
    "pypdf==6.16.2": "pypdf>=7.2.0",
}
VENDOR = Path(__file__).resolve().parents[1] / "cloud/vendor"
OLD_INFO, NEW_INFO = f"browser_use-{VERSION}.dist-info/", f"browser_use-{VERSION}+{LABEL}.dist-info/"


def loosened(metadata: str) -> str:
    """The wheel's METADATA with its version labelled and the pins of `LOOSENED` replaced or dropped."""
    head, gap, readme = metadata.partition("\n\n")
    swaps = {f"Version: {VERSION}": f"Version: {VERSION}+{LABEL}",
             **{f"Requires-Dist: {was}": now and f"Requires-Dist: {now}" for was, now in LOOSENED.items()}}
    lines = head.split("\n")
    missing = [was for was in swaps if lines.count(was) != 1]
    if missing:
        raise ValueError(f"not in the wheel's METADATA: {missing}")
    kept = [swaps.get(line, line) for line in lines]
    return "\n".join(line for line in kept if line is not None) + gap + readme


def remade(wheel: bytes) -> bytes:
    """The wheel from PyPI (``wheel``) with only its METADATA changed, and the RECORD that follows."""
    if hashlib.sha256(wheel).hexdigest() != SHA256:
        raise ValueError("this is not the wheel PyPI published")
    out, record = io.BytesIO(), []
    with zipfile.ZipFile(io.BytesIO(wheel)) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        def add(name: str, body: bytes) -> None:
            entry = zipfile.ZipInfo(name, (2020, 2, 2, 0, 0, 0))
            entry.compress_type, entry.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            new.writestr(entry, body)
        for name in old.namelist():
            body = old.read(name)
            if name == OLD_INFO + "RECORD":
                continue
            if name == OLD_INFO + "METADATA":
                body = loosened(body.decode()).encode()
            name = name.replace(OLD_INFO, NEW_INFO, 1)
            add(name, body)
            digest = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).rstrip(b"=").decode()
            record.append(f"{name},sha256={digest},{len(body)}")
        add(NEW_INFO + "RECORD", ("\n".join([*record, NEW_INFO + "RECORD,,"]) + "\n").encode())
    return out.getvalue()


def main() -> int:
    with urllib.request.urlopen(URL, timeout=60) as answer:  # nosec B310 (a fixed https URL)
        wheel = remade(answer.read())
    VENDOR.mkdir(parents=True, exist_ok=True)
    path = VENDOR / f"browser_use-{VERSION}+{LABEL}-py3-none-any.whl"
    path.write_bytes(wheel)
    print(f"{path.relative_to(VENDOR.parents[1])}: {len(wheel)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
