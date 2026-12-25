"""The gate's engine: what a check is, what changed, how a run is told.

Nothing in here knows a single check. They live in checks.py, the one place to add one.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[2]

PASSED = "passed"
FAILED = "failed"
SKIPPED = "skipped"
BLOCKED = "blocked"
NEEDS_ROBOT = "needs the robot"

# The levels, cheapest first. A level is a name here and the checks tagged with it. Contracts is
# its own level and inside fast and full too; security and speed run on their own, never inside full.
LEVELS = ("fast", "full", "contracts", "security", "speed")

# The parts of Sandy a change can touch. "repo" is the whole tree: checks on it run for any change.
AREAS = ("server", "app", "robot", "repo")


@dataclass
class Finding:
    path: str
    line: int | None
    message: str
    fix: str = ""

    def __str__(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        text = f"{where}: {self.message}"
        return text + (f"\n      fix: {self.fix}" if self.fix else "")


@dataclass
class Result:
    status: str
    detail: str = ""
    findings: list[Finding] = field(default_factory=list)


@dataclass
class Check:
    name: str
    areas: frozenset[str]          # it runs when a change touches any of these
    levels: frozenset[str]         # the levels it belongs to
    run: Callable[["Context"], Result]


@dataclass
class Context:
    root: Path
    level: str
    changed: list[str] | None       # None: what changed is not known, so everything is touched
    touched: frozenset[str]
    ci: bool
    base: str | None
    python: str = sys.executable
    # Speed: write what was measured as the new numbers and budgets (`speed.record`).
    record: bool = False

    def changed_in(self, *prefixes: str) -> list[str] | None:
        if self.changed is None:
            return None
        return [p for p in self.changed if p.startswith(prefixes)]


# ── What a change touches ────────────────────────────────────────────────────

# First match wins. A path no rule names touches everything: when the gate cannot tell, it runs more.
_AREA_RULES: list[tuple[tuple[str, ...], frozenset[str]]] = [
    (("scripts/gate/", ".githooks/", ".github/"), frozenset(AREAS)),
    # The server's tests compile the robot's side of the control link, so both.
    (("firmware/",), frozenset({"robot", "server"})),
    (("tests/test_firmware_", "tests/firmware_host/"), frozenset({"server", "robot"})),
    (("ios/", ".swiftlint.yml", "scripts/run_ios_tests.sh"), frozenset({"app"})),
    (("cloud/", "tests/", "scripts/", "conftest.py", "pytest.ini", "ruff.toml", "requirements",
      "constraints.txt", "Procfile", "gunicorn.conf.py", "bin/"), frozenset({"server"})),
]
_DOCS = (".md", "LICENSE", ".gitignore")


def areas_of(path: str) -> frozenset[str]:
    if "/" not in path and path.endswith(_DOCS) or path in _DOCS:
        return frozenset({"repo"})
    for prefixes, areas in _AREA_RULES:
        if path.startswith(prefixes):
            return areas | {"repo"}
    return frozenset(AREAS)


# What `git rev-parse --local-env-vars` names, for a machine whose git cannot say.
_GIT_REPO_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                  "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_PREFIX",
                  "GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT", "GIT_GRAFT_FILE",
                  "GIT_IMPLICIT_WORK_TREE", "GIT_INTERNAL_SUPER_PREFIX", "GIT_NO_REPLACE_OBJECTS",
                  "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE")


def leave_the_hooks_repo() -> None:
    """Drops the variables git gives a hook to name its repo (GIT_DIR and the rest), for the gate
    and everything it starts. Inside the pre-push hook every git, the gate's own and its tests'
    on a throwaway repo, otherwise acted on the repo that pushes: on 24 Dec 2026 the tests marked
    it bare and committed their fixture onto the branch being pushed. The gate names its repo by
    its folder, never by these."""
    try:
        said = subprocess.run(["git", "rev-parse", "--local-env-vars"], capture_output=True,
                              text=True, timeout=30).stdout.split()
    except (OSError, subprocess.TimeoutExpired):
        said = []
    for name in {*_GIT_REPO_VARS, *said}:
        os.environ.pop(name, None)


def git(root: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout if out.returncode == 0 else None


def default_base(root: Path) -> str | None:
    for ref in ("origin/main", "main"):
        if git(root, "rev-parse", "--verify", "-q", ref) is not None:
            return ref
    return None


def changed_files(root: Path, base: str | None) -> list[str] | None:
    """Every path that differs from where this branch left base, committed or not. None when
    there is no base to compare with: then nothing can be ruled out."""
    if base is None:
        return None
    since = git(root, "merge-base", base, "HEAD")
    if since is None:
        return None
    committed = git(root, "diff", "--name-only", since.strip(), "HEAD")
    local = git(root, "status", "--porcelain", "--untracked-files=all")
    if committed is None or local is None:
        return None
    paths = set(committed.split())
    for line in local.splitlines():
        name = line[3:].split(" -> ")[-1].strip().strip('"')
        if name:
            paths.add(name)
    return sorted(paths)


def touched_areas(changed: list[str] | None) -> frozenset[str]:
    if changed is None:
        return frozenset(AREAS)
    out: set[str] = set()
    for path in changed:
        out |= areas_of(path)
    return frozenset(out)


def tracked_files(root: Path) -> list[str]:
    """The repo's files as they are on disk: git's own and the new ones it does not ignore. A file
    deleted but not yet removed from git is still in git's list, and a check that opened it broke."""
    out = git(root, "ls-files", "-co", "--exclude-standard")
    if out is None:
        return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file()
                      and ".git" not in p.parts)
    return sorted(p for p in set(out.splitlines()) if os.path.lexists(root / p))


