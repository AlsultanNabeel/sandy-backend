"""Every check the gate runs, in the order it runs them. This list is the one place to add one.

A check is a name, the areas a change must touch for it to run, the levels it belongs to, and a
function that returns a Result. It never says passed for something it did not look at: a tool
that is missing is blocked, and a part it cannot reach here (the board) needs the robot.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path

import c_order
import debt
import leaks
import logs
import queries
import speed
import tools
import vulns
from core import (BLOCKED, FAILED, NEEDS_ROBOT, PASSED, SKIPPED, Check, Context, Finding,
                  Result, git, run_tool, tracked_files)

FAST_FULL = frozenset({"fast", "full"})
FULL = frozenset({"full"})
SECURITY = frozenset({"security"})
SPEED = frozenset({"speed"})
CONTRACTS = frozenset({"fast", "full", "contracts"})

# Coverage of cloud/app may not fall under this. 86 sits under the 88.6 of 22 Dec 2026: close
# enough that deleting a tested module is caught, loose enough that an ordinary refactor is not.
# Raise it when it earns raising; never lower it to make a run pass.
COVERAGE_FLOOR = 86


def _rel(ctx: Context, path: str) -> str:
    try:
        return str(Path(path).resolve().relative_to(ctx.root.resolve()))
    except ValueError:
        return path


# ── The whole tree ───────────────────────────────────────────────────────────

def secret_scan(ctx: Context) -> Result:
    """Secrets in the tree, by a file's name and by its words: the file, the line and the kind,
    never the value."""
    found = [Finding(path, line, f"{kind} is in the tree",
                     "take it out of git, rotate it, and keep it in the host's settings")
             for path, line, kind in leaks.in_tree(ctx.root, tracked_files(ctx.root))]
    return Result(FAILED if found else PASSED, findings=found)


def private_in_logs(ctx: Context) -> Result:
    """A server log line given a person's words, a token or an address by name (`logs.py`):
    the file, the line and the name, never the value."""
    found = [Finding(path, line, f"a logger is given {name!r}, which is private",
                     "log a count, a kind or an id instead; if it only looks private, say why on "
                     f"the line: {logs.MARK}, <why>")
             for path, line, name in logs.in_tree(ctx.root, tracked_files(ctx.root))]
    return Result(FAILED if found else PASSED, findings=found)


def secret_history(ctx: Context) -> Result:
    """Secrets any commit ever added, on every branch: a key once pushed is a key published,
    whatever came after it."""
    return _committed(leaks.in_history(ctx.root))


def secret_in_new_commits(ctx: Context) -> Result:
    """The same, on this branch's own commits only (`base..HEAD`), before they are pushed: a
    secret taken out again by a later commit leaves the tree clean and stays in the history,
    which only security read before (685f63bbd669)."""
    if not ctx.base:
        return Result(SKIPPED, "no base to compare with")
    return _committed(leaks.in_history(ctx.root, (f"{ctx.base}..HEAD",)))


def _committed(found_in) -> Result:
    found = [Finding(f"{path} ({sha})", line, f"{kind} was committed",
                     "rotate it: taking it out of the history does not take it back; if a person "
                     "read it and it is no secret, its line goes in leaks.REVIEWED with why")
             for sha, path, line, kind in found_in]
    return Result(FAILED if found else PASSED, findings=found)


_LISTS = {"server": "constraints.txt", "robot": "firmware/brain-core/dependencies.lock",
          "app": "ios/SandyApp.xcodeproj/project.xcworkspace/xcshareddata/swiftpm/Package.resolved"}


def vulnerable_libraries(ctx: Context) -> Result:
    """Known holes in the server's, the app's and the robot's libraries (`vulns`)."""
    pkgs = vulns.packages(ctx.root)
    if not pkgs:
        return Result(BLOCKED, "no library list found", [Finding("constraints.txt", None,
                      "the pins are not where the check reads them", "look at vulns.packages")])
    try:
        found = vulns.ask(pkgs)
    except LookupError as exc:
        return Result(BLOCKED, str(exc), [Finding("api.osv.dev", None, str(exc),
                                                  "run it again where the list can be reached")])
    blocking, warnings, reported = vulns.judged(found, vulns.exceptions(ctx.root))

    def said(hole: dict, why: str) -> str:
        return f"{hole['id']} in {hole['name']} {hole['version']}: {why}"
    findings = [Finding(_LISTS[h["part"]], None, said(h, why), "raise it to a fixed version, or "
                        "for one with no fix add it to scripts/gate/vuln_exceptions.json")
                for h, why in blocking]
    findings += [Finding(_LISTS[h["part"]], None, said(h, why)) for h, why in warnings + reported]
    detail = (f"{len(pkgs)} libraries: {len(blocking)} blocking, {len(warnings)} allowed until "
              f"their date, {len(reported)} medium or low")
    return Result(FAILED if blocking else PASSED, detail, findings)


def _baseline_at_base(ctx: Context) -> dict | None:
    if ctx.base is None:
        return None
    since = git(ctx.root, "merge-base", ctx.base, "HEAD")
    text = since and git(ctx.root, "show", f"{since.strip()}:scripts/gate/baseline.json")
    if not text:
        return None
    # Only the sections the base already had: a section new on this branch starts its debt here.
    data = json.loads(text)
    return {s: data[s] for s in debt.SECTIONS if s in data}


