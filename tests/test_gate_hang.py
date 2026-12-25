"""A test that never ends is stopped, and the gate says which one and where it waits
(pytest.ini, tests/conftest.py, `checks._hang`)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts/gate"))

import checks  # noqa: E402
import core  # noqa: E402


def _ctx(root: Path = REPO) -> core.Context:
    return core.Context(root=root, level="fast", changed=None, touched=frozenset(core.AREAS), ci=False, base=None)


def _write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)


HANGS = {
    "a test": ("import threading\n\n\ndef held():\n    threading.Event().wait()\n\n\n"
               "def test_ok():\n    pass\n\n\ndef test_waits():\n    held()\n",
               "test_waits hangs", "tests/test_h.py:5 in held"),
    "a thread a test left": ("import threading\nfrom concurrent.futures import ThreadPoolExecutor\n\n\n"
                             "def held():\n    threading.Event().wait()\n\n\n"
                             "def test_leaves():\n    ThreadPoolExecutor(1).submit(held)\n",
                             "the run hangs outside a test", "tests/test_h.py:6 in held"),
}


@pytest.mark.parametrize("what", HANGS)
def test_a_test_that_never_ends_is_stopped_and_named(tmp_path, what):
    """A run on GitHub sat for fifty minutes in the tests and could not say in which one."""
    body, says, waits = HANGS[what]
    conftest = (REPO / "tests/conftest.py").read_text()
    guard = conftest[conftest.index("# How long the process"):conftest.index("\n\n\n@pytest.fixture")]
    _write(tmp_path, {
        "pytest.ini": (REPO / "pytest.ini").read_text().replace("faulthandler_timeout = 300",
                                                                "faulthandler_timeout = 1"),
        "tests/conftest.py": "import faulthandler\nimport os\n\nimport pytest\n\n"
                             + guard.replace("_END_S = 120", "_END_S = 1") + "\n",
        "tests/test_h.py": body})
    ctx = _ctx(tmp_path)
    code, out = core.run_tool(ctx, [sys.executable, "-m", "pytest", "-q", "tests/"], timeout=60)
    found = checks._hang(ctx, out)
    assert code and found and says in found.message and waits in found.message, out


def test_what_a_tool_wrote_before_its_time_ran_out_is_kept():
    code, out = core.run_tool(_ctx(), [sys.executable, "-c", "import time; print('so far', flush=True); time.sleep(30)"],
                              timeout=2)
    assert code == 124 and "so far" in out


def test_a_run_that_does_not_hang_names_no_test():
    assert checks._hang(_ctx(), "....\n4 passed in 0.1s\n") is None
