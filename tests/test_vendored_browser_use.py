"""The browser-use the server installs (`scripts/vendor_browser_use.py`) is PyPI's 0.13.14, every file
of code as published, asking only for libraries whose known high holes are closed."""
from __future__ import annotations

import base64
import hashlib
import importlib.metadata as md
import importlib.util
import zipfile
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
WHEELS = sorted((ROOT / "cloud/vendor").glob("*.whl"))
# Of «name sha256» over every file outside .dist-info in the wheel PyPI published (0023721820b3...).
CODE = "cef0632dbca63adbaf20ac95023bd6451925acb9621f6a066a3e3c077fd773f6"


def _script():
    spec = importlib.util.spec_from_file_location("vendor_browser_use", ROOT / "scripts/vendor_browser_use.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _needs(metadata: str) -> dict:
    found = {}
    for line in metadata.split("\n\n")[0].splitlines():
        if line.startswith("Requires-Dist: "):
            one = Requirement(line.removeprefix("Requires-Dist: "))
            if one.marker is None or "extra" not in str(one.marker):
                found[canonicalize_name(one.name)] = str(one.specifier)
    return found


def test_there_is_one_and_it_is_the_one_installed():
    script = _script()
    label = f"{script.VERSION}+{script.LABEL}"
    assert [w.name for w in WHEELS] == [f"browser_use-{label}-py3-none-any.whl"]
    assert md.version("browser-use") == label


def test_its_code_is_what_pypi_published_byte_for_byte():
    with zipfile.ZipFile(WHEELS[0]) as wheel:
        code = "\n".join(f"{name} {hashlib.sha256(wheel.read(name)).hexdigest()}"
                         for name in sorted(wheel.namelist()) if ".dist-info/" not in name)
    assert hashlib.sha256(code.encode()).hexdigest() == CODE


def test_its_record_is_true():
    """pip installs by RECORD: every file is in it, with its own hash and size."""
    with zipfile.ZipFile(WHEELS[0]) as wheel:
        record = next(n for n in wheel.namelist() if n.endswith(".dist-info/RECORD"))
        rows = dict(line.split(",", 1) for line in wheel.read(record).decode().splitlines())
        assert sorted(rows) == sorted(wheel.namelist()) and rows.pop(record) == ","
        for name, said in rows.items():
            body = wheel.read(name)
            digest = base64.urlsafe_b64encode(hashlib.sha256(body).digest()).rstrip(b"=").decode()
            assert said == f"sha256={digest},{len(body)}", name


def test_it_no_longer_holds_back_a_fix():
    with zipfile.ZipFile(WHEELS[0]) as wheel:
        needs = _needs(wheel.read(next(n for n in wheel.namelist() if n.endswith("/METADATA"))).decode())
    for was, now in _script().LOOSENED.items():
        name = canonicalize_name(Requirement(was).name)
        assert needs.get(name) == (now and str(Requirement(now).specifier)), name


def test_the_script_takes_only_the_wheel_pypi_published():
    with pytest.raises(ValueError, match="PyPI"):
        _script().remade(b"something else")


def test_the_script_says_when_a_pin_is_not_there_to_loosen():
    with pytest.raises(ValueError, match="pillow"):
        _script().loosened("Name: browser-use\nVersion: 0.13.14\n\nreadme")