def baseline_only_shrinks(ctx: Context) -> Result:
    before = _baseline_at_base(ctx)
    if before is None:
        return Result(SKIPPED, f"no baseline on {ctx.base or 'a base branch'} to compare with")
    now = debt.load(ctx.root / "scripts/gate/baseline.json")
    raised = debt.grown(before, {s: now[s] for s in before})
    findings = [Finding("scripts/gate/baseline.json", None, f"raised: {r}",
                        "fix the code instead; the baseline only goes down") for r in raised]
    return Result(FAILED if findings else PASSED, findings=findings)


def _against_baseline(ctx: Context, section: str, now, findings_for) -> Result:
    allowed = debt.load(ctx.root / "scripts/gate/baseline.json")[section]
    if section in debt.LISTS:
        new = sorted(set(now) - set(allowed))
        lower = len(set(allowed) - set(now))
    else:
        new = sorted(k for k, v in now.items() if v > allowed.get(k, 0))
        lower = sum(1 for k, v in allowed.items() if now.get(k, 0) < v)
    findings = [f for key in new for f in findings_for(key)]
    note = f"{lower} baseline entries can come down: python3 scripts/gate baseline" if lower else ""
    return Result(FAILED if findings else PASSED, note, findings)


def file_size(ctx: Context) -> Result:
    now = debt.sizes(ctx.root, tracked_files(ctx.root))
    allowed = debt.load(ctx.root / "scripts/gate/baseline.json")["size"]

    def say(path: str) -> list[Finding]:
        limit = debt.SIZE_LIMITS[Path(path).suffix]
        was = allowed.get(path)
        what = f"{now[path]} lines, over {limit}" + (f" and over its {was} of today" if was else "")
        return [Finding(path, None, what, "split it by job, one file to each job")]
    return _against_baseline(ctx, "size", now, say)


def duplicate_code(ctx: Context) -> Result:
    files = tracked_files(ctx.root)
    regions = debt.duplicate_regions(ctx.root, files)
    now = debt.duplicates(ctx.root, files)

    def say(path: str) -> list[Finding]:
        return [Finding(path, line, f"a copy of {other}:{other_line} ({debt.WINDOW} lines or more)",
                        "keep one copy and call it from both places")
                for line, other, other_line in regions[path][:3]]
    return _against_baseline(ctx, "duplicates", now, say)


def unused_code(ctx: Context) -> Result:
    now = debt.unused(ctx.root, tracked_files(ctx.root))

    def say(entry: str) -> list[Finding]:
        path, name = entry.split("::")
        text = (ctx.root / path).read_text(encoding="utf-8", errors="replace").split("\n")
        line = next((i for i, t in enumerate(text, 1) if re.search(rf"\b{re.escape(name)}\b", t)),
                    None)
        return [Finding(path, line, f"'{name}' is defined and never used",
                        "delete it, or use it in the same change")]
    return _against_baseline(ctx, "unused", now, say)


# A commit that says it fixes a bug carries a test that would have caught it. The one way out is
# a line of its own in the message, "No-test: " and the reason (a doc, a setting, the robot).
# "fixed" only opening a line: inside a sentence it is as often "a fixed 1.5 s".
_SAYS_FIX = re.compile(r"\b(fix(es|ing)?|bug(s|fix)?|hotfix|regression)\b|^fixed\b"
                       r"|إصلاح|تصليح|تصحيح|صلّحت|صلحت|خلل|غلط", re.I | re.M)
NO_TEST = re.compile(r"^No-test: \S.{3,}$", re.M)
_CODE = ("cloud/", "firmware/", "ios/", "scripts/")
_TEST_PATHS = ("tests/", "ios/SandyAppTests/", "ios/SandyLayoutEngineTests/")
# The gate's own records: numbers it keeps, not code. A commit that touches only them needs no test.
_RECORDS = ("scripts/gate/baseline.json", "scripts/gate/speed.json", "scripts/gate/vuln_exceptions.json")


def fixes_carry_a_test(ctx: Context) -> Result:
    if ctx.base is None:
        return Result(SKIPPED, "no base branch to list this change's commits")
    since = git(ctx.root, "merge-base", ctx.base, "HEAD")
    log = since and git(ctx.root, "log", "--no-merges", "--format=%H%x00%B%x01",
                        f"{since.strip()}..HEAD")
    if log is None:
        return Result(BLOCKED, f"git could not list the commits since {ctx.base}")
    findings, seen = [], 0
    for entry in filter(str.strip, log.split("\x01")):
        sha, _, message = entry.strip().partition("\x00")
        if not _SAYS_FIX.search(message) or NO_TEST.search(message):
            continue
        paths = (git(ctx.root, "show", "--name-only", "--format=", sha) or "").split()
        if not any(p.startswith(_CODE) and p not in _RECORDS for p in paths):
            continue                         # a doc, a setting or a record: no code to test
        seen += 1
        if not any(p.startswith(_TEST_PATHS) for p in paths):
            findings.append(Finding(sha[:8], None, f"says it fixes a bug and changes no test: "
                                    f"{message.strip().splitlines()[0][:80]}",
                                    "add a test that fails without the fix, or a line "
                                    "'No-test: <the reason>' in the message"))
    return Result(FAILED if findings else PASSED, f"{seen} fix commits", findings)


