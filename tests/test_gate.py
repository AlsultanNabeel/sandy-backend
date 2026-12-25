"""The gate catches each kind of fault it is there for (scripts/gate).

Each test builds a throwaway repository with a copy of the gate, commits a clean base as main,
plants one fault and runs `gate fast` the way the pre-push hook does. A check that cannot run
here (a tool missing) must say blocked, never passed.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts/gate"))

import checks  # noqa: E402
import core  # noqa: E402
import debt  # noqa: E402

STATUSES = (core.NEEDS_ROBOT, core.PASSED, core.FAILED, core.SKIPPED, core.BLOCKED)

_BASE = {
    "cloud/app/__init__.py": "",
    "cloud/app/thing.py": "def used():\n    return 1\n",
    "tests/test_thing.py": "from app.thing import used\n\n\ndef test_used():\n    assert used() == 1\n",
    "tests/contracts/__init__.py": "",
    "tests/contracts/test_thing_shape.py": "from app.thing import used\n\n\ndef test_its_shape():\n"
                                          "    assert isinstance(used(), int)\n",
    "pytest.ini": "[pytest]\ntestpaths = tests\npythonpath = . cloud\n",
    "firmware/brain-core/main/a.c": "static int helper(void) { return 1; }\n\n"
                                    "void app_main(void) { helper(); }\n",
    "ios/SandyApp/A.swift": "struct Thing {}\n\nlet thing = Thing()\n",
    "README.md": "# a copy\n",
}


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=gate", "-c", "user.email=gate@example.invalid",
                           *args], cwd=root, check=True, capture_output=True, text=True).stdout


def _write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


@pytest.fixture
def copy(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    shutil.copytree(REPO / "scripts/gate", root / "scripts/gate",
                    ignore=shutil.ignore_patterns("__pycache__", "baseline.json"))
    for name in ("ruff.toml", "requirements-dev.txt", ".swiftlint.yml"):
        shutil.copy(REPO / name, root / name)
    if (REPO / ".gate-tools").is_dir():
        (root / ".gate-tools").symlink_to(REPO / ".gate-tools")
    _write(root, _BASE)
    (root / ".gitignore").write_text(".gate-tools\n__pycache__/\n")
    _git(root, "init", "-q", "-b", "main")
    assert _gate(root, "baseline", "--init").returncode == 0
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    _git(root, "checkout", "-qb", "change")
    return root


def _gate(root: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(root / "scripts/gate"), *args], cwd=root,
                          capture_output=True, text=True, timeout=600,
                          env={**os.environ, **env} if env else None)


def _fast(root: Path) -> tuple[int, dict[str, str], str]:
    run = _gate(root, "fast", "--base", "main")
    got = {}
    for line in run.stdout.splitlines():
        for status in STATUSES:
            if line.startswith(status + " "):
                got[line[len(status):].strip().split("  ")[0]] = status
    return run.returncode, got, run.stdout


def _caught(root: Path, check: str, where: str) -> None:
    code, got, out = _fast(root)
    if got.get(check) == core.BLOCKED:
        pytest.skip(f"{check} is blocked here: {out}")
    assert got.get(check) == core.FAILED, out
    assert code == 1, out
    assert where in out, out


def test_a_clean_change_passes(copy: Path):
    _write(copy, {"cloud/app/thing.py": "def used():\n    return 1  # still one\n"})
    code, got, out = _fast(copy)
    assert code == 0, out
    assert core.FAILED not in got.values(), out


def test_a_committed_secret(copy: Path):
    _write(copy, {".env": "KEY=1\n"})
    _caught(copy, "repo: no secrets in the tree", ".env")


# Shaped like a cloud key, made here so this file holds none.
_KEY = "AKIA" + "Q7RW2M4KZ8XN3VJD"
_NAMED_VALUE = "Qm7" + "vR2xK9pL4wZt8"   # built, so no literal here looks like a secret


def test_a_secret_in_a_files_words_is_named_and_never_printed(copy: Path):
    _write(copy, {"cloud/app/settings.py": f'REGION = "eu"\nAWS = "{_KEY}"\n'})
    _caught(copy, "repo: no secrets in the tree", "cloud/app/settings.py:2: an AWS access key")
    assert _KEY not in _fast(copy)[2]


def test_a_secret_taken_out_again_is_still_in_the_history(copy: Path):
    _commit(copy, {"cloud/app/settings.py": f'AWS = "{_KEY}"\n'}, "settings")
    _commit(copy, {"cloud/app/settings.py": 'AWS = ""\n'}, "settings without it")
    run = _gate(copy, "security", "--base", "main")
    assert run.returncode == 1, run.stdout
    assert "failed           repo: no secrets in the history" in run.stdout, run.stdout
    assert "cloud/app/settings.py" in run.stdout and _KEY not in run.stdout


def test_a_raised_baseline(copy: Path):
    path = copy / "scripts/gate/baseline.json"
    data = debt.load(path)
    data["size"]["cloud/app/thing.py"] = 5000
    path.write_text(debt.dump(data))
    _caught(copy, "repo: the baseline only shrinks", "cloud/app/thing.py 0 -> 5000")


def test_a_file_grown_too_big(copy: Path):
    _write(copy, {"cloud/app/big.py": "".join(f"value_{n} = {n}\n" for n in range(900))})
    _caught(copy, "repo: no file grows too big", "cloud/app/big.py: 900 lines, over 800")


def test_repeated_code(copy: Path):
    body = "".join(f"    total_{n} = compute_something_long(argument_{n}, other_{n})\n"
                   for n in range(10))
    _write(copy, {"cloud/app/one.py": f"def first():\n{body}",
                  "cloud/app/two.py": f"def second():\n{body}",
                  "tests/test_one.py": "from app.one import first\nfrom app.two import second\n"})
    _caught(copy, "repo: no new repeated code", "a copy of cloud/app/")


@pytest.mark.parametrize("path,text,name", [
    ("cloud/app/thing.py", "def used():\n    return 1\n\n\ndef never_called():\n    return 2\n",
     "never_called"),
    ("ios/SandyApp/B.swift", "struct Forgotten {}\n", "Forgotten"),
    ("firmware/brain-core/main/a.c", "static int helper(void) { return 1; }\n"
     "static int orphan(void) { return 2; }\n\nvoid app_main(void) { helper(); }\n", "orphan"),
])
def test_unused_code(copy: Path, path: str, text: str, name: str):
    _write(copy, {path: text})
    _caught(copy, "repo: no new unused code", f"'{name}' is defined and never used")


def test_a_private_value_in_a_log_line_is_named_and_never_printed(copy: Path):
    _write(copy, {"cloud/app/thing.py": (
        "import logging\n\nlogger = logging.getLogger(__name__)\n\n\n"
        "def used(row, reply, answer, text):\n"
        "    logger.info(\"[thing] %s\", row[\"prompt\"])\n"
        "    logger.info(\"[thing] %s\", row.get(\"text\"))\n"
        "    logger.info(f\"[thing] {row.email}\")\n"
        "    logger.info(\"[thing] \" + str(reply).strip())\n"
        "    logger.info(\"[thing] %s %d\", type(answer).__name__, len(text))\n"
        "    logger.info(\"[thing] %d\", row.said)  # gate: not private, a count\n"
        "    return 1\n")})
    _caught(copy, "server: nothing private in a log line", "cloud/app/thing.py:8: a logger is given 'text'")
    out = _fast(copy)[2]
    assert "cloud/app/thing.py:9: a logger is given 'email'" in out
    assert "cloud/app/thing.py:7: a logger is given 'prompt'" in out
    assert "cloud/app/thing.py:10: a logger is given 'reply'" in out
    assert "thing.py:11" not in out and "thing.py:12" not in out


def test_a_lint_error(copy: Path):
    _write(copy, {"cloud/app/thing.py": "import os\n\n\ndef used():\n    return 1\n"})
    _caught(copy, "server: ruff", "cloud/app/thing.py:1")


def test_an_unsafe_call(copy: Path):
    _write(copy, {"cloud/app/thing.py": "def used(text='1'):\n    return eval(text)\n"})
    _caught(copy, "server: bandit", "cloud/app/thing.py:2")


def test_a_failing_test(copy: Path):
    _write(copy, {"cloud/app/thing.py": "def used():\n    return 2\n"})
    _caught(copy, "server: tests", "tests/test_thing.py:5")


def _commit(root: Path, files: dict[str, str], message: str) -> None:
    _write(root, files)
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", message)


def test_a_fix_with_no_test(copy: Path):
    _commit(copy, {"cloud/app/thing.py": "def used():\n    return 1 or 0\n"},
            "Fix the empty reply after a yes")
    _caught(copy, "repo: a fix carries its test", "says it fixes a bug and changes no test")


@pytest.mark.parametrize("files,message", [
    ({"cloud/app/thing.py": "def used():\n    return 1 or 0\n",
      "tests/test_thing.py": "from app.thing import used\n\n\ndef test_used():\n"
                             "    assert used() == 1 and used()\n"}, "Fix the empty reply"),
    ({"cloud/app/thing.py": "def used():\n    return 1 or 0\n"},
     "Fix the empty reply\n\nNo-test: only the robot shows it, on the board check list"),
    ({"README.md": "# a copy, spelled right\n"}, "Fix a typo in the readme"),
    ({"cloud/app/thing.py": "def used():\n    return 1 or 0\n"},
     "The wait is a fixed second again"),
    # The gate's own records are numbers, not code: raising one after a fix elsewhere needs no test.
    ({"scripts/gate/baseline.json": '{"size": {}}\n', "scripts/gate/speed.json": "{}\n",
      "scripts/gate/vuln_exceptions.json": "{}\n"}, "The limit rises to what the voice-call fix made it"),
])
def test_a_fix_that_carries_its_test_or_its_reason(copy: Path, files, message):
    _commit(copy, files, message)
    ctx = core.Context(root=copy, level="fast", changed=[], touched=frozenset(core.AREAS),
                       ci=False, base="main")
    assert checks.fixes_carry_a_test(ctx).status == core.PASSED


def test_a_fix_to_the_gate_itself_still_carries_its_test(copy: Path):
    """Only the record files are let off: any other file under scripts/ is code."""
    _commit(copy, {"scripts/gate/baseline.json": '{"size": {}}\n',
                   "scripts/gate/helper.py": "LIMIT = 2\n"}, "Fix the size limit's reading")
    ctx = core.Context(root=copy, level="fast", changed=[], touched=frozenset(core.AREAS),
                       ci=False, base="main")
    assert checks.fixes_carry_a_test(ctx).status == core.FAILED


def test_a_reason_line_must_say_something(copy: Path):
    _commit(copy, {"cloud/app/thing.py": "def used():\n    return 1 or 0\n"},
            "Fix the empty reply\n\nNo-test: ")
    ctx = core.Context(root=copy, level="fast", changed=[], touched=frozenset(core.AREAS),
                       ci=False, base="main")
    assert checks.fixes_carry_a_test(ctx).status == core.FAILED


def test_c_used_before_declared(copy: Path):
    _write(copy, {"firmware/brain-core/main/a.c": "void app_main(void) { helper(); }\n\n"
                                                  "static int helper(void) { return 1; }\n"})
    _caught(copy, "robot: declaration order (C)", "firmware/brain-core/main/a.c:1")


def test_a_swift_crash(copy: Path):
    _write(copy, {"ios/SandyApp/A.swift": "struct Thing {}\n\nlet thing = Thing()\n"
                                          "let number = Int(\"1\")!\n"})
    _caught(copy, "app: SwiftLint", "ios/SandyApp/A.swift:4")


def test_only_what_the_change_touches_runs(copy: Path):
    _write(copy, {"firmware/brain-core/main/a.c": "static int helper(void) { return 1; }\n\n"
                                                  "void app_main(void) { helper(); helper(); }\n"})
    code, got, out = _fast(copy)
    assert code == 0, out
    assert got["robot: declaration order (C)"] == core.PASSED
    assert got["app: SwiftLint"] == core.SKIPPED
    assert got["server: tests"] == core.SKIPPED, out         # no test reads a.c


def test_a_path_it_cannot_place_runs_everything():
    assert core.areas_of("somewhere/new.thing") == frozenset(core.AREAS)
    assert core.areas_of("README.md") == {"repo"}
    assert core.areas_of("ios/SandyApp/A.swift") == {"app", "repo"}
    assert core.touched_areas(None) == frozenset(core.AREAS)


def _ctx(level: str = "fast", ci: bool = False) -> core.Context:
    return core.Context(root=REPO, level=level, changed=None, touched=frozenset(core.AREAS),
                        ci=ci, base=None)


def test_blocked_and_skipped_are_never_passed(capsys):
    stub = [core.Check("needs a tool", frozenset({"repo"}), checks.FAST_FULL,
                       lambda ctx: core.Result(core.BLOCKED, "no tool")),
            core.Check("another area", frozenset({"app"}), checks.FAST_FULL,
                       lambda ctx: core.Result(core.PASSED))]
    ctx = _ctx()
    ctx.touched = frozenset({"repo"})
    counts = core.run_checks(stub, ctx, None)
    assert counts[core.PASSED] == 0
    assert counts[core.BLOCKED] == 1 and counts[core.SKIPPED] == 1
    assert "1 skipped, 1 blocked" in capsys.readouterr().out


def test_a_broken_check_fails():
    def broken(ctx):
        raise RuntimeError("boom")
    counts = core.run_checks([core.Check("broken", frozenset({"repo"}), checks.FAST_FULL, broken)],
                             _ctx(), None)
    assert counts[core.FAILED] == 1


def test_a_missing_tool_is_blocked(monkeypatch):
    monkeypatch.setattr(checks.tools, "idf_command", lambda: None)
    monkeypatch.setattr(checks.tools, "swiftlint", lambda: None)
    assert checks.robot_build(_ctx("full")).status == core.BLOCKED
    assert checks.swiftlint(_ctx()).status == core.BLOCKED
    assert checks.robot_on_board(_ctx("full")).status == core.NEEDS_ROBOT


def test_the_baseline_never_goes_up():
    old = {"size": {"a.py": 900}, "duplicates": {}, "unused": ["a.py::x"], "swiftlint": {}}
    now = {"size": {"a.py": 950, "b.py": 820}, "duplicates": {}, "unused": [], "swiftlint": {}}
    assert debt.tightened(old, now) == {"size": {"a.py": 900}, "duplicates": {}, "unused": [],
                                        "swiftlint": {}}
    assert debt.grown(old, now) == ["size: a.py 900 -> 950", "size: b.py 0 -> 820"]


def test_the_hook_lets_a_branch_with_no_gate_push(tmp_path: Path):
    _git(tmp_path, "init", "-q")
    run = subprocess.run(["sh", str(REPO / ".githooks/pre-push")], cwd=tmp_path, input="",
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0
    assert "no gate" in run.stdout


def test_inside_a_hook_the_gate_reads_its_own_folder_not_the_repo_git_names(copy: Path, tmp_path: Path):
    """24 Dec 2026: git runs a hook with GIT_DIR naming the repo that pushes, and every git the
    gate and its tests started acted on that repo: the tests' throwaway repo marked the real one
    bare and committed onto the branch being pushed."""
    other = tmp_path / "other"
    other.mkdir()
    _write(other, {"README.md": "# other\n"})
    _git(other, "init", "-q", "-b", "main")
    _git(other, "add", "-A")
    _git(other, "commit", "-qm", "other")
    _write(other, {"cloud/app/more.py": "x = 1\n"})
    _git(other, "checkout", "-qb", "change")
    _git(other, "add", "-A")
    _git(other, "commit", "-qm", "server change")
    before = _git(other, "rev-parse", "HEAD")
    run = _gate(copy, "touched", "server", "--base", "main", env={"GIT_DIR": str(other / ".git")})
    assert run.stdout.strip() == "false", "the gate read the repo GIT_DIR names: " + run.stdout + run.stderr
    assert _git(other, "rev-parse", "HEAD") == before


def test_what_the_gate_starts_never_sees_the_hooks_repo(monkeypatch, tmp_path: Path):
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")
    mine = tmp_path / "mine"
    mine.mkdir()
    _git(mine, "init", "-q")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / ".git/index"))
    core.leave_the_hooks_repo()
    assert "GIT_DIR" not in os.environ and "GIT_INDEX_FILE" not in os.environ
    code, out = core.run_tool(_ctx(), ["git", "rev-parse", "--absolute-git-dir"], cwd=mine)
    assert code == 0 and Path(out.strip()).resolve() == (mine / ".git").resolve(), out


def test_a_file_deleted_but_not_yet_removed_from_git_breaks_no_check(copy: Path):
    (copy / "firmware/brain-core/main/a.c").unlink()
    assert "firmware/brain-core/main/a.c" not in core.tracked_files(copy)
    ctx = core.Context(root=copy, level="fast", changed=None, touched=frozenset(core.AREAS),
                       ci=False, base="main", python=sys.executable)
    result = checks.c_declaration_order(ctx)
    assert result.status == core.PASSED, result


def test_the_hook_stops_a_failing_push(copy: Path):
    _write(copy, {".env": "KEY=1\n"})
    shutil.copytree(REPO / ".githooks", copy / ".githooks")
    sha = _git(copy, "rev-parse", "main").strip()
    run = subprocess.run(["sh", ".githooks/pre-push"], cwd=copy, capture_output=True, text=True,
                         input=f"refs/heads/change {sha} refs/heads/change {sha}\n", timeout=600,
                         env={**os.environ, "SANDY_PYTHON": sys.executable})
    assert run.returncode == 1, run.stdout + run.stderr
    assert "the push is stopped" in run.stdout


def test_a_skip_is_named_and_fails_in_ci(copy: Path):
    _write(copy, {"tests/test_thing.py": "import pytest\n\nfrom app.thing import used\n\n\n"
                                         "def test_used():\n    assert used() == 1\n\n\n"
                                         "def test_later():\n    pytest.skip('no oven here')\n"})
    ctx = core.Context(root=copy, level="fast", changed=None, touched=frozenset(core.AREAS),
                       ci=False, base="main", python=sys.executable)
    here = checks.server_tests(ctx)
    assert here.status == core.PASSED and "1 no oven here" in here.detail, here
    ctx.ci = True
    ci = checks.server_tests(ctx)
    assert ci.status == core.FAILED, ci
    assert any(f.path == "tests/test_thing.py" and f.line == 11 for f in ci.findings), ci.findings


def test_the_coverage_floor_counts_every_process(copy: Path, monkeypatch):
    monkeypatch.setenv("SANDY_GATE_PARALLEL", "1")
    # Two halves of one module, each run by a test file of its own, so by two processes: kept
    # apart, each process saw about half of it and the floor would fail; added up, all of it.
    half = "".join(f"    n{i} = {i}\n" for i in range(20))
    _write(copy, {"cloud/app/halves.py": f"def first():\n{half}    return 1\n\n\n"
                                          f"def second():\n{half}    return 2\n",
                  "tests/test_first.py": "from app.halves import first\n\n\ndef test_first():\n"
                                         "    assert first() == 1\n",
                  "tests/test_second.py": "from app.halves import second\n\n\ndef test_second():\n"
                                          "    assert second() == 2\n"})
    ctx = core.Context(root=copy, level="full", changed=None, touched=frozenset(core.AREAS),
                       ci=False, base="main", python=sys.executable)
    result = checks.server_tests(ctx)
    assert result.status == core.PASSED and "3 passed" in result.detail, result
    assert 'line-rate="1"' in (copy / "coverage.xml").read_text(), "a process's coverage was lost"


def test_the_server_tests_run_in_order_unless_the_switch_says_parallel(monkeypatch):
    ran = []
    monkeypatch.delenv("SANDY_GATE_PARALLEL", raising=False)
    monkeypatch.setattr(checks, "run_tool", lambda ctx, cmd, **kw: ran.append(cmd) or (0, "3 passed in 1.0s"))
    monkeypatch.setattr(checks.tools, "python_tool_problem", lambda *a, **k: None)
    monkeypatch.setattr(checks, "tests_for", lambda ctx: None)
    for level in ("fast", "full"):
        ran.clear()
        assert checks.server_tests(_ctx(level)).status == core.PASSED
        tests = next(c for c in ran if "tests/" in c)
        assert "-n" not in tests and not any("xdist" in " ".join(c) for c in ran), tests


def test_the_server_tests_run_in_four_processes_a_file_to_each(monkeypatch):
    ran = []
    monkeypatch.setenv("SANDY_GATE_PARALLEL", "1")

    def run(ctx, cmd, **kw):
        ran.append(cmd)
        if "-c" in cmd:
            return 0, checks.tools.pinned_python("pytest-xdist") + "\n"
        return 0, "3 passed, 1 skipped in 1.0s"
    monkeypatch.setattr(checks, "run_tool", run)
    monkeypatch.setattr(checks.tools, "python_tool_problem", lambda *a, **k: None)
    monkeypatch.setattr(checks, "tests_for", lambda ctx: None)
    for level in ("fast", "full"):
        ran.clear()
        result = checks.server_tests(_ctx(level))
        assert result.status == core.PASSED and "3 passed, 1 skipped" in result.detail, result
        tests = next(c for c in ran if "tests/" in c)
        assert tests[tests.index("-n"):tests.index("-n") + 4] == ["-n", "4", "--dist", "loadfile"]
        # The floor is read from every process's coverage, added up.
        assert (f"--cov-fail-under={checks.COVERAGE_FLOOR}" in tests) == (level == "full")
    assert checks.tools.pinned_python("pytest-xdist"), "pinned in requirements-dev.txt"


def test_without_the_parallel_runner_the_tests_are_blocked_not_run(monkeypatch):
    monkeypatch.setenv("SANDY_GATE_PARALLEL", "1")
    monkeypatch.setattr(checks, "run_tool", lambda ctx, cmd, **kw: (1, "No module named 'xdist'"))
    monkeypatch.setattr(checks.tools, "python_tool_problem", lambda *a, **k: None)
    result = checks.server_tests(_ctx())
    assert result.status == core.BLOCKED and "pytest-xdist" in result.detail, result


def test_the_query_recorder_stays_one_process(monkeypatch):
    ran = []
    monkeypatch.setattr(checks, "run_tool", lambda ctx, cmd, **kw: ran.append(cmd) or (1, ""))
    monkeypatch.setattr(checks.tools, "python_tool_problem", lambda *a, **k: None)
    checks.query_indexes(_ctx("speed"))
    assert ran and "-n" not in ran[0], "one list of queries, written by one process"


# ── known holes in the libraries, with the public list faked ───────────────────

import vulns  # noqa: E402

_FIXED = {"events": [{"introduced": "0"}, {"fixed": "9.9"}]}
_HOLES = {
    "CRIT-FIXED": {"id": "CRIT-FIXED", "database_specific": {"severity": "CRITICAL"},
                   "affected": [{"ranges": [_FIXED]}]},
    "HIGH-NOFIX": {"id": "HIGH-NOFIX", "severity": [
        {"type": "CVSS_V3", "score": "CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:N/A:N"}],
        "affected": [{"ranges": [{"events": [{"introduced": "0"}]}]}]},
    "LOW-ONE": {"id": "LOW-ONE", "database_specific": {"severity": "LOW"}, "affected": []},
}


def _list(*ids):
    """A fake of the public list: every library has the holes named."""
    def post(url, body):
        return {"results": [{"vulns": [{"id": i} for i in ids]} for _ in body["queries"]]}
    return post, lambda url: _HOLES[url.rsplit("/", 1)[1]]


def _judge(*ids, allowed=None, today=None):
    post, get = _list(*ids)
    found = vulns.ask([{"part": "server", "name": "lib", "ecosystem": "PyPI", "version": "1"}],
                      post=post, get=get)
    return vulns.judged(found, allowed or {}, today)


def test_a_critical_hole_with_a_fix_blocks_and_a_low_one_is_only_said():
    blocking, warnings, reported = _judge("CRIT-FIXED", "LOW-ONE")
    assert [(h["id"], why) for h, why in blocking] == [("CRIT-FIXED", "critical with a fix: raise lib")]
    assert [h["id"] for h, _ in reported] == ["LOW-ONE"] and warnings == []


def test_a_high_hole_with_no_fix_needs_an_exception_with_an_end_date():
    from datetime import date
    assert [h["id"] for h, _ in _judge("HIGH-NOFIX")[0]] == ["HIGH-NOFIX"]
    given = {"HIGH-NOFIX": {"until": "2027-01-31", "why": "the robot never calls that part"}}
    blocking, warnings, _ = _judge("HIGH-NOFIX", allowed=given, today=date(2027, 1, 1))
    assert blocking == [] and [h["id"] for h, _ in warnings] == ["HIGH-NOFIX"]
    blocking, _, _ = _judge("HIGH-NOFIX", allowed=given, today=date(2027, 2, 1))
    assert [why for _, why in blocking] == ["its exception ended on 2027-01-31, or gives no reason"]
    no_reason = {"HIGH-NOFIX": {"until": "2027-01-31", "why": " "}}
    assert _judge("HIGH-NOFIX", allowed=no_reason, today=date(2027, 1, 1))[0]


def test_a_held_back_hole_with_a_fix_is_allowed_by_its_own_id_until_its_date():
    """A fix held back by another library (raised on a branch of its own) waits under a dated
    exception naming that hole; a new hole in the same library still blocks, and after the
    date the held one blocks again."""
    from datetime import date
    given = {"CRIT-FIXED": {"until": "2027-01-24", "why": "held by browser-use, raised on its own branch"}}
    blocking, warnings, _ = _judge("CRIT-FIXED", allowed=given, today=date(2027, 1, 24))
    assert blocking == [] and [(h["id"], why) for h, why in warnings] == [
        ("CRIT-FIXED", "critical with its fix held back, allowed until 2027-01-24")]
    blocking, _, _ = _judge("CRIT-FIXED", "HIGH-NOFIX", allowed=given, today=date(2027, 1, 1))
    assert [h["id"] for h, _ in blocking] == ["HIGH-NOFIX"], "a new hole of the same library"
    blocking, _, _ = _judge("CRIT-FIXED", allowed=given, today=date(2027, 1, 25))
    assert [why for _, why in blocking] == ["its exception ended on 2027-01-24, or gives no reason"]


def test_the_exceptions_kept_today_end_and_the_gate_fails_again():
    """Every exception in the repo's own file names one hole, gives why, and ends; the day after
    the last one, none of them lets its hole through."""
    from datetime import date, timedelta
    allowed = vulns.exceptions(REPO)
    assert allowed, "the owner's exceptions of 24 Dec 2026"
    assert all(i.startswith(("GHSA-", "PYSEC-", "CVE-")) for i in allowed), "an id, never a library"
    last = max(date.fromisoformat(e["until"]) for e in allowed.values())
    assert last == date(2027, 1, 24)
    holes = [{"id": i, "name": "lib", "level": "high", "fix": True} for i in allowed]
    blocking, warnings, _ = vulns.judged(holes, allowed, last)
    assert blocking == [] and len(warnings) == len(allowed)
    blocking, warnings, _ = vulns.judged(holes, allowed, last + timedelta(days=1))
    assert len(blocking) == len(allowed) and warnings == []


def test_a_list_that_cannot_be_reached_is_blocked_never_passed(monkeypatch):
    import urllib.error

    def down(url, body):
        raise urllib.error.URLError("no network")
    monkeypatch.setattr(vulns, "_post", down)
    result = checks.vulnerable_libraries(_ctx("security"))
    assert result.status == core.BLOCKED and "could not be read" in result.detail


def test_an_answer_that_is_not_the_lists_is_blocked():
    def short(url, body):
        return {"results": []}
    with pytest.raises(LookupError):
        vulns.ask([{"part": "server", "name": "lib", "ecosystem": "PyPI", "version": "1"}],
                  post=short, get=lambda url: {})


def test_the_score_of_a_vector_is_its_own():
    assert vulns.cvss3("CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H") == 9.8
    assert vulns.cvss3("CVSS:3.1/AV:A/AC:L/PR:N/UI:N/S:U/C:N/I:N/A:H") == 6.5
    assert vulns.level({"severity": [], "database_specific": {}}) == "high"   # said nothing


# ── The speed level ─────────────────────────────────────────────────────────

import json  # noqa: E402

import queries  # noqa: E402
import speed  # noqa: E402


def _speed_ctx(record: bool = False) -> core.Context:
    ctx = _ctx("speed")
    ctx.record = record
    return ctx


def test_a_query_no_index_serves_is_caught(monkeypatch, tmp_path):
    """A planted query on a field no index starts with fails the gate at its own line; one on
    an indexed field, on its id, or on an index the code made itself passes."""
    planted = [
        {"collection": "sandy_items", "method": "find", "filter": ["text"], "sort": [],
         "where": "cloud/app/blocks/items.py:42", "indexes": []},
        {"collection": "sandy_items", "method": "find", "filter": ["list", "user_id"], "sort": [],
         "where": "cloud/app/blocks/items.py:50", "indexes": []},
        {"collection": "sandy_items", "method": "find_one", "filter": ["_id"], "sort": [],
         "where": "cloud/app/blocks/items.py:60", "indexes": []},
        {"collection": "lazy", "method": "find", "filter": ["key"], "sort": [],
         "where": "cloud/app/x.py:7", "indexes": [["_id"], ["key"]]},
        {"collection": "photos", "method": "find", "filter": ["chat_id"], "sort": [],
         "where": "cloud/app/y.py:3", "indexes": []},
        {"collection": "photos", "method": "create_index", "filter": ["chat_id", "at"],
         "sort": [], "where": "cloud/app/y.py:1", "indexes": []},
    ]
    boot = {"sandy_items": [["_id"], ["user_id", "list"]]}

    def run(ctx, cmd, **kw):
        if "query_recorder" in cmd:
            Path(kw["env"]["SANDY_QUERY_LOG"]).write_text(json.dumps(planted))
            return 0, ""
        return 0, json.dumps(boot)
    monkeypatch.setattr(checks, "run_tool", run)
    result = checks.query_indexes(_speed_ctx())
    assert result.status == core.FAILED, result.detail
    assert [(f.path, f.line) for f in result.findings] == [("cloud/app/blocks/items.py", 42)]
    assert "sandy_items.find on text" in result.findings[0].message


def test_a_slow_answer_is_over_its_budget(monkeypatch, tmp_path):
    monkeypatch.setattr(speed, "SPEED_FILE", tmp_path / "speed.json")
    monkeypatch.setattr(speed, "busy", lambda: [])
    numbers = {"GET /api/items p95_ms": 20.0}
    first = checks._against_budget(_speed_ctx(), "server", numbers)
    assert first.status == core.BLOCKED, "no budget is never a pass"
    assert checks._against_budget(_speed_ctx(record=True), "server", numbers).status == core.PASSED
    assert speed.load()["budgets"]["server"] == {"GET /api/items p95_ms": 30.0}
    assert checks._against_budget(_speed_ctx(), "server", numbers).status == core.PASSED
    slow = checks._against_budget(_speed_ctx(), "server", {"GET /api/items p95_ms": 45.0})
    assert slow.status == core.FAILED and "over its budget 30" in slow.findings[0].message


def test_a_time_measured_as_nothing_gets_a_small_floor(monkeypatch, tmp_path):
    monkeypatch.setattr(speed, "SPEED_FILE", tmp_path / "speed.json")
    monkeypatch.setattr(speed, "busy", lambda: [])
    nothing = {"GET /api/kinds queries_ms": 0.0}
    assert checks._against_budget(_speed_ctx(record=True), "server", nothing).status == core.PASSED
    assert speed.load()["budgets"]["server"] == {"GET /api/kinds queries_ms": speed.TIME_FLOOR}
    tiny = {"GET /api/kinds queries_ms": 0.3}
    assert checks._against_budget(_speed_ctx(), "server", tiny).status == core.PASSED
    # A budget of 0.0 kept before the floor is read with it.
    (tmp_path / "speed.json").write_text(json.dumps(
        {"measured_on": None, "numbers": {}, "budgets": {"server": {"GET /api/kinds queries_ms": 0.0}}}))
    assert checks._against_budget(_speed_ctx(), "server", tiny).status == core.PASSED
    assert checks._against_budget(_speed_ctx(), "server", {"GET /api/kinds queries_ms": 2.0}).status == core.FAILED
    # A size has no floor: a byte more is a byte more.
    (tmp_path / "speed.json").write_text(json.dumps(
        {"measured_on": None, "numbers": {}, "budgets": {"robot": {"rtc_bytes": 0.0}}}))
    assert speed.over("robot", {"rtc_bytes": 0.5}, size=True) == [("rtc_bytes", 0.5, 0.0)]


def test_a_busy_mac_is_not_measured(monkeypatch):
    monkeypatch.setattr(speed, "busy", lambda: ["4242 python -m pytest tests/"])
    for check in (checks.server_speed, checks.firmware_size):
        result = check(_speed_ctx(record=True))
        assert result.status == core.BLOCKED and "busy" in result.detail
    assert checks.app_scrolling(_speed_ctx()).status == core.BLOCKED


def test_a_mac_that_got_busy_while_timing_keeps_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(speed, "SPEED_FILE", tmp_path / "speed.json")
    monkeypatch.setattr(speed, "busy", lambda: ["4243 xcodebuild test"])
    timed = checks._against_budget(_speed_ctx(record=True), "server", {"GET /api/items p95_ms": 9.0})
    assert timed.status == core.BLOCKED and not (tmp_path / "speed.json").exists()
    sized = checks._against_budget(_speed_ctx(record=True), "robot", {"image_bytes": 2894660.0},
                                   size=True)
    assert sized.status == core.PASSED and "image_bytes 2894660" in sized.detail, sized.detail


def test_a_long_command_is_read_whole_as_on_linux(monkeypatch):
    """Linux's ps (procps) cuts each line at $COLUMNS unless asked for full width (ww); the
    Mac's does not cut into a pipe, so here it is played as Linux plays it."""
    import subprocess
    long = "/opt/hostedtoolcache/Python/3.11.14/x64/bin/python " + "x" * 60 + " -m pytest tests/"
    real = subprocess.run

    def linux_ps(cmd, **kw):
        if cmd[0] != "ps":
            return real(cmd, **kw)
        line = f"4242 99 {long}"
        width = None if "ww" in cmd[1] else int(os.environ.get("COLUMNS", "80"))
        return subprocess.CompletedProcess(cmd, 0, stdout=line[:width] + "\n", stderr="")
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setattr(speed.subprocess, "run", linux_ps)
    assert [line.split()[0] for line in speed.busy(own_pid=7)] == ["4242"]


