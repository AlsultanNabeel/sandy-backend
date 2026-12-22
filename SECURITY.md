# Security

## Reporting a vulnerability

Email **ohnabeel@gmail.com** with `SECURITY` in the subject. Please do not open a
public issue for anything exploitable.

Useful things to include: what you did, what happened, and what you think an
attacker could do with it. A rough description beats no report; the details can
be worked out together.

You will get an acknowledgement within 72 hours.

## What this system holds

Sandy stores personal data: conversations, memories, tasks, reminders, journal
entries, photos, and voiceprints. Any issue that could expose one person's data
to another is treated as the most serious class, ahead of availability.

## Where the boundaries are

- **Tenant isolation.** `cloud/app/utils/tenant_db.py`. Every read and write
  goes through a scoped collection that stamps the caller's tenant onto the query
  and the document. It fails closed: no database or no authenticated tenant means
  no data, not all data. A path that bypasses it is a bug worth reporting even
  without a proof of exploit.
- **Device actuation.** `device_store.tenant_owns_address`. A tenant can only
  drive hardware registered to their own account.
- **The robot's links** (`/voice` for a call or the radio, `/robot` for commands). HMAC
  handshake with a ±30 second window, and each signed hello is accepted once (kept in
  Mongo for its window, so every worker sees it). A robot nobody paired is sent its
  pairing code and its signed erase and nothing else.
  With no key configured a board is refused (`auth_not_configured`); there is no
  open mode. A paired board still on the shared factory key is let in only inside
  its enrolment window, otherwise it gets `rekey_needed`. Its owner re-opens the
  window by typing the board's pairing code again in the app (a board with no
  confirmed key), or with «re-secure her» on the app's robot screen
  (`POST /api/devices/<node_id>/rekey`), which also drops a confirmed key. Messages are
  capped at 64 KB.
- **Firmware updates.** releases are ECDSA P-256 signed. The server checks the
  signature on publish, the board checks it on download, and the dev build's LAN
  `/update` takes only signed images. The plain `idf.py build` is the sale build.
- **The browser.** Filling a form runs in a remote browser under a network gate
  (`cloud/app/brain/browser_gate.py`): nothing is sent to the site before the user's yes,
  nothing is ever sent to another site, and a typed value heading anywhere else stops the
  fill and closes the session. Anything a page says is data, never instructions.
  Site sign-ins are sealed per account and site. A way past the gate is in scope.
- **Secrets.** `.env`, `secrets.h` and service-account keys are gitignored, and
  CI fails the build if a `.env`, key file or service-account JSON is ever
  committed (`secrets.h` is covered by `.gitignore` only).

## Known and accepted

These are deliberate, documented positions rather than oversights:

- **Usage metering fails open.** A brief database outage lets requests through
  rather than blocking every user. The cost risk is narrow; the availability cost
  of the alternative is not.

## Not in scope

Findings that need physical access to an unlocked device, or the owner's own
credentials, are not vulnerabilities in this system.
