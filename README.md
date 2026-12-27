# Sandy

Sandy is a voice-first personal assistant. She lives in a small desktop robot and
in a companion app for iPhone. You talk, she answers in her own voice,
she remembers you across sessions, and her personality can be tuned per user.

> **Goal number one: low-latency voice.** You speak, Sandy understands, Sandy
> answers back, with almost no delay. Every decision in this project is measured
> against that goal.

This repository holds the whole system: the backend, the iPhone app, and the
firmware for the robot's one board.

**What she does, in plain words:** [FEATURES.md](FEATURES.md). **How it's built,
every layer and why it is shaped that way:** [ARCHITECTURE_MAP.md](ARCHITECTURE_MAP.md).
**The rules every change follows:** [CONVENTIONS.md](CONVENTIONS.md). **How the app's pages
are arranged:** [UI_CUSTOMIZATION.md](UI_CUSTOMIZATION.md). **Security:**
[SECURITY.md](SECURITY.md).

---

## How you reach her

| Surface | What it is |
|---|---|
| The robot | One ESP32-S3 board with two mics, a speaker, a display face, a neck servo, a buzzer, an LED and an IR remote. Streams audio live to the backend over a WebSocket. |
| iPhone app | SwiftUI client: chat, voice, and the control surface for the robot and your own devices. |

Same personality, same backend, same memory. Only the transport changes.

---

## Voice pipeline

Real-time, not file-based. The robot streams raw audio and gets audio back:

```
mic (I2S)  →  firmware  →  wss://…/voice   (HMAC handshake, anti-replay)
                              ↓
                       voice_ws session
                         ├─ speaker verification (local CAM++ via sherpa-onnx)
                         ├─ voice activity detection
                         ├─ tool dispatch (same tools as the text path)
                         └─ memory write-back
                              ↓
                       Gemini Live  →  audio back  →  speaker + lip-sync
```

The apps additionally fetch `POST /api/voice/tts` for Sandy's synthesized voice.

---

## The agent

One model call with native tools, in a loop (`cloud/app/brain/`):

```
held confirmation?  →  fast path (a bare device command, no model)  →
model  →  tool calls  →  results  →  model  …  (at most 6 calls)  →  reply
```

The everyday tools are always there (`brain/tools.py`): `remember`, `recall`, `list_add`,
`list_update`, `list_delete`, `log_update`, `log_delete`, `schedule`, `schedule_update`,
`schedule_cancel`, `summarize`, `device_control`, `device_state`, `web_search`, `weather`,
`image` and `undo`. They read and write three
collections (the *blocks*): a log of what happened, lists of things to do, and schedules
of things that fire. Their kinds come from one table (`blocks/kinds.py`), so a new kind
of list or log entry is a row there, not new code. A change that can be undone happens
at once and she offers undo; emptying a list or deleting more than five rows waits for a yes.

What the app's own screens do has its tools too, for every account: the focus session,
notifications, remotes, devices, settings, the page layout, the photo album and the robot's
history. Each newer feature brings its own in its own module, `brain/tools_<feature>.py`,
behind a switch in `SANDY_FLAGS` (the list is in [FEATURES.md](FEATURES.md)). A chat step is
sent only the groups of tools the message needs (`brain/tool_groups.py`). The voice session runs
the same tools, plus `confirm` and `end_call`.

## Memory

| Layer | Backing store |
|---|---|
| Short-term conversation | `sandy_stm`, one document per thread, TTL-expired; every channel sees the last turns of the others |
| What she knows | `fact` entries in the log, and the onboarding profile |
| Recall | the log's entries by embedding through the Atlas vector index `entries_vector` (the tenant in its filter; `scripts/ensure_vector_index.py` makes it), text search without a key |
| Emotional moments | `mood` entries, the user's words Fernet-encrypted |
| Journal | `journal` entries, the text Fernet-encrypted |

## Multi-tenancy

Every data operation goes through `ScopedCollection` (`cloud/app/utils/tenant_db.py`),
which stamps the caller's tenant onto every query and every insert. A caller
cannot widen its own scope. With no database *or* no authenticated tenant
`scoped(...)` returns `None`, and every store treats that as "read nothing, write nothing".

---

## Features

Chat and calls, memory, lists and reminders, skills, tables, pages, scheduled tasks,
rules and routines, the browser, the radio, listening mode, background jobs, people,
the day brief and hub, the robot's face, devices and scenes. Each one, with how you use
it and its safety rules, is in [FEATURES.md](FEATURES.md).

