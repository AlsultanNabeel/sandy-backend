"""The checks that keep what is private out of git and out of the logs, and the libraries' known
holes: secrets in the tree, in the branch's own commits and in the whole history, private words
in a server log line, and the holes the public list knows (`leaks`, `logs`, `vulns`). Listed in
`CHECKS` in `checks.py` with the rest."""

from __future__ import annotations

import leaks
import logs
import vulns
from core import BLOCKED, FAILED, PASSED, SKIPPED, Context, Finding, Result, tracked_files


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