def test_another_test_run_on_this_mac_is_seen(monkeypatch):
    """Seen whatever the width: ps cuts a line at $COLUMNS (80 on CI), and a long interpreter
    path pushed «-m pytest» out of it."""
    import subprocess
    import time
    monkeypatch.setenv("COLUMNS", "80")
    padding = "#" + "x" * 120
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)  " + padding,
                              "-m", "pytest"])
    mine = subprocess.Popen(["sleep", "20"])
    try:
        time.sleep(0.3)
        seen = speed.busy(own_pid=mine.pid)
        assert any(line.startswith(f"{other.pid} ") for line in seen), seen
        assert not any(line.startswith(f"{mine.pid} ") for line in seen)
    finally:
        other.kill()
        mine.kill()


def test_what_each_tool_says_is_read():
    log = "Test Case '-[SandyAppUITests testLaunchPerformance]' measured [Duration (AppLaunch), s] " \
          "average: 0.512, relative standard deviation: 3.1%"
    assert speed.launch_numbers(log) == {"start_ms": 512.0}
    scrolled = "x\nSCROLL chat still_ms=2.1 first_ms=9.1 first_p95_ms=35.72 again_ms=8.3 frames=857\ny"
    assert speed.scroll_numbers(scrolled) == {"chat first_ms": 9.1, "chat first_p95_ms": 35.72}
    assert speed.scroll_numbers("no screen was measured") is None
    size = {"total_size": 2893759, "layout": [{"name": "DIRAM", "used": 173849},
                                              {"name": "Flash Code", "used": 1414342}]}
    assert speed.firmware_numbers(json.dumps(size)) == {
        "image_bytes": 2893759.0, "diram_used_bytes": 173849.0, "flash_code_used_bytes": 1414342.0}
    line = json.dumps({"GET /api/kinds": {"p50_ms": 1.0, "p95_ms": 2.0, "queries_ms": 0.1}})
    assert speed.server_numbers(line) == {"GET /api/kinds p95_ms": 2.0, "GET /api/kinds queries_ms": 0.1}
    logged = f"{line}\n[photo_album] init failed: no GridFS\n[stm] summary failed: x\n"
    assert speed.server_numbers(logged) == speed.server_numbers(line), "the server's log comes after"
    assert queries.shape({"where": "cloud/app/a.py:9", "collection": "c", "method": "find",
                          "filter": []}) == "cloud/app/a.py c.find(-)"