---

## Stack

```
Python 3.11 · Flask + gunicorn      backend
MongoDB                             all memory and feature stores
Azure OpenAI                        primary brain (chat with tools, vision)
Gemini                              Live voice and TTS
OpenAI                              fallback when Azure fails
Exa                                 web research
ESP-IDF                             firmware (one ESP32-S3 board)
SwiftUI                             iPhone client
Heroku                              deployment
```

---

## Repository layout

```
cloud/            backend
  app/brain/        the agent: loop, tools, memory, confirmation, persona
  app/blocks/       the log, the lists, the schedules, and the kinds table
  app/api/          HTTP routes and the /voice WebSocket
  app/features/     devices, nodes, scenes, focus, photos, users, research …
  app/integrations/ external clients
  app/services/     APNs push, the schedule runner and the nudge scheduler
  app/utils/        tenancy, background thread pool, circuit breaker, profiles
firmware/
  brain-core/     ESP32-S3 robot brain (ESP-IDF, C), the only board
ios/              iPhone client (SwiftUI)
tests/  scripts/
```

---

## Running it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env   # repo root; .env.example lists every variable the code reads
# Boot refuses to start without MONGODB_URI and a chat brain: the Azure trio
# (AZURE_OPENAI_ENDPOINT · AZURE_OPENAI_API_KEY · AZURE_OPENAI_CHAT_DEPLOYMENT)
# or OPENAI_API_KEY. Set JWT_SECRET too, or every login/token is refused.
# Every other key is optional; a missing one only disables its own feature.

python cloud/serve_api.py            # local dev server, port 8080
```

Production runs under gunicorn:

```
web: gunicorn --chdir cloud wsgi:app --workers 1 --threads 48 --timeout 120 --graceful-timeout 25 --log-file -
```

Health check: `GET /health` (503 when the database is down or the reminders stopped ticking).

## Tests

```bash
pip install -r requirements-dev.txt   # pinned test and lint tools
python3 scripts/gate fast             # what your change touches, about a minute
python3 scripts/gate full             # every check
python3 scripts/gate contracts        # only what the server, the app and the robot agree on
```

The gate ([`scripts/gate/README.md`](scripts/gate/README.md)) is the one command for the tests,
ruff, bandit, the secret scan, the firmware build, SwiftLint and the app's tests. CI and the
pre-push hook run the same command.

The database is backed up every night, encrypted, by `.github/workflows/db-backup.yml`;
[`BACKUPS.md`](BACKUPS.md) has the setup and the restore.

## The iPhone app

Everything is in `ios/`: the Xcode project (`SandyApp.xcodeproj`), the app
(`SandyApp/`), the widget, the share extension and the tests. There's no second copy.

1. Open `ios/SandyApp.xcodeproj`. The targets use synchronized groups, so a new file
   under `SandyApp/` is picked up with no project edits.
2. Signing & Capabilities: your team. While signing with a free personal team, Push
   Notifications and Sign in with Apple stay off (they come back with the paid account).
3. Build and run from the Xcode GUI. `xcodebuild` on the command line hangs on the
   iCloud-synced folder.

The app talks to production by default (`Core/Networking/Backend.swift`). Sign-in is
Apple, Google or email.

**App tests** live in `ios/SandyAppTests/`, outside `ios/SandyApp/` on purpose: the app
target compiles everything under its own folder, and it doesn't link XCTest. Press `⌘U`
in Xcode, or run `scripts/run_ios_tests.sh` (add `-only-testing:SandyAppTests/<Suite>` for
less). Every run is kept in `ios/test-results/<date-time>/` (`latest` points at the
newest): the log, the result bundle, and `failures.txt` naming each failed test. Tests
never touch the network: `StubNetwork.install { request in (status, body) }` answers
every request, and `TestClient.make()` keeps its token in memory so a test never signs
the app out.

## The firmware

`firmware/brain-core/`, ESP-IDF v6.0.1, the robot's only board. `idf.py build` is the
sale build. Pins and parts are in [HARDWARE.md](firmware/brain-core/HARDWARE.md)
(generated from the code by `scripts/gen_hardware_doc.py`) and the wiring in
[WIRING.md](firmware/brain-core/WIRING.md). Releases are signed and pulled over the air
(`scripts/publish_firmware.py`).
