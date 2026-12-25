# The gate

One command says whether Sandy is healthy. The laptop, the pre-push hook and CI all run it.

```bash
python3 scripts/gate fast     # what your change touches, for every push
python3 scripts/gate full     # every check on what your change touches
python3 scripts/gate full --all   # everything, whatever changed (CI on main)
python3 scripts/gate contracts   # only the contracts between the server, the app and the robot
python3 scripts/gate security   # the slow and the online security checks
python3 scripts/gate speed --all  # the speed level, on a free Mac (below)
```

Run it with the project's venv (`~/sandy_app_venv/bin/python scripts/gate fast`) so it finds the
pinned test tools of `requirements-dev.txt`. `python3 scripts/gate tools` fetches the pinned
SwiftLint into `.gate-tools/` (not in git).

## What it says

One line per check: passed, failed, skipped (the change does not touch it), blocked (a tool is
missing here) or needs the robot. Skipped and blocked never count as passed. A failure names the
file, the line and what to do. The exit code is 1 when a check failed; with `--ci` a blocked check
fails too, because CI must have every tool.

## What changed decides what runs

The gate compares with `origin/main` (or `--base REF`), commits and uncommitted files both, and
maps each path to the server, the app or the robot (`core.areas_of`). A path it cannot place runs
everything. In fast, the server tests are the ones that name a changed module or import a changed
test helper; when no test names it, or a conftest or a pin changed, all of them run.

## The server tests run in order

Parallel is off: the server tests run in order, one process, as before. `SANDY_GATE_PARALLEL=1` runs them in four processes (pytest-xdist, `PARALLEL` and `parallel()` in `checks.py`), coverage added up from every process.
Off because these failed in it on a loaded Mac: `test_background_never_sleeps`, `test_page_read_bounds`, `test_chat_round_trips`, `test_voice_call_remembers`, `test_weak_network_server`, `test_browser_gate_chrome`; each has a fix committed, not yet proven over many runs.

## Levels and checks

| check | fast | full | contracts | security |
|---|---|---|---|---|
| no secrets in the tree (by name and by words), the baseline only shrinks | yes | yes | | |
| no secrets in this branch's own commits (`base..HEAD`), a secret taken out again included | yes | yes | | |
| a commit that says it fixes a bug changes a test | yes | yes | | |
| no file grows too big, no new repeated code, no new unused code | yes | yes | | |
| no server log line given a person's words, a token or an address | yes | yes | | |
| the contracts between the parts hold (`tests/contracts/`) | yes | yes | yes | |
| ruff, bandit, server tests | yes | yes, all tests with the coverage floor | | |
| C declaration order | yes | yes | | |
| firmware build (ESP-IDF v6.0.1) | | yes | | |
| on the board | | needs the robot | | |
| SwiftLint 0.65.1 | yes | yes | | |
| Swift type check, layout engine tests, app build and tests on a simulator | | yes | | |
| no secrets in the history, on every branch | | | | yes |
| no known holes in the server's, the app's and the robot's libraries | | | | yes |

A new check goes in `CHECKS` in `checks.py`, the one place, tagged with its areas and levels (the
secrets, logs and libraries checks live in `security_checks.py`, listed there too). A new
level is one more name in `core.LEVELS`.

## The contracts

`contracts` runs `tests/contracts/` whole, for any change to the server, the app or the robot, in
fast and full too: the map of every route and socket and who calls it, the one rule of which app
and robot versions are served (`cloud/app/api/compat.py`), how an older one is told to update, and
the shapes the current and the previous app and robot send and read, held against the server's
real code (ARCHITECTURE_MAP §2.9b). A break says the field and who reads it, for example
«`GET /api/items`: `items[].done` is missing, bool expected; app 2, app 1 read it in ListItem».
The server tests leave that folder to it, so each test runs once. In CI it runs in the `test` job,
the one with the server's Python, which installs it for a change to any of the three.

## The speed level

`speed` runs on its own, never inside fast or full: it measures, and a measurement takes minutes.

| check | what |
|---|---|
| server: every query has an index | the whole test suite with `tests/query_recorder.py`, each query the server's code makes held to the indexes it makes as it boots or on first use (`queries.py`; a vector search has its own Atlas index); a new one no index serves fails at its line |
| server: answer times | `speed_server.py`: an account with 300 rows of each kind, each main route asked 40 times and a chat turn with her model replaced (nothing is paid); p95 and the ms spent in database calls |
| app: start | Xcode's launch metric (`SandyAppUITests`), to the sign-in screen |
| app: scrolling | `SandyAppTests/ScrollSpeed`: the chat, My Life and Today filled with made-up data and scrolled end to end and back; the main thread's own ms a frame, on average and at p95. It compares two versions of the app; it is not a phone's number |
| robot: firmware size and memory | a real build, then `idf.py size --format json2`: the image, flash code and data, DIRAM, IRAM, RTC |