def test_a_broken_contract_is_caught_and_names_the_field_and_who_reads_it(copy: Path):
    """A planted break: the server's answer loses a field the app reads."""
    _write(copy, {
        "cloud/app/reply.py": 'def answer():\n    return {"tok": "t"}   # was "token"\n',
        "tests/contracts/test_reply.py":
            "from app.reply import answer\n\n\ndef test_the_app_reads_its_token():\n"
            "    assert 'token' in answer(), "
            "'POST /api/auth: `token` is missing; app 2 reads it in AuthResponse'\n",
    })
    _caught(copy, "repo: the contracts between the parts hold", "`token` is missing; app 2 reads it")
    _, got, out = _fast(copy)
    assert got.get("server: tests") != core.FAILED, out   # run once, by its own check


def test_the_contracts_are_a_level_of_the_one_gate_and_inside_fast_and_full():
    assert "contracts" in core.LEVELS
    check = next(c for c in checks.CHECKS if c.run is checks.contracts)
    assert check.levels == {"fast", "full", "contracts"} and check.areas == {"repo"}


def test_the_contracts_run_for_a_change_to_the_app_and_skip_a_doc(copy: Path):
    _write(copy, {"ios/SandyApp/A.swift": "struct Thing {}\n\nlet thing = Thing() // shape\n"})
    _, got, out = _fast(copy)
    assert got.get("repo: the contracts between the parts hold") == core.PASSED, out
    _git(copy, "checkout", "-q", "--", ".")
    _write(copy, {"README.md": "# a copy, said again\n"})
    _, got, out = _fast(copy)
    assert got.get("repo: the contracts between the parts hold") == core.SKIPPED, out