# ── The server ───────────────────────────────────────────────────────────────

def ruff(ctx: Context) -> Result:
    problem = tools.python_tool_problem(ctx.python, "ruff")
    if problem:
        return Result(BLOCKED, problem, [Finding("requirements-dev.txt", None, problem,
                                                 "pip install -r requirements-dev.txt")])
    code, out = run_tool(ctx, [ctx.python, "-m", "ruff", "check", "cloud/", "tests/", "scripts/",
                               "--output-format", "concise", "--no-cache"], timeout=300)
    findings = []
    for m in re.finditer(r"^(\S+?):(\d+):\d+: (.+)$", out, re.M):
        findings.append(Finding(m.group(1), int(m.group(2)), m.group(3),
                                "fix it as ruff says (ruff.toml has the rules)"))
    if code and not findings:
        findings.append(Finding("ruff.toml", None, out.strip()[-300:], "run ruff check by hand"))
    return Result(FAILED if code else PASSED, findings=findings)


def bandit(ctx: Context) -> Result:
    problem = tools.python_tool_problem(ctx.python, "bandit")
    if problem:
        return Result(BLOCKED, problem, [Finding("requirements-dev.txt", None, problem,
                                                 "pip install -r requirements-dev.txt")])
    code, out = run_tool(ctx, [ctx.python, "-m", "bandit", "-r", "cloud/", "-ll", "-q", "-f",
                               "custom", "--msg-template", "{relpath}:{line}: {test_id} {msg}"],
                         timeout=600)
    findings = [Finding(m.group(1), int(m.group(2)), m.group(3),
                        "make it safe; a # nosec needs a reason beside it")
                for m in re.finditer(r"^(\S+?):(\d+): (B\d+ .+)$", out, re.M)]
    if code and not findings:
        findings.append(Finding("cloud/", None, out.strip()[-300:], "run bandit by hand"))
    return Result(FAILED if code else PASSED, findings=findings)


# A skip is said with its reason on every run. In CI a skip fails, but for these: each names what
# that job has not got on purpose, and the job that has it.
CI_SKIPS_ALLOWED = (
    "no ESP-IDF here",                    # the test job has no ESP-IDF; the firmware job builds
    "app: SwiftLint is blocked here",     # the test job has no SwiftLint; the ios job runs it
)
_SKIP_LINE = re.compile(r"^SKIPPED \[(\d+)\] (\S+?):(\d+): (.*)$", re.M)


def _skips(ctx: Context, out: str) -> tuple[str, list[Finding]]:
    """The skips by reason, and in CI a finding for each one not allowed there."""
    by_reason: dict[str, int] = {}
    findings = []
    for m in _SKIP_LINE.finditer(out):
        n, path, line, why = int(m.group(1)), m.group(2), int(m.group(3)), m.group(4).strip()
        short = why.split(": gate ")[0][:60]       # the gate's own tests add the gate's output
        by_reason[short] = by_reason.get(short, 0) + n
        if ctx.ci and not any(a in why for a in CI_SKIPS_ALLOWED):
            findings.append(Finding(path, line, f"skipped in CI: {why[:200]}",
                                    "give the CI job what the test needs, or say why in "
                                    "CI_SKIPS_ALLOWED"))
    said = "; ".join(f"{n} {why}" for why, n in sorted(by_reason.items(), key=lambda x: -x[1]))
    return (f"skipped: {said}" if said else ""), findings


_TESTS_FOR_ALL = ("tests/conftest.py", "conftest.py", "pytest.ini", "requirements",
                  "constraints.txt")


def tests_for(ctx: Context) -> list[str] | None:
    """The test files a change reaches, or None for all of them: a test file that changed, and
    every test that names a changed module or imports a changed helper. A change no test names,
    one under every test (a conftest, a pin) or a file gone means all."""
    changed = ctx.changed
    if changed is None or ctx.level == "full":
        return None
    test_files = sorted(p for p in tracked_files(ctx.root)
                        if p.startswith("tests/") and Path(p).name.startswith("test_")
                        and p.endswith(".py"))
    texts = {p: (ctx.root / p).read_text(encoding="utf-8", errors="replace") for p in test_files}
    picked: set[str] = set()
    for path in changed:
        if not (ctx.root / path).exists():
            if path.startswith(("cloud/", "tests/")):
                return None                   # it went away: whatever used it must run
            continue
        if path in test_files:
            picked.add(path)
            continue
        if path.startswith(_TESTS_FOR_ALL):
            return None
        if path.startswith("tests/") and path.endswith(".py"):
            # A helper the tests share: the tests that import it.
            pattern = re.compile(rf"\b(?:import|from) {re.escape(Path(path).stem)}\b")
        elif path.startswith("cloud/") and path.endswith(".py"):
            module = path[len("cloud/"):-3].replace("/", ".").removesuffix(".__init__")
            parent, _, leaf = module.rpartition(".")
            pattern = re.compile(rf"\b{re.escape(module)}\b|\bfrom {re.escape(parent)} import "
                                 rf"(?:\([^)]*|[^\n]*)\b{re.escape(leaf)}\b")
        elif path.startswith(("cloud/", "firmware/", "tests/")):
            pattern = re.compile(rf"\b{re.escape(Path(path).name)}\b")
        else:
            continue                           # not something the server tests read
        hits = [p for p, text in texts.items() if pattern.search(text)]
        if not hits and path.startswith(("cloud/", "tests/")):
            return None
        picked.update(hits)
    return sorted(picked)