A number is taken only when nothing else builds or tests on this Mac (`speed.busy`: another gate,
a pytest, an xcodebuild, an ESP-IDF build), asked before a time is taken and again after it;
otherwise the check says blocked and keeps nothing. A size is the same on a busy Mac. Budgets live in
`speed.json` and come only from a measurement on a free Mac:

```bash
python3 scripts/gate speed --all --record   # measure and keep the numbers and budgets
```

A budget is the number measured with half again on top for a time, never under 1 ms
(`speed.TIME_FLOOR`, so a route measured at 0.0 does not fail on noise), 2% for a size. With no budget
yet a check says blocked, never passed. The queries no index serves today are the `queries` list
of `baseline.json`; it only comes down, and `--record` takes off the ones gone. Mongomock is not
Atlas: its times hold the server's own code to its pace, and the index check is what speaks for
a real account's data.

## Secrets

A secret is found by the file's name (`.env`, a key file) and by its words (a private key, a
cloud, GitHub, model, Slack or Stripe key, a bot token, a database address with its password, a
signed token, a long value given to a name that says secret). A finding is the file, the line and
the kind, never the value. fast and full read this branch's own commits (`base..HEAD`) the same way, since a value taken
out again by a later commit leaves the tree clean; `security` reads every commit on every branch once more: a key once
pushed is published, and the fix is to rotate it. A line the history scan found and a person read
is kept in `leaks.REVIEWED` with why it is no secret; a test's fake value carries
`# gate: not a secret` on its line.

## Nothing private in a log line

What has a shape (an email, a token, a phone number) is taken out of every log line and Sentry
event as it is made (`cloud/app/utils/redact.py`). A person's words have no shape, so `logs.py`
reads every server file and fails a call to a logger that is given a value named as private
(`logs.PRIVATE`: `text`, `prompt`, `reply`, `email`, `token` and the like, as a variable, an
attribute, a `["key"]` or a `.get("key")`, or inside an f-string). The finding is the file, the
line and the name, never the value. A line that only looks private says why on the line:
`# gate: not private, a count`.

## Libraries with known holes

`security` asks the public OSV list (api.osv.dev) about every pin in `constraints.txt`, every
package in the app's `Package.resolved` and the robot's framework and components in
`dependencies.lock`. Critical or high with a fixed version fails. High with no fix fails until
`vuln_exceptions.json` holds it, `{"<id>": {"until": "YYYY-MM-DD", "why": "..."}}`, and is then a
warning until that date. A fix held back by another library waits the same way, under its own
id with an end date and a reason; a new hole in that library still blocks. Medium and low are
said, never failed. A list that cannot be reached, or
answers something else, is blocked, never passed. A hole the list says nothing of counts as high.

## A fix carries its test

A commit whose message says it fixes something (fix, bug, regression, إصلاح and the like) and
changes code must change a test too, one that fails without the fix. When no test can show it
(only the robot or a phone shows it, or it is a setting), the message says so on a line of its
own:

```
No-test: only the robot shows it; it is on the board check list
```

A commit that changes only docs, or only the gate's records (`baseline.json`, `speed.json`,
`vuln_exceptions.json`: numbers, not code), needs nothing. Any other file under `scripts/` is code.

## Skips

The server tests say every skip with its reason, on every run. In CI a skip fails, except the
few in `CI_SKIPS_ALLOWED` in `checks.py`, each with the job that does have the tool. A test that
needs a package from `requirements.txt` imports it; it never skips when it is missing.

## The baseline

`baseline.json` holds today's debt: files over the size limit (800 lines of Python, 1000 of C;
Swift goes by SwiftLint's own `file_length`), repeated code by file, unused names, and SwiftLint's
warnings by file and rule. The gate fails when any of it grows or a new name shows up. The file
can only go down: `python3 scripts/gate baseline` lowers it to what is measured now and never
raises it, and the check "the baseline only shrinks" compares it with main's.

## The pre-push hook

`.githooks/pre-push` runs fast and stops a push that fails it. It is off until the owner turns it
on, once, from the main folder after this reaches main:

```bash
git config core.hooksPath "$(git rev-parse --show-toplevel)/.githooks"
```

That setting is shared by every worktree of the clone. git runs the hook with `GIT_DIR` and its
other variables naming the repo that pushes; the gate drops them as it starts
(`core.leave_the_hooks_repo`), so neither it nor its tests' throwaway repos ever act on that repo. On a branch that has no gate the hook says
so and lets the push go.

## CI

`.github/workflows/tests.yml` keeps its jobs `test`, `firmware` and `ios`. Each gives the gate its
tools and runs it for its area. `ios` is two Macs side by side and is green when both are: `ios-app`
runs the simulator check alone (`--check NAME`), `ios-code` every other one (`--not-check NAME`), so a
new check of the app always lands on one of them. It runs on push only, so a pull request runs once; a new push
cancels the old run of the same branch. Main always runs everything and is never cancelled,
because Heroku waits for it. The `test` job also runs `security --ci` on every push: every
branch's history and the libraries' known holes, with the public list out of reach failing it.

`tests/test_gate.py` plants one fault of each kind in a throwaway repository and checks the gate
catches it.