def test_a_line_a_person_read_passes_the_history_and_nothing_else_does(copy: Path):
    """`leaks.REVIEWED` takes one line of one file, by its fingerprint: the same words in another
    file, or another value on that line, still fail."""
    import leaks
    line = f'PASSWORD = "{_NAMED_VALUE}"'
    assert leaks.in_text(line), "the planted value must look like a secret"
    _commit(copy, {"tests/test_read.py": line + "\n", "tests/test_other.py": line + "\n"}, "two")
    reviewed = {("tests/test_read.py", leaks.fingerprint(line)): "read by a person"}
    real = leaks.REVIEWED
    try:
        leaks.REVIEWED = {**real, **reviewed}
        found = {(path, n) for _sha, path, n, _kind in leaks.in_history(copy)}
    finally:
        leaks.REVIEWED = real
    assert ("tests/test_read.py", 1) not in found
    assert ("tests/test_other.py", 1) in found


def test_the_uptime_tests_old_made_up_password_is_the_one_line_reviewed():
    import leaks
    said = [why for (path, _), why in leaks.REVIEWED.items() if path == "tests/test_uptime_check.py"]
    assert len(said) == 1 and "685f63bbd669 line 26" in said[0]


def test_a_secret_taken_out_again_on_the_branch_fails_fast(copy: Path):
    """The tree is clean again, but the branch's own commits still carry it (685f63bbd669)."""
    _commit(copy, {"cloud/app/settings.py": f'AWS = "{_KEY}"\n'}, "settings")
    _commit(copy, {"cloud/app/settings.py": 'AWS = ""\n'}, "settings without it")
    code, got, out = _fast(copy)
    assert got.get("repo: no secrets in this branch's commits") == core.FAILED, out
    assert got.get("repo: no secrets in the tree") == core.PASSED, out
    assert code == 1 and "cloud/app/settings.py" in out and _KEY not in out


def test_a_check_is_run_or_left_out_by_its_name(copy: Path):
    one = _gate(copy, "fast", "--base", "main", "--check", "repo: no file grows too big").stdout
    rest = _gate(copy, "fast", "--base", "main", "--not-check", "repo: no file grows too big").stdout
    assert "repo: no file grows too big" in one and "repo: no new repeated code" not in one
    assert "repo: no file grows too big" not in rest and "repo: no new repeated code" in rest
    assert _gate(copy, "fast", "--check", "no such check").returncode != 0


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
    ctx = _ctx()
    ctx.root = tmp_path
    code, out = core.run_tool(ctx, [sys.executable, "-m", "pytest", "-q", "tests/"], timeout=60)
    found = checks._hang(ctx, out)
    assert code and found and says in found.message and waits in found.message, out


def test_what_a_tool_wrote_before_its_time_ran_out_is_kept():
    code, out = core.run_tool(_ctx(), [sys.executable, "-c", "import time; print('so far', flush=True); time.sleep(30)"],
                              timeout=2)
    assert code == 124 and "so far" in out


def test_a_run_that_does_not_hang_names_no_test():
    assert checks._hang(_ctx(), "....\n4 passed in 0.1s\n") is None