def _pytest_counts(out: str) -> dict[str, int]:
    tail = out.strip().split("\n")[-1] if out.strip() else ""
    return {k: int(n) for n, k in re.findall(r"(\d+) (passed|failed|skipped|errors?|xfailed)",
                                             tail)}


def _test_findings(ctx: Context, out: str) -> list[Finding]:
    """A failed test by the line of ours it failed on; a test that could not even load by its
    file and pytest's reason. Lines inside Python or a package say nothing to fix, so not those."""
    fix = "run that test alone with pytest and fix what it shows"
    found, seen = [], set()
    root = str(ctx.root.resolve())
    for m in re.finditer(r"^(/\S+?\.py):(\d+): (.+)$", out, re.M):
        if m.group(1).startswith(root) and "/site-packages/" not in m.group(1):
            found.append(Finding(_rel(ctx, m.group(1)), int(m.group(2)), m.group(3)[:300], fix))
    for m in re.finditer(r"^(FAILED|ERROR) (\S+?\.py)(?:::(\S+))?(?: - (.*))?$", out, re.M):
        path, test, why = m.group(2), m.group(3), (m.group(4) or "")[:300]
        if any(f.path == path for f in found) or (path, why) in seen:
            continue
        seen.add((path, why))
        found.append(Finding(path, None, f"{test or 'could not load'}: {why}", fix))
    return found


# The server tests run in order, one process, unless SANDY_GATE_PARALLEL=1: then in four processes,
# a whole file to each (pytest-xdist's `loadfile`), with coverage added up from every process before
# the floor is read. Off by default: some tests still fail in parallel on a loaded machine (the
# gate README names them). `parallel` is the one place that decides. The query recorder
# (`query_indexes`) always keeps one process: it writes one list of queries.
WORKERS = 4
PARALLEL = ["-n", str(WORKERS), "--dist", "loadfile"]


def parallel() -> bool:
    return os.environ.get("SANDY_GATE_PARALLEL") == "1"


def _xdist_problem(ctx: Context) -> str | None:
    code, out = run_tool(ctx, [ctx.python, "-c", "import xdist; print(xdist.__version__)"], timeout=60)
    if code:
        return "pytest-xdist is not installed"
    want, have = tools.pinned_python("pytest-xdist"), (out.strip().splitlines() or [""])[-1]
    return f"pytest-xdist {have} here, {want} pinned" if want and have != want else None