# ── Running ──────────────────────────────────────────────────────────────────

def run_tool(ctx: Context, cmd: list[str], *, cwd: Path | None = None, timeout: int = 1800,
             env: dict[str, str] | None = None) -> tuple[int, str]:
    """Runs a command with a time limit; the code is 124 when it ran out of time."""
    full_env = {**os.environ, **(env or {})}
    try:
        out = subprocess.run(cmd, cwd=cwd or ctx.root, capture_output=True, text=True,
                             timeout=timeout, env=full_env)
    except subprocess.TimeoutExpired as exc:
        # Bytes here, whatever `text` says.
        text = "".join(o.decode(errors="replace") if isinstance(o, bytes) else o or ""
                       for o in (exc.stdout, exc.stderr))
        return 124, text + f"\n(stopped after {timeout} s)"
    except OSError as exc:
        return 127, str(exc)
    return out.returncode, out.stdout + out.stderr


def run_checks(checks: list[Check], ctx: Context, only: frozenset[str] | None,
               out=None) -> dict[str, int]:
    out = out or sys.stdout
    counts = {s: 0 for s in (PASSED, FAILED, SKIPPED, BLOCKED, NEEDS_ROBOT)}
    started = time.monotonic()
    for check in checks:
        if ctx.level not in check.levels:
            continue
        if only is not None and not (check.areas & only):
            continue
        t0 = time.monotonic()
        if not (check.areas & ctx.touched):
            result = Result(SKIPPED, "this change does not touch it")
        else:
            try:
                result = check.run(ctx)
            except Exception as exc:  # noqa: BLE001  a broken check is a failure, never a pass
                result = Result(FAILED, f"the check itself broke: {exc!r}",
                                [Finding("scripts/gate/checks.py", None, "fix the check")])
        counts[result.status] += 1
        took = time.monotonic() - t0
        line = f"{result.status:<16} {check.name}"
        if result.detail:
            line += f"  ({result.detail})"
        print(f"{line}  {took:.1f} s", file=out)
        for finding in result.findings[:25]:
            print(f"    {finding}", file=out)
        if len(result.findings) > 25:
            print(f"    ... and {len(result.findings) - 25} more", file=out)
        out.flush()
    total = time.monotonic() - started
    summary = ", ".join(f"{n} {s}" for s, n in counts.items() if n)
    print(f"gate {ctx.level}: {summary or 'nothing to run'} in {total:.0f} s", file=out)
    return counts
