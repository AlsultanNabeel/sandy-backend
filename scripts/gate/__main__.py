"""Is Sandy healthy? One command, the same on a laptop, in the pre-push hook and in CI.

    python3 scripts/gate fast            what this change touches, in about a minute
    python3 scripts/gate full            everything this change touches, every check
    python3 scripts/gate full --all      everything, whatever changed (CI on main)
    python3 scripts/gate speed           the speed level: query indexes, server answers, app start
                                         and scrolling, firmware size and memory, on a free Mac
        --record       keep what was measured as the numbers and budgets (speed.json)
        --base REF     compare with REF (default origin/main) to see what changed
        --area NAME    only the checks of server, app, robot or repo (CI runs one job each)
        --check NAME   only this check, by its name; --not-check NAME: every other one (CI's two
                       Mac jobs split the app's checks this way, so a new one is never left out)
        --ci           a blocked check fails too: CI must have every tool
    python3 scripts/gate baseline        lower baseline.json to today's debt (never raises it)
    python3 scripts/gate tools           fetch the pinned SwiftLint into .gate-tools/
    python3 scripts/gate touched NAME    print true when the change touches that area

Exit code 0 when nothing failed, 1 when something did.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import checks  # noqa: E402
import core  # noqa: E402
import debt  # noqa: E402
import tools  # noqa: E402


def _context(args, level: str) -> core.Context:
    root = core.ROOT
    base = args.base or core.default_base(root)
    changed = None if getattr(args, "all", False) else core.changed_files(root, base)
    return core.Context(root=root, level=level, changed=changed,
                        touched=core.touched_areas(changed), ci=getattr(args, "ci", False),
                        base=base, record=getattr(args, "record", False))


def _run(args) -> int:
    ctx = _context(args, args.command)
    if ctx.changed is None:
        why = "--all" if args.all else f"no base to compare with ({ctx.base or 'none'})"
        print(f"gate {ctx.level}: every area ({why})")
    else:
        print(f"gate {ctx.level}: {len(ctx.changed)} files changed since {ctx.base}, touching "
              f"{', '.join(sorted(ctx.touched)) or 'nothing'}")
    only = frozenset(args.area) if args.area else None
    chosen = [c for c in checks.CHECKS
              if (not args.check or c.name in args.check) and c.name not in (args.not_check or ())]
    counts = core.run_checks(chosen, ctx, only)
    if counts[core.FAILED] or (ctx.ci and counts[core.BLOCKED]):
        return 1
    return 0


def _baseline(args) -> int:
    root = core.ROOT
    path = root / "scripts/gate/baseline.json"
    files = core.tracked_files(root)
    now = {"size": debt.sizes(root, files), "duplicates": debt.duplicates(root, files),
           "unused": debt.unused(root, files)}
    ctx = core.Context(root=root, level="full", changed=None, touched=frozenset(core.AREAS),
                       ci=False, base=None)
    report = checks.swiftlint_report(ctx)
    if isinstance(report, core.Result):
        print(f"swiftlint section kept as it is: {report.detail}")
    else:
        now["swiftlint"] = report[1]
    if args.init:
        if path.exists():
            print("baseline.json exists already; it only comes down, with no --init")
            return 1
        now.setdefault("swiftlint", {})
        path.write_text(debt.dump(now), encoding="utf-8")
        print(f"wrote {path}")
        return 0
    old = debt.load(path)
    raised = debt.grown(old, {**old, **now})
    new = debt.tightened(old, now)
    path.write_text(debt.dump(new), encoding="utf-8")
    lowered = sum(1 for _ in _differences(old, new))
    print(f"baseline: {lowered} entries came down")
    if raised:
        print("debt above the baseline, fix it in the code (the baseline is not raised):")
        for line in raised:
            print(f"  {line}")
        return 1
    return 0


def _differences(old: dict, new: dict):
    for section in debt.SECTIONS:
        if section in debt.LISTS:
            yield from set(old[section]) - set(new[section])
        else:
            for key, value in old[section].items():
                if new[section].get(key) != value:
                    yield key


def main(argv: list[str]) -> int:
    core.leave_the_hooks_repo()
    parser = argparse.ArgumentParser(prog="gate", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for level in core.LEVELS:
        p = sub.add_parser(level)
        p.add_argument("--base")
        p.add_argument("--all", action="store_true")
        p.add_argument("--area", action="append", choices=core.AREAS)
        p.add_argument("--ci", action="store_true")
        names = [c.name for c in checks.CHECKS]
        p.add_argument("--check", action="append", choices=names, metavar="NAME")
        p.add_argument("--not-check", action="append", choices=names, metavar="NAME")
        if level == "speed":
            p.add_argument("--record", action="store_true")
    b = sub.add_parser("baseline")
    b.add_argument("--init", action="store_true")
    sub.add_parser("tools")
    t = sub.add_parser("touched")
    t.add_argument("area", choices=core.AREAS)
    t.add_argument("--base")
    t.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)

    if args.command in core.LEVELS:
        return _run(args)
    if args.command == "baseline":
        return _baseline(args)
    if args.command == "tools":
        print(tools.swiftlint() or tools.fetch_swiftlint())
        return 0
    ctx = _context(args, "fast")
    print("true" if args.area in ctx.touched else "false")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
