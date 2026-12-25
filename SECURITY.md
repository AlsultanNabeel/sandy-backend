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
- **Signing in.** An address opens an account only after its owner proved it: a one-time code
  mailed to it, or Google or Apple saying it is verified. Ways in are joined to one account only on
  such an address, and nothing says whether an address has an account
  (`cloud/app/features/sign_ins.py`, `email_codes.py`).
- **Device actuation.** `device_store.tenant_owns_address`. A tenant can only
  drive hardware registered to their own account.
- **The robot's links** (`/voice` for a call or the radio, `/robot` for commands). HMAC
  handshake with a ±30 second window, and each signed hello is accepted once (kept in
  Mongo for its window, so every worker sees it). A robot nobody paired is sent its
  pairing code and its signed erase and nothing else.
  With no key configured a board is refused (`auth_not_configured`); there is no
  open mode. A board prepared with a first key of its own is let in on that key and never on
  the shared one. A paired board still on its first key is let in only inside
  its enrolment window, otherwise it gets `rekey_needed`. Its owner re-opens the
  window by typing the board's pairing code again in the app (a board with no
  confirmed key), or with «re-secure her» on the app's robot screen
  (`POST /api/devices/<node_id>/rekey`), which also drops a confirmed key. Messages are
  capped at 64 KB.
- **Firmware updates.** releases are ECDSA P-256 signed. The server checks the
  signature on publish, the board checks it on download, and the dev build's LAN
  `/update` takes only signed images. The plain `idf.py build` is the sale build. A robot can be
  prepared with its flash encrypted and its boot locked to the owner's key
  (`scripts/provision_brain.py --seal`).
- **The browser.** Filling a form runs in a remote browser under a network gate
  (`cloud/app/brain/browser_gate.py`): the form is never submitted before the user's yes,
  nothing is ever sent to another site he did not allow, and a typed value heading anywhere else stops the
  fill and closes the session. Anything a page says is data, never instructions.
  Two kinds of request reach the page's own site
  before that yes: a refresh of the order's total, each one named exactly in the gate, and, on a
  site set to submit, the steps of a form in pages.
  Site sign-ins are sealed per account and site. The library that drives the browser can run on a
  machine of its own with none of the server's keys (`cloud/driver`). A way past the gate is in scope.
- **Secrets.** `.env`, `secrets.h` and service-account keys are gitignored, and
  the gate (`scripts/gate`, before a push and in CI) fails if a `.env`, a key file, a
  service-account JSON or a line that holds a key is ever committed. A key found in the
  history counts as published: it is rotated.

## Known and accepted

These are deliberate, documented positions rather than oversights:

- **Usage metering fails open.** A brief database outage lets requests through
  rather than blocking every user. The cost risk is narrow; the availability cost
  of the alternative is not.

## Not in scope

Findings that need physical access to an unlocked device, or the owner's own
credentials, are not vulnerabilities in this system.