def server_tests(ctx: Context) -> Result:
    problem = tools.python_tool_problem(ctx.python, "pytest") or (_xdist_problem(ctx) if parallel() else None)
    if problem is None and ctx.level == "full":
        code, _ = run_tool(ctx, [ctx.python, "-c", "import pytest_cov"], timeout=60)
        problem = None if code == 0 else "pytest-cov is not installed"
    if problem:
        return Result(BLOCKED, problem, [Finding("requirements-dev.txt", None, problem,
                                                 "pip install -r requirements-dev.txt")])
    selected = tests_for(ctx)
    if selected is not None:
        selected = [p for p in selected if not p.startswith(CONTRACT_TESTS)]
    if selected == []:
        return Result(SKIPPED, "no server test reads what changed")
    cmd = [ctx.python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line", "-rfEs", *(PARALLEL if parallel() else [])]
    if selected is None:
        cmd += ["tests/", f"--ignore={CONTRACT_TESTS}"]
        if ctx.level == "full":
            cmd += ["--cov=cloud/app", "--cov-report=xml", f"--cov-fail-under={COVERAGE_FLOOR}"]
    else:
        cmd += selected
    code, out = run_tool(ctx, cmd, timeout=3600)
    counts = _pytest_counts(out)
    scope = "all" if selected is None else f"{len(selected)} files"
    detail = f"{scope}: " + ", ".join(f"{n} {k}" for k, n in counts.items()) if counts else scope
    findings = _test_findings(ctx, out)
    skipped, skip_findings = _skips(ctx, out)
    findings += skip_findings
    detail += f" ({skipped})" if skipped else ""
    cov = re.search(r"FAIL Required test coverage of \S+ not reached\. Total coverage: (\S+)", out)
    if cov:
        findings.append(Finding("cloud/app", None, f"coverage {cov.group(1)}, the floor is "
                                f"{COVERAGE_FLOOR}%", "add tests for the code this change left bare"))
    if code == 124:
        findings.append(Finding("tests/", None, "the tests ran out of time", "find the test that hangs"))
    if code and not findings:
        findings.append(Finding("tests/", None, out.strip()[-400:], "run pytest by hand"))
    if code == 5 and not counts:
        return Result(FAILED, "pytest collected no tests", findings)
    return Result(FAILED if code or skip_findings else PASSED, detail, findings)


# ── The contracts between the parts ──────────────────────────────────────────

# The shapes the current and the previous app and robot send and read, held against the server's
# real code (`tests/contracts/`). Their own check, not the server tests': a change to the app or the
# robot runs them too, and they always run whole, since any change on one side can break the other.
# Tagged "repo" so CI runs them in the one job with the server's Python (the `test` job); a change
# to none of the three parts (a doc) skips them.
CONTRACT_TESTS = "tests/contracts/"
PARTS = frozenset({"server", "app", "robot"})


def contracts(ctx: Context) -> Result:
    if not ctx.touched & PARTS:
        return Result(SKIPPED, "this change touches none of the server, the app or the robot")
    problem = tools.python_tool_problem(ctx.python, "pytest")
    if problem:
        return Result(BLOCKED, problem, [Finding("requirements-dev.txt", None, problem,
                                                 "pip install -r requirements-dev.txt")])
    if not (ctx.root / CONTRACT_TESTS).is_dir():
        return Result(FAILED, "no contract tests", [Finding(CONTRACT_TESTS, None, "the folder is gone",
                                                            "bring tests/contracts back")])
    cmd = [ctx.python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line", "-rfEs",
           CONTRACT_TESTS]
    code, out = run_tool(ctx, cmd, timeout=600)
    counts = _pytest_counts(out)
    detail = ", ".join(f"{n} {k}" for k, n in counts.items()) if counts else ""
    findings = _test_findings(ctx, out)
    skipped, skip_findings = _skips(ctx, out)
    findings += skip_findings
    detail += f" ({skipped})" if skipped else ""
    if code and not findings:
        findings.append(Finding(CONTRACT_TESTS, None, out.strip()[-400:], "run pytest by hand"))
    if code == 5 and not counts:
        return Result(FAILED, "pytest collected no contract tests", findings)
    return Result(FAILED if code or skip_findings else PASSED, detail, findings)


# ── The robot ────────────────────────────────────────────────────────────────

def c_declaration_order(ctx: Context) -> Result:
    files = [p for p in tracked_files(ctx.root) if p.startswith("firmware/") and p.endswith(".c")
             and "managed_components" not in p and "/build" not in p]
    findings = [Finding(path, line, what, "declare it above its first use, or move the use down")
                for path in files for line, what in c_order.check(ctx.root / path)]
    return Result(FAILED if findings else PASSED, f"{len(files)} files", findings)


def _idf_build(ctx: Context, then: list[str] | None = None) -> tuple[Result | None, str]:
    """A real build of the robot brain in a throwaway folder, and ``then`` run on that build
    (`size`); a Result when it could not run or failed, and what ``then`` printed."""
    idf = tools.idf_command()
    if idf is None:
        return Result(BLOCKED, "ESP-IDF is not installed here",
                      [Finding("firmware/brain-core", None, f"no idf.py and no {tools.IDF_ACTIVATE}",
                               f"install ESP-IDF {tools.IDF_VERSION}")]), ""
    project = ctx.root / "firmware/brain-core"
    code, out = run_tool(ctx, idf + ["--version"], cwd=project, timeout=120)
    if tools.IDF_VERSION not in out:
        return Result(BLOCKED, f"ESP-IDF here is not {tools.IDF_VERSION}: {out.strip()[-80:]}"), ""
    # secrets.h is not in git (the Wi-Fi password, the voice key); the compiler needs only its
    # names, so a build without one uses the example and takes it away again.
    secrets = project / "main/secrets.h"
    placeholder = not secrets.exists()
    if placeholder:
        secrets.write_text((project / "main/secrets.example.h").read_text())
    after = ""
    try:
        with tempfile.TemporaryDirectory(prefix="gate-idf-") as build:
            code, out = run_tool(ctx, idf + ["-B", build, "build"], cwd=project, timeout=2400)
            if code == 0 and then:
                code, after = run_tool(ctx, idf + ["-B", build, *then], cwd=project, timeout=600)
                out = after if code else out
    finally:
        if placeholder:
            secrets.unlink()
    findings = [Finding(_rel(ctx, m.group(1)), int(m.group(2)), m.group(3),
                        "fix the code the compiler names")
                for m in re.finditer(r"^(\S+?\.[ch]):(\d+):\d+: error: (.+)$", out, re.M)]
    if code and not findings:
        findings.append(Finding("firmware/brain-core", None, out.strip()[-400:],
                                "run idf.py build by hand"))
    return (Result(FAILED, findings=findings) if code else None), after


def robot_build(ctx: Context) -> Result:
    failed, _ = _idf_build(ctx)
    return failed or Result(PASSED)


def robot_on_board(ctx: Context) -> Result:
    return Result(NEEDS_ROBOT, "what the board does is not tried here",
                  [Finding("firmware/brain-core", None, "flash the dev build and talk to her",
                           "scripts/publish_firmware.py --flash-lan <robot ip>")])


# ── The app ──────────────────────────────────────────────────────────────────

def _no_xcode(ctx: Context) -> Result | None:
    code, _ = run_tool(ctx, ["xcrun", "--find", "swiftc"], timeout=60)
    return None if code == 0 else Result(BLOCKED, "Xcode is not installed here")


def swiftlint_report(ctx: Context) -> tuple[list[dict], dict[str, dict[str, int]]] | Result:
    """Every SwiftLint finding, and their count by file and rule; a Result when it cannot run."""
    binary = tools.swiftlint()
    if binary is None:
        return Result(BLOCKED, f"SwiftLint {tools.SWIFTLINT_VERSION} is not here",
                      [Finding(".swiftlint.yml", None, "the pinned SwiftLint is missing",
                               "python3 scripts/gate tools")])
    code, out = run_tool(ctx, [binary, "lint", "--config", ".swiftlint.yml", "--quiet",
                               "--reporter", "json"], timeout=600)
    try:
        # The report, without what SwiftLint says about its own config after it.
        items = json.JSONDecoder().raw_decode(out[out.index("["):])[0] if "[" in out else []
    except ValueError:
        return Result(FAILED, "SwiftLint said something that is not its report",
                      [Finding(".swiftlint.yml", None, out.strip()[-300:], "run swiftlint by hand")])
    now: dict[str, dict[str, int]] = {}
    for item in items:
        path = _rel(ctx, item["file"])
        item["path"] = path
        rules = now.setdefault(path, {})
        rules[item["rule_id"]] = rules.get(item["rule_id"], 0) + 1
    return items, now


def swiftlint(ctx: Context) -> Result:
    report = swiftlint_report(ctx)
    if isinstance(report, Result):
        return report
    items, now = report
    allowed = debt.load(ctx.root / "scripts/gate/baseline.json")["swiftlint"]
    findings = []
    for item in items:
        if item["severity"].lower() == "error":
            findings.append(Finding(item["path"], item["line"], item["reason"],
                                    f"fix the code ({item['rule_id']} is an error)"))
    over = {(p, r) for p, rules in now.items() for r, n in rules.items()
            if n > allowed.get(p, {}).get(r, 0)}
    for item in items:
        if (item["path"], item["rule_id"]) in over and item["severity"].lower() != "error":
            findings.append(Finding(item["path"], item["line"], item["reason"],
                                    f"fix the code; {item['rule_id']} warnings here may not grow"))
    count = sum(sum(r.values()) for r in now.values())
    lower = sum(1 for p, rules in allowed.items() for r, n in rules.items()
                if now.get(p, {}).get(r, 0) < n)
    detail = f"{count} warnings, the baseline allows {sum(sum(r.values()) for r in allowed.values())}"
    if lower:
        detail += f"; {lower} baseline entries can come down: python3 scripts/gate baseline"
    return Result(FAILED if findings else PASSED, detail, findings)


def swift_typecheck(ctx: Context) -> Result:
    blocked = _no_xcode(ctx)
    if blocked:
        return blocked
    # Not Finder's copies ("View 2.swift"), which are never part of the app.
    sources = sorted(p for p in tracked_files(ctx.root)
                     if p.startswith("ios/SandyApp/") and p.endswith(".swift")
                     and not re.search(r" \d+(/|\.swift$)", p))
    code, sdk = run_tool(ctx, ["xcrun", "--sdk", "iphoneos", "--show-sdk-path"], timeout=60)
    if code:
        return Result(BLOCKED, "the iPhone SDK is not installed here")
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as listing:
        listing.write("\n".join(str(ctx.root / p) for p in sources))
    try:
        code, out = run_tool(ctx, ["xcrun", "swiftc", "-typecheck", "-sdk", sdk.strip(), "-target",
                                   "arm64-apple-ios18.0", "-swift-version", "5",
                                   f"@{listing.name}"], timeout=1200)
    finally:
        os.unlink(listing.name)
    findings = [Finding(_rel(ctx, m.group(1)), int(m.group(2)), m.group(3),
                        "fix the code the compiler names")
                for m in re.finditer(r"^(\S+?\.swift):(\d+):\d+: error: (.+)$", out, re.M)]
    if code and not findings:
        findings.append(Finding("ios/SandyApp", None, out.strip()[-400:], "build it in Xcode"))
    return Result(FAILED if code else PASSED, f"{len(sources)} files", findings)


def layout_engine_tests(ctx: Context) -> Result:
    blocked = _no_xcode(ctx)
    if blocked:
        return blocked
    code, out = run_tool(ctx, ["swift", "test"], cwd=ctx.root / "ios", timeout=1200)
    findings = [Finding(_rel(ctx, m.group(1)), int(m.group(2)), m.group(3),
                        "fix the engine or the test")
                for m in re.finditer(r"^(\S+?\.swift):(\d+): error: (.+)$", out, re.M)]
    if code and not findings:
        findings.append(Finding("ios/Package.swift", None, out.strip()[-400:], "run swift test in ios/"))
    m = re.search(r"Executed (\d+) tests?, with (\d+) failures?", out)
    detail = f"{m.group(1)} tests, {m.group(2)} failed" if m else ""
    return Result(FAILED if code else PASSED, detail, findings)


def app_build_and_tests(ctx: Context) -> Result:
    blocked = _no_xcode(ctx)
    if blocked:
        return blocked
    code, out = run_tool(ctx, ["xcodebuild", "-version"], timeout=60)
    if code:
        return Result(BLOCKED, "xcodebuild cannot run here")
    simulator = os.environ.get("SANDY_SIM", "iPhone 16 Pro")
    code, listing = run_tool(ctx, ["xcrun", "simctl", "list", "devices", "available"], timeout=120)
    if simulator not in listing:
        return Result(BLOCKED, f"no {simulator} simulator here",
                      [Finding("scripts/run_ios_tests.sh", None, "the simulator is missing",
                               "add it in Xcode, or name another one in SANDY_SIM")])
    code, out = run_tool(ctx, ["zsh", "scripts/run_ios_tests.sh"], timeout=3600)
    findings = []
    for m in re.finditer(r"^(\S+?\.swift):(\d+):\d+: error: (.+)$", out, re.M):
        findings.append(Finding(_rel(ctx, m.group(1)), int(m.group(2)), m.group(3),
                                "fix the code the compiler names"))
    for m in re.finditer(r"^FAILED (\S+): (.*)$", out, re.M):
        findings.append(Finding("ios/SandyAppTests", None, f"{m.group(1)}: {m.group(2)[:200]}",
                                "open ios/test-results/latest/result.xcresult in Xcode"))
    if code and not findings:
        findings.append(Finding("ios/test-results/latest/log.txt", None, out.strip()[-300:],
                                "read the log"))
    m = re.search(r"passed: (\d+)\s+failed: (\d+)", out)
    detail = f"{m.group(1)} passed, {m.group(2)} failed" if m else ""
    return Result(FAILED if code else PASSED, detail, findings)


# ── Speed ────────────────────────────────────────────────────────────────────
# What is measured, and against what, is speed.py; which queries no index serves, queries.py.

def _free(ctx: Context) -> Result | None:
    """Blocked while anything else builds or tests on this Mac: its number would say nothing."""
    others = speed.busy()
    if not others:
        return None
    return Result(BLOCKED, f"this Mac is busy ({len(others)} others): not measured",
                  [Finding("scripts/gate/speed.py", None, f"also running: {others[0]}",
                           "measure when nothing else builds or tests here")])


def _said(numbers: dict) -> str:
    return ", ".join(f"{k} {int(v) if float(v).is_integer() else v}" for k, v in numbers.items())


def _against_budget(ctx: Context, section: str, numbers: dict, *, size: bool = False) -> Result:
    # A time is worth something only if the Mac was still free when it ended; a size is the same
    # on a busy one.
    busy_after = None if size else _free(ctx)
    if busy_after:
        return busy_after
    if ctx.record:
        speed.record(section, numbers, size=size)
        return Result(PASSED, f"measured and kept: {_said(numbers)}")
    over = speed.over(section, numbers, size=size)
    if over is None:
        return Result(BLOCKED, f"no budget yet (measured {_said(numbers)})",
                      [Finding("scripts/gate/speed.json", None, f"no {section} budget measured",
                               "python3 scripts/gate speed --record, on a free Mac")])
    findings = [Finding("scripts/gate/speed.json", None, f"{name}: {now:g}, over its budget {cap:g}",
                        "find what made it slower; a budget is raised only by a new measurement")
                for name, now, cap in over]
    return Result(FAILED if findings else PASSED, _said(numbers), findings)


def query_indexes(ctx: Context) -> Result:
    """Every query the server's code makes in the tests, held to the indexes it makes."""
    problem = tools.python_tool_problem(ctx.python, "pytest")
    if problem:
        return Result(BLOCKED, problem)
    with tempfile.TemporaryDirectory(prefix="gate-q-") as tmp:
        log = Path(tmp) / "queries.json"
        env = {"SANDY_QUERY_LOG": str(log),
               "PYTHONPATH": os.pathsep.join([str(ctx.root / "tests"), os.environ.get("PYTHONPATH", "")])}
        code, out = run_tool(ctx, [ctx.python, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                                   "-p", "query_recorder", "--tb=no", "tests/"], env=env, timeout=3600)
        if not log.exists():
            return Result(FAILED, "the tests wrote down no query",
                          [Finding("tests/query_recorder.py", None, out.strip()[-300:], "run it by hand")])
        records = queries.load(log.read_text(encoding="utf-8"))
    code, boot = run_tool(ctx, [ctx.python, "-c", queries.BOOT],
                          env={"PYTHONPATH": str(ctx.root / "cloud")}, timeout=300)
    try:
        indexes = json.loads(boot.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return Result(FAILED, "the server's boot indexes could not be read",
                      [Finding("scripts/gate/queries.py", None, boot.strip()[-300:], "run BOOT by hand")])
    unserved = queries.unserved(records, indexes)
    if ctx.record:
        path = ctx.root / "scripts/gate/baseline.json"
        old = debt.load(path)
        # The first record writes the list; after it, a record only takes names off it.
        first = "queries" not in json.loads(path.read_text(encoding="utf-8"))
        kept = sorted(unserved) if first else debt.tightened(old, {"queries": sorted(unserved)})["queries"]
        path.write_text(debt.dump({**old, "queries": kept}), encoding="utf-8")

    def say(name):
        r = unserved[name]
        where, _, line = r["where"].rpartition(":")
        return [Finding(where, int(line), f"{r['collection']}.{r['method']} on "
                        f"{', '.join(r['filter']) or 'nothing'}: no index serves it",
                        "filter on a field an index starts with, or report the index it needs")]
    result = _against_baseline(ctx, "queries", sorted(unserved), say)
    result.detail = f"{len(records)} queries, {len(unserved)} no index serves" + (
        f"; {result.detail}" if result.detail else "")
    return result


def server_speed(ctx: Context) -> Result:
    blocked = _free(ctx)
    if blocked:
        return blocked
    code, out = run_tool(ctx, [ctx.python, str(ctx.root / "scripts/gate/speed_server.py")],
                         env={"PYTHONPATH": str(ctx.root / "cloud")}, timeout=1200)
    if code:
        return Result(FAILED, "the answers could not be timed",
                      [Finding("scripts/gate/speed_server.py", None, out.strip()[-300:], "run it by hand")])
    return _against_budget(ctx, "server", speed.server_numbers(out))


def app_start(ctx: Context) -> Result:
    blocked = _no_xcode(ctx) or _free(ctx)
    if blocked:
        return blocked
    code, out = run_tool(ctx, ["zsh", "scripts/run_ios_tests.sh",
                               "-only-testing:SandyAppUITests/SandyAppUITests/testLaunchPerformance"],
                         timeout=3600)
    log = ctx.root / "ios/test-results/latest/log.txt"
    numbers = speed.launch_numbers(log.read_text(errors="replace") if log.exists() else out)
    if code or numbers is None:
        return Result(FAILED, "the start could not be timed",
                      [Finding("ios/test-results/latest/log.txt", None, out.strip()[-300:], "read the log")])
    return _against_budget(ctx, "app", numbers)


def app_scrolling(ctx: Context) -> Result:
    return Result(BLOCKED, "needs a signed-in account with rows on the simulator: not measured",
                  [Finding("ios/SandyAppUITests", None, "the simulator has no account and no server",
                           "time it in Instruments on a signed-in phone")])


def firmware_size(ctx: Context) -> Result:
    blocked = _free(ctx)
    if blocked:
        return blocked
    failed, out = _idf_build(ctx, ["size", "--format", "json2"])
    if failed:
        return failed
    try:
        numbers = speed.firmware_numbers(out[out.index("{"):])
    except (ValueError, KeyError):
        return Result(FAILED, "idf.py size said something that is not its report",
                      [Finding("firmware/brain-core", None, out.strip()[-300:], "run idf.py size by hand")])
    return _against_budget(ctx, "robot", numbers, size=True)


def _check(name: str, areas: set[str], levels: frozenset[str], run) -> Check:
    return Check(name, frozenset(areas), levels, run)


CHECKS: list[Check] = [
    _check("repo: no secrets in the tree", {"repo"}, FAST_FULL, secret_scan),
    _check("repo: no secrets in the history", {"repo"}, SECURITY, secret_history),
    _check("repo: no secrets in this branch's commits", {"repo"}, FAST_FULL, secret_in_new_commits),
    _check("repo: no known holes in the libraries", {"server", "app", "robot"}, SECURITY,
           vulnerable_libraries),
    _check("repo: the baseline only shrinks", {"repo"}, FAST_FULL, baseline_only_shrinks),
    _check("repo: no file grows too big", {"repo"}, FAST_FULL, file_size),
    _check("repo: no new repeated code", {"repo"}, FAST_FULL, duplicate_code),
    _check("repo: no new unused code", {"repo"}, FAST_FULL, unused_code),
    _check("repo: a fix carries its test", {"repo"}, FAST_FULL, fixes_carry_a_test),
    _check("server: nothing private in a log line", {"server"}, FAST_FULL, private_in_logs),
    _check("server: ruff", {"server"}, FAST_FULL, ruff),
    _check("server: bandit", {"server"}, FAST_FULL, bandit),
    _check("server: tests", {"server"}, FAST_FULL, server_tests),
    _check("repo: the contracts between the parts hold", {"repo"}, CONTRACTS, contracts),
    _check("robot: declaration order (C)", {"robot"}, FAST_FULL, c_declaration_order),
    _check("robot: build (ESP-IDF)", {"robot"}, FULL, robot_build),
    _check("robot: on the board", {"robot"}, FULL, robot_on_board),
    _check("app: SwiftLint", {"app"}, FAST_FULL, swiftlint),
    _check("app: type check", {"app"}, FULL, swift_typecheck),
    _check("app: layout engine tests", {"app"}, FULL, layout_engine_tests),
    _check("app: build and tests (simulator)", {"app"}, FULL, app_build_and_tests),
    _check("server: every query has an index", {"server"}, SPEED, query_indexes),
    _check("server: answer times", {"server"}, SPEED, server_speed),
    _check("app: start", {"app"}, SPEED, app_start),
    _check("app: scrolling", {"app"}, SPEED, app_scrolling),
    _check("robot: firmware size and memory", {"robot"}, SPEED, firmware_size),
]
