# Sandy: architecture map

**Audience: whoever picks this repo up cold.** Read this before touching
anything. It is the map, not the tutorial: it tells you what exists, where it
lives, why it is shaped that way, and which parts are load-bearing.

It is written from the source, so where it contradicts a comment in the code, one of the
two is stale: check, then fix the wrong one. Last full pass against the code: 24 Dec 2026.
What is described below is what exists; what was removed is in git history.

For what she does, in plain words and without the code, read `FEATURES.md`.

**Keep this current.** When you change a contract in here (a channel, a route, an
ownership rule, a boundary), update the section as part of the same commit. A map
that lies is worse than no map.

---

## 0. What the product is

A voice-first personal assistant. She lives in a desktop robot and in phone apps.
The owner's north star, in his words: *she talks, she answers, she remembers, and
I can shape how she answers.* Everything else is secondary.

- **The robot** is her body: mics, speaker, a display that is her face, a neck
  servo, an on-board LED, a buzzer and an IR remote. It is one board, the brain,
  and the only one: the camera board and the room node were removed on 14 Oct 2026
  (tag `before-remove-cam-room` holds them).
- **The app** (iPhone) is the same assistant over a different transport, plus
  the control surface for the hardware. Android is deferred (§7).
- **The user's own devices** (lights, an air conditioner, IR gear) are rows in
  the device registry (§2.8) on the robot's outputs, its IR remote above all, so
  she can act on the room beyond her own body.

It is a **multi-tenant product**, not one person's house. Every design decision
below should be read through that lens; where the code still assumes a single
owner, it is called out as a defect, not a style.

---

## 1. Repository layout

```
cloud/                the Python backend: the brain and the API
  driver/             what drives the browser, on its own machine or here; nothing of app/ (§2.4g)
  vendor/             the browser library's wheel, relabelled (§2.4b)
firmware/             every board's program, one folder each:
  brain-core/         ESP32-S3 robot brain (ESP-IDF, C): voice, face, servo, IR, the control link
ios/                  the Xcode project: SandyApp/ (the SwiftUI iPhone client), its widget, its
                      share extension, and the tests (§6)
tests/                backend tests (pytest + mongomock); tests/contracts/ is §2.9b
scripts/              the gate (scripts/gate), firmware keygen / publish / board provisioning, the
                      hardware-doc generator, probes, the nightly backup, vector-index setup
.github/workflows/    CI, the nightly backup, the outside health check (§9, §2.14)
site/                 the public privacy policy and terms (ar + en), published to GitHub
                      Pages by `.github/workflows/pages.yml`; the app links to them
docs/                 not in git, see §11
```

Deploy target: Heroku app `sandy-robot` (host `sandy-robot-3da0693d32f7.herokuapp.com`), database `sandy-app` (the `MONGODB_DB_NAME` config var; there is no default, and with a database address and no name the server refuses to start, `mongodb_store.init_mongo_connection`). The
Heroku app name is inherited from the old project; the code and data on it are
this one's. Production is also what the robot on the owner's desk is talking to.

**Staging** is a second Heroku app with `APP_ENV=staging` and its own database (not
created yet: put off until before the first real user). `utils/env_guard.py` runs first in `bootstrap.init_runtime`: the
settings before any connection (`check_settings`), the database's mark as soon as it is
open and before any store (`check`). It refuses to start a staging server
wired to production: the
production database by name (`sandy-app`) or by its mark, or any `APNS_*`,
`REVENUECAT_WEBHOOK_AUTH` or `SANDY_FIRMWARE_TOKEN`. Each database is marked with the
environment that first booted on it (`sandy_env`, `{_id: "env", env}`), and production
refuses a database marked staging. Problems are named by setting, never by value; a boot
that passes logs one line, `[env_guard] passed: <env>, database <name>`. On
staging `apns.is_configured()` is false whatever is set, and every Sentry event carries
`environment` and an `env` tag.

---

## 2. The backend

### 2.1 Process shape

`Procfile` runs one process:

```
web: gunicorn --chdir cloud wsgi:app --workers 1 --threads 48 --timeout 120 --graceful-timeout 25 --log-file -
```

On the stop signal (`utils/stopping.py`) the worker waits for the chat turns still writing what comes
after their reply (`in_a_turn`; the hook is `gunicorn.conf.py`, 21 s from the signal), and a call lets
her finish for 6 s at most, tells its device `restart` (the app: `live_error` with `why`), and keeps
its session for the call back.

One worker × forty-eight threads = forty-eight concurrent requests (two workers × sixteen until
15 Dec 2026: each loaded the same models and the two ran the 512 MB dyno at 600 MB and over, R14).
Of the forty-eight, sockets may hold twenty: eight robots' links (`control_ws.LINKS_MAX`) and two more for robots nobody paired (`LIMITED_MAX`, ten minutes each), six calls (one of them for unpaired robots, `_unpaired_call`; an enrolment takes a call's place, five minutes, one an account), four radio sockets (a robot's new one ends the one before). The browser's own machines take two each, six at most, when they are on (§2.4g). These are the whole server's, not an account's: past about eight robots at once the sockets need a server of their own. A socket that does not answer a ping in 25 s is closed (`_PING_S`).
Answers that take long hold at most fourteen (`api/answer_places.py`): a chat reply, streamed or whole, a
resend waiting for its first send's reply, a picture, a summary; six of them one account's. A stream keeps
its place until both its turn and its line are over, and a line sent again takes over from the one that
dropped. Past a limit he is told in a sentence (429, `busy`, `Retry-After`), before anything is paid
for, and the app keeps his line with «try again». So eight threads at least are always left for the rest.
Each call holds a thread for its whole length. **There is no worker
dyno and no job queue.** Long work (a chat turn with tools, image generation) runs
inside the request under a 120-second cap. If you add anything slower than that,
you are adding a queue first.

Every worker runs `bootstrap()`, so the periodic jobs used to start twice per
dyno. They are now behind `utils/process_leader.claim_leadership`: a `flock` on
the local filesystem, released by the kernel if the holder dies, so gunicorn's
replacement claims it on its own boot. The per-day nudge lock and the schedule
runner's compare-and-set claim stay: they are what makes this safe across
*dynos*, which a per-machine lock says nothing about. A robot's control
link lives in the worker that accepted it (§4.5), so this runs **one** worker on **one**
dyno: `/api/diagnose` reports that worker's links.

`wsgi.py` is production; `serve_api.py` is the local dev runner. Both build the
same app: `configure_logging()` → `bootstrap.init_runtime()` (Mongo, the stores'
indexes) → `create_app()` → `bootstrap()`. Nothing connects to
a database at *import* time; that is deliberate, and it is what lets the whole
package import in a test with no credentials. Do not add import-time side effects.

### 2.2 Directory roles

| Path | Role |
|---|---|
| `app/config.py` | The central env-var module. New code imports from here rather than calling `os.getenv` at a call site; older modules (`auth_handlers`, `ltm_crypto`, integrations/*, …) still read the environment directly. |
| `app/bootstrap.py` | `init_runtime()` (Mongo on `app.db`, the stores' indexes), then `bootstrap()`: `validate_config` (fatal → `RuntimeError`: no database, no chat model, or in prod no valid `SANDY_LTM_KEY`, `ltm_crypto.encryption_ready`, since without it sensitive fields are written as plain text; dev and tests run without it; in prod also a `JWT_SECRET` empty or under 32 bytes), Sentry, `ensure_indexes`, and, on the elected worker, the nudge scheduler and the blocks' indexes + the schedule runner. Idempotent. |
| `app/db.py` | The single Mongo handle. Every store reads through `get_db()`. |
| `app/errors.py` | Typed error taxonomy: `SandyError`, `ValidationError`, `ConfigError`. |
| `app/api/intake.py` | What every request meets around its route: a JSON body that is no object (or nested past reading) is no body; a chat line past `MAX_MESSAGE_CHARS` (6000) is 413 `message_too_long` with a sentence, never cut; a failure is JSON, and with the database gone 503 `database_unreachable` with a sentence in the phone's language. |
| `app/brain/` | The agent: the loop, its tools, short-term memory, held confirmations, persona, the fast path (§2.3 to §2.5). |
| `app/blocks/` | The data layer: log / lists / schedules + the kinds table (§2.12). |
| `app/api/` | HTTP routes, the `/voice` WebSocket (§2.9) and the robot's control link `/robot` (`control_ws`, §4.5). |
| `app/features/` | What is not a block: devices, nodes, scenes, focus, photos, users, usage, speaker id, firmware, device keys, research, a page read (`web_page`), weather, image analysis and generation (`vision`), account deletion. |
| `app/integrations/` | Clients for everything external: the chat client (`openai_client.chat_fn`), embeddings, Exa, Steel (`steel_client`), the browser's own machine (`driver_link`, `driver_page`, `heroku_dynos`, §2.4g), FLUX/Azure images, Gemini TTS, the robots' control links (`robot_link`), Sentry. |
| `app/notify/` | How a task's result reaches him: kept once, pushed, emailed (`mail.py`) (§2.12). |
| `app/services/` | APNs, the `sandy_schedules` runner (once a minute; reminders every five seconds) and the daily-nudge scheduler. |
| `app/utils/` | Tenancy (`tenant_db`, `tenant_version`), `ltm_crypto`, circuit breaker, background thread pool, a request's kept reads (`request_cache`, §2.10), process leader, profiles, time, Arabic days, the chat request's timing line (`turn_timing`, §2.11), a whole HTTP call within its time (`http_read`, §2.11). Rate limiting lives in `features/usage_store.py` and `api/metering.py`. |

### 2.3 The agent, `app/brain/`

One model call with native tools, in a loop, on the blocks. Chat enters at
`loop.run_turn` (from `api/agent_api.py::_run_authenticated_agent`, shared by
`/api/agent` and `/api/agent/stream`); voice enters at `voice.dispatch` (from
`api/voice_ws/tools.py::_dispatch_tool`). There is no other agent and no flag.

**The turn** (`loop.py`):

1. A held confirmation (`pending_state`, loaded by the route from
   `sandy_pending_state`) is resolved first: yes runs every held call, no cancels,
   a pick answers "which one" (one or several). When a new request follows the
   answer («اه وضيفي خبز»), the model gets the message with a note of what the
   answer settled and does only the rest. Anything else is a normal turn, and the
   question is asked once more at the end of its reply; a second unclear answer
   lets the hold go, so an old yes never fires later. When that turn itself asks for a yes, the new
   question takes the old one's place (`confirm.instead`) and he is told the first was not done; a
   fill's question alone keeps its place. A yes carries the request it was asked in
   on (the pending keeps it as `request`; `loop_held._carry_note`): the model gets that request and does
   what of it waited on the held step, never the step again; nothing left is no reply (`ctx.artifacts["carried"]`).
   Only when the request joins more than one part (`quick_answer.more_asked`: «…واعمليلي…», «, then…»), so a
   yes to a one-part request costs no model call. Not for a fill or an offer, whose yes ends what
   was asked (`loop_held._ENDS_ON_YES`). On the call the
   yes's answer tells the live model the same (`voice_go_on`). One question is asked at a
   time: a hold that comes while another waits (a pick that still needs a yes and a
   delete in the rest of the line) rides behind it as `then` and is asked once the
   first is answered or let go (`confirm.then` / `confirm.following`), never dropped.
2. **The fast path** (`fast_path.py`): a bare device command («شغّل الضو») is
   matched *whole* against the caller's own registered devices and run with no
   model call at all. The verb must lead and the line must not end in a question
   mark: «التلفزيون شغل؟» or «المكيف وقف» is a question or a report, for the model. It only picks the tool; `device_control`,
   `command_payload` and `tenant_owns_address` run underneath it unchanged. Its four
   conditions, and why it is not the thing C8 bans, are in `CONVENTIONS.md` C8b.
   `SANDY_FAST_PATH=0` turns it off.
3. `context.build_system` (§2.5: its steady part first, its changing part right before his message), then at most **6** model calls with native tools:
   model → tool calls → results (JSON tool messages) → model, until it answers in
   text. A tool asking for a yes or a choice does not end the turn: the model is
   told it waits and goes on with the rest of the request; every held action joins
   one pending, and the reply is the model's answer to the rest (what the tools did when it
   has none), without its own sentences about the waiting step (`confirm.unasked`: «…ناطرة
   موافقتك», «want me to…»), plus one question, which is ours (nothing of the model's is streamed once
   something is held, and it is told not to say the held action happened).
   An answer that only promises («لحظة، بشوفلك», `honesty.promises`) with no tool called is asked
   once to be kept (`loop_steps.PROMISE_NOTE`), whichever model wrote it.
   When every call of the turn is an answer tool (`quick_answer.ANSWER_TOOLS`: device_control,
   scene_apply, room_restore, image) and each worked with a `reply`, that reply is the
   answer and no second model call restates it. A plain `list_add` or a one-time `schedule` reminder
   ends the same way (owner's decision of 24 Dec 2026, `quick_answer.py`): only when his message is
   one short request (nothing joined on, no question, no attachment, no held answer's rest), no
   result or brief waits to be told, and the call set only what the tool's sentence says; a due
   day, a quantity or a repeat goes to the model for its words. A turn ended this way leaves his
   untold results unseen, for the next one to tell. Two or more slow independent calls of one
   step (`loop_steps.SIDE_BY_SIDE`: web_search, weather, recall, summarize, device_state)
   run side by side, each in a copy of the turn's context; the rest run in order. A read of his data
   and a change of it keep the order the model wrote them in, here and on a call
   (`tool_order.batches`), and a table or page read again after a change is read again, so «the sum,
   change this, the sum again» gives two sums. A lookup's refusal that a later try got past is said
   nowhere (`tools._got_past`, `honesty.standing`).
   **Her line before a lookup** (since 15 Dec 2026): the chat's prompt asks her to write one short
   line of her own with a slow lookup's call (`prompt_rules.LOOKUP_LINE_RULE`, the chat's only, in its
   steady part), in her voice and his language, about what he asked, never a stock phrase. It
   streams as call 1 writes it, so his first words come before the tool and the second call, not
   after them. When the first step calls only lookups (`loop_steps.LOOKUP_TOOLS`: the side-by-side ones,
   `page_read`, `person_recall`) the line stays: the next call's stream and the reply are the line,
   an empty line, then the answer (`loop_steps._after`). Before a change, or with a held step, it is not
   kept (the answer or the question takes its place), and without a stream (`/api/agent`) there is
   none to keep. The stream's shape does not change, so the app needs nothing new.
3b. **Nothing is said to be done that no tool did** (`honesty.py`): a reply that says she
   deleted, removed, added, changed or cancelled («حذفت»، «شلت»، «ضفت»، «عدّلت»، «لغيت», a
   negated one aside: the negation is the verb's own, in its clause, «ما حذفت», «haven't
   added»; a reassurance before it, «لا تقلق، حذفته», «no worries, deleted it», is no
   negation; and hers only: «إنت سجلت», "your meeting is scheduled", «تم تأجيله», a day that is past
   and a question are answers, not claims, `_hers`) must have a tool of that kind that worked in the same turn (switching a device too, «طفّيت»، «شغّلت», «turned off», «switched»: a device tool that worked)
   (`ctx.worked`, kept by `tools.execute`). The sentence that claims it is taken out and
   what the tools really said goes in its place («ما لقيت…»; a reply the kept text already
   holds is not put in twice), or `NOTHING_DONE`; a held question stays last. On the call her words are heard already, so at the turn's end
   (`live_relay._live_to_device._handle`, `turn_worked`: the tools that worked since she last answered, as the
   live model ends the tool's turn and says «ضفتها» in the next) she is told to put it right (`honesty.voice_correction`, in the turn's spoken language, a
   turn of its own that she answers). A tool's own turn keeps what it did for the next turn even when she spoke in it, and what she said in one that ended before its tools answered («هلا بشغّلها», «تم») waits for their result and is checked with her answer (`tool_rounds._ToolRounds.her_answer`; on 20 Dec 2026 her «تم» after a fan went on was told nothing did it, and she said «لم أتمكن»). On the call the same `device_control` or `scene_apply` call asked again for one request, twice in a round or again after its answer, is answered with the first's result and not sent (`tool_rounds._SWITCH_ONCE`: a learned IR code toggles, so a second «on» turned the fan off); a call that did not work is tried again. His next words start a new request, so the same switch asked for again then is sent. The prompt's own rule is no longer the guarantee.
3d. **A turn does not take back what it just did** (`takeback.py`, asked by `log_delete`,
   `list_delete` and `device_control` themselves, not by `tools.execute`):
   a delete of a row the same turn corrected («no, I meant 60 not 50» → update, then
   delete) and a device switched now the way a schedule of the same turn set it for later
   («turn off the AC in an hour» → schedule, then off now; not when the message asks for it
   now too, «… now and again at 11pm», `takeback._asked_now`) are refused. What the turn
   corrected and set for later is kept as the tools resolved it (`ctx.corrected`, row ids;
   `ctx.for_later`, the device's name and the command it sends), never the model's words: an
   update and a delete with no id name the same newest row, «AC» and «ac» one device. The refusal is for the model alone (an `error`, no `reply`), so the
   honesty check never shows it and the model's answer says what stands.
   What she says of a fill's state stands on a tool that read it (`honesty.fill_state`, since 4 Nov 2026, when she said «في مشكلة
   بالتعبئة» of a fill that was working): a sentence with a word of the fill and one of its state (`fill_state_talk`, both
   languages) and no `page_fill`, `fill_change` or `fill_status` in the turn is taken out and the real state, read from the rows by the code
   (`tools_browser.fill_lines`, `browser_job.state_line`: its steps and the field it is on, `progress`; with none open, how his last one ended and why, `browser_store.last_job`, since 13 Nov 2026, when «شو صار بالتعبئة؟» after one closed got «يبدو إنه ما تمّت»), put in its place; a state word is also an end one («تمّت»، «انبعت»، «يبدو», «went through», «sent»). A fill only begun, or a send still answering, is said in the code's words alone (`verbatim` on the tool's answer: «بلّشت أعبّي…», `fill_background`, `fill_sending`; since 13 Nov 2026, when she said «عبّيته يا قلبي» of one just begun), and so is a fill held for his yes, before its question («عبّيت النموذج على …، وبستنى موافقتك», `fill_held`, `tools_browser._outcome`; since 8 Dec 2026, when the model prefaced the question of a filled form with «ما قدرت أعبّي… مستنّي تأكيدك»), and a fill said done («عبّيت»، «خلصت», «filled», «sent»: `_DONE_WORD`) stands only on a tool that says so too (its question to send, or its words).
3c. **The reply is in its message's language** (`lang.py`, `language_guard.py`). A message
   is Arabic when it has a real Arabic word outside a quoted name («ضيفي Nescafe Gold Blend»;
   letters only, `lang.LETTERS`: «؟» or «٢٢» names no language),
   else English when it has Latin letters («add «حليب» to my list»); one with none («2», «👍») or
   only «ok» keeps the conversation's. Every sentence the server says itself (tool replies,
   held questions and summaries, errors, the honesty check's) is a phrase in both languages
   (`lang.PHRASES`, `lang.say` in the turn's language, a context variable). A reply that
   still came in the other language (an Arabic word in an English turn, or mostly English
   words in an Arabic one, or English with no Arabic word at all, «Done ✅»; names aside: «quoted» ones, the message's own words in the other
   script, the names the tools' results carry and those their phrases were filled with
   (`lang.naming`; a tool's reply itself is read, a web summary being the model's words),
   `language_guard.names_of`, and links, numbers and
   Capitalised names in an Arabic reply) is translated once by the model (handed over as text
   to translate: asked to «rewrite» it, the model answered in Arabic), and the rewrite goes
   through the honesty check again (3b); if the rewrite fails the reply goes out as it was. The stream is held to it as it grows (`language_guard.streamed`, wrapped around the route's `on_chunk`): a cumulative piece in the wrong language, his message's own other-script words aside, is not sent, so he never sees it; the `done` event carries the rewrite. Outside a reply (pushes, the daily nudge, limits, a route's own message)
   the user's own language is used: `sandy_users.language`, which the app sends as `X-Lang`
   (`lang.note` in `require_auth`). Every route's message and
   error, a row's own words (a sealed message, a new chat's title) and the call's own lines
   are phrases; `tests/test_brain_language.py` reads all of `cloud/app` for a literal one
   (a field's value, a module constant, and since 29 Oct what a function gives back or sets:
   «body or "ما قدرت ألخص"» had slipped past), and the prompts and functions the model alone
   reads are named there (`_PROMPTS`, `_PROMPT_FUNCTIONS`).
4. Due `message_to_future_self` schedules (`future.py`) are pasted word for word at the end
   of the reply by the code, never shown to the model, and marked `sent` only when the reply
   went out whole (not an error, not stopped).
5. The turn is written to short-term memory (`stm.save`, with `via`).
6. **The reply goes out first; the next turn waits for what it reads** (since 15 Dec 2026). The
   chat routes run the turn with `run_turn(deferred=True)`, which hands back its last writes
   (`loop.Writes`, each in the turn's context) instead of making them: the memory, what the answer
   settled (`after`: a draft put on trial, the results it told marked seen, his day's brief marked
   told, `loop._after_answer`) and the trace. With a `client_msg_id` the stream marks its turn
   `saving` in the send ledger (`conversations_api.saving_turn`), sends `done`, then writes the
   memory, `after` and the held confirmation (`pending.save`) side by side, then the trace, and
   last the ledger (`finish_turn`). Every chat turn starts by waiting while a turn of his is
   `saving` (`wait_for_saves`, any conversation of his: the others' recent turns are in the prompt
   too; at most `_SAVING_WAIT_S`, 5 s, and a mark older than `_SAVING_STALE_S` is a dead worker
   and holds nothing), so a quick «اه» or follow-up still reads both. A
   resend keeps waiting while the turn is `saving` as while it is `processing`, and is answered
   from the ledger once it is done, never run again; a rewind waits on it too (`turn_running`).
   Without a `client_msg_id`, or when the mark cannot be written, nothing would hold the next
   turn, so those writes are made before `done`, as before. A write that fails after `done` is
   logged and the turn stays answered. A caller without `deferred` (the tests, the call) has
   everything written inside `run_turn`; `/api/agent` writes before it answers, as before. The
   app needs no change: `done` is the same event, only sooner.

**A turn that wrote is never raised.** The app sends a message again under the same
`client_msg_id` when the stream is cut, and the send ledger runs a turn again only when
its first run ended in an error. So once a turn has written anything (`blocks_base.journal`
is not empty), a failure after it is answered with `lang.say("after_writes")` and the ledger
keeps it as done; the stop and future-self checks after the reply cannot fail the turn
either. A resend never runs its tools a second time
(`tests/test_chat_first_send_and_retry.py`).

**The model call** (`model.py`): the Azure chat deployment through
`openai_client.chat_fn()`, the process's one chat client, behind the `openai`
breaker and the param-quirk adapter, then, when it fails or answers its rate limit, the
other Azure deployment (`AZURE_OPENAI_CHAT_FALLBACK_DEPLOYMENT`, `openai_client.fallback_fn`,
its own breaker; none when unset or the same as the first), then OpenAI direct (`OPENAI_MODEL`), then
`None` and a fixed error sentence. A stream that hangs or breaks after its first piece is a provider's
failure too (`openai_client._as_sdk_errors`: the SDK gives httpx's own error there). When the reason
is a content filter (`model.refused_for`) the step answers with `Reply.refused` instead: the loop asks
once more without the conversation before the message (`brain/refusals.py`; a filter reads the whole
prompt, so one hard line would refuse every message after it), and if that is refused too he gets
words of ours (`refusals.SAID`): for self-harm, care and a way to reach someone, with nothing else
added to it; for anything else, to say it differently. A message that plainly says he does not want to
live (`hard_talk.said`, Arabic and English) never waits for a filter: the model answers it with a note,
no tool and no suggestion, whatever waited for a yes is let go, and `hard_talk.complete` adds where to
get help and «إنت بأمان هلّق؟» when the reply left them out. With no Azure configured the primary already is OpenAI direct
(`openai_client.azure_is_primary`), so there is no second try.

**The Responses API path** (`responses.py`, behind the `responses_api` switch, phase one: the
chat only; the call and the background work stay on chat completions): Azure's
`/openai/v1/responses` on `SANDY_RESPONSES_DEPLOYMENT` (`gpt-6.1-terra` in production, 21 Dec 2026), the turn's messages and
tools turned into its items and its answer back into a `model.Reply`, so the loop and the checks
see no difference. `store: false` always: nothing is kept at Azure; the reasoning comes back
sealed (`include: reasoning.encrypted_content`) and is handed back with its tool calls on the
next step (`Reply.items`, the assistant message's `_items`, stripped before chat completions).
Its tools are sent `strict: false` (the API's default, strict, makes every field required and
the model filled each with a blank: done=false, due="", so adds failed to the step cap). Its own
output limit (`responses.MAX_OUTPUT_TOKENS`, 3000: reasoning counts against it), effort
`SANDY_REASONING_EFFORT` (low), no temperature, its own breaker; a failure goes on on the chat
completions chain above. The switch is read per account at
the turn (`router.for_user`, from `loop.run_turn`): on for the owner's account first, every
other account on chat completions. Unset `SANDY_RESPONSES_DEPLOYMENT` or the switch and it is off. Text streams through thread-local hooks
(`model.set_stream_hooks`), cumulative, which `/api/agent/stream` sets on the
thread that runs the turn.

**The light step** (`router.py`, owner's decision of 20 Dec 2026): the first step of a turn that is small talk goes to a
light chat completions deployment (`model.primary`, no fallback chain), `SANDY_LIGHT_DEPLOYMENT`
or, unset, the chat deployment itself while the Responses path is on (off it, the big step
already is that deployment, so there is no light step). Each user picks whether it is asked:
`persona.reply_model` on his row, `auto` or `big` (every step the big model's), from the app's
Persona screen (`/api/persona`) or `settings` from talk; it is the chat's only.
Since 26 Dec 2026 it is asked only for a message that is small talk and nothing more
(`small_talk.only`): a greeting, how are you, thanks, a laugh, praise, a goodbye, a bare emoji,
Arabic or English, short, with no digit and no attachment. After a question or an offer of hers only
a hello or a goodbye is («تمام» or «شكرا» there may be the answer). Every other message goes to the big
model at once, so nothing about his data and nothing he asks for is answered from the light model's
head. A greeting goes to the big model too when the user has instructions or active rules of his
own, when it brings the day's brief or a result he has not seen (`router.with_news`), and, in Arabic,
when her dialect is Maghrebi or Gulf (`router.BIG_DIALECTS`): the light model answered those in other
dialects' words. The words pick who is asked first and nothing else: no tool is named or run from them (C8).
The light answer goes out
only when it is plain text that claims no write (`honesty.claims`) and promises none and no
lookup (`honesty.promises`: on 21 Dec 2026 its «خليني أشوف», with no tool called, was the whole
answer). A tool call, a failure, an empty answer, such a claim or such a promise drops it, and the same step is asked of the big model (the
Responses path or `model.complete`), which keeps every later step of the turn: the light
model's tool calls are never run, so its stream is closed at the first tool-call delta
(`primary(until_tool=True)`) rather than read to the end of the arguments. What it streamed before handing off is overwritten by the big
step's cumulative stream. Timed as `model.light` in the `[timing]` line, a part of `model` and not
beside it; a turn that skipped it has no `model.light`. Chat only: a voice call
and the robot are on the live voice model.

**Which tools a chat step is sent** (`tool_groups.py`, Dec 2026 audit): not all 88 offered ones
(about 77k characters) but `CORE` (the everyday tools and those used unasked: people, a new rule,
the notebook, a stop), every group a word of his message points at (`GROUPS`: tasks, home,
tables, pages, browser, skills, rules, photos, radio, listen, robot, app; an attached image
sends photos), every group the conversation used in the last 15 minutes, and `more_tools`,
which the loop answers itself (`Turn.load`) by sending that group from the next step on. A
plain turn is about 19k characters. `test_tool_groups` holds every offered tool to the core or
one group, so none is out of the chat's reach. The core goes first, so a turn that adds a group
keeps the core's bytes as cached prefix (H1). What is offered is still `tools.openai_tools`;
a call and the robot keep the whole list (the live session's tools are fixed when it opens),
and a task's or a job's run picks its own by name.

`run_turn` returns `final_response`, `pending_state` (the route saves it for the
next turn) and `execution_result` (image bytes and caption when a tool made one).
The `[turn] …ms total` log line says how long the brain took; the
`[timing]` line (below, §2.11) says where every millisecond of the request went.

**The trace** (`features/trace_store.py`): every turn leaves one row in `sandy_traces`:
chat (`loop.run_turn`, its id is the turn's `turn_id`), voice (one per turn of ours, which
lasts until she answers: the live model ends a tool call's turn and answers in the next, so his
words, her answer and the tools are one row and one memory, each of its turns billed as its
own model call, `Trace.end_live_turn`; `voice_ws/live_relay.py`, its tools, in `voice_ws/tool_rounds.py`, through `_dispatch_tool(trace=…)`) and
model calls made for a user outside a turn (`trace_store.background`, through `background.call`,
the one function every model call outside a reply's loop goes through: the STM summary, the chat
title, the daily nudge, photo tags, an expense's category, a receipt's photo, a time read from words, an image's
answer and a web summary; `tests/test_background_callers.py` refuses a direct call anywhere else). A row holds the request, the reply, every tool
(arguments, result, ok, ms), every model call (provider, model, tokens in / out / cached,
and reasoning: the part of out a reasoning model thought, `tokens_reasoning`, summed on the row
and on the cost page; ms), the cost in dollars (`features/pricing.py`, the one place prices live, dated
`PRICES_UPDATED`), `skills` (every skill the turn opened, `skill_open`, or a task's run read, `trace_store.note_skill`: `{id, version, status, via open | task, blocked, name}`, the name sealed and opened for the owner's own turns only, in the list and the whole row alike; another account's turn shows id and version), `rules` (the ids of his rules its prompt carried, §2.4c), `suggestion` (what became of a suggestion in it, `{id, did}`, §2.4d), `task_id` (every row a task's run leaves names its task, `trace_store.background(…, task_id=)`; a model call made through `background.call` carries its kind of work as `what`, so a task's review is the call marked `task_review`), and `error`.
The tokens are counted at the one client (`openai_client.create_chat_completion`, a
stream asks for them with `stream_options.include_usage`; a call is priced by the model the
reply names, not the Azure deployment's own name, and a model with no price is a warning), on the direct fallback
(`model._openai_direct`) and from the live call's `usage_metadata` (one model call a
voice turn: every message reports the whole context in `prompt_tokens_details`, billed once
a turn, so the input is the largest seen and only the answer's tokens add up; Google's
forum answer, not its reference; check one call against the billing console); tools report from
`tools.execute`. The trace being kept is a context variable (`trace_store.using`), so the
side-by-side tools of one step report into it too. The words (request, reply, tools'
arguments and results) are sealed with `SANDY_LTM_KEY`; without the key none are kept,
only the numbers. Rows expire after thirty days (TTL on `expire_at`), are written under
their user (`ScopedCollection`) and erased with the account. `finish` never raises: a
trace that cannot be written is a warning, never a broken turn. A paid call that is not a model
(Steel's, `pricing.FEES`) is kept on the row as `fees` (`trace_store.note_fee`) and counted in its
cost. A picture is a fee too (`flux_image`, `flux_edit`, `openai_image`; one that timed out still
drawing is billed), a web search is one (`exa_search`), her voice and the vectors are model calls.
A picture, a read-aloud or a summary asked for by its route, and her voice on the robot, write a
background row. What a voice model thinks is billed as its answer, and counted with it. A call that
ends after its turn's row was written (a background job the turn began) is added to that row, work
that raises keeps what it had spent, and a paid call outside any trace goes on the user's month alone.

**The month's allowance** (`features/allowance.py`, 25 Dec 2026): rows live thirty days, so each
user's month is a sum of its own, `sandy_usage_monthly` (`_id` `<user>:<YYYY-MM>` in UTC: `usd`,
`by` kind: chat, voice, search, images, browser, background), added to as each row is written.
The limit in dollars a month is the user's own (`sandy_users.spend_limit_usd`,
`users_store.set_spend_limit`, 0 for none), else none for an account in `SANDY_OWNER_ACCOUNTS`,
else `SANDY_MONTHLY_LIMIT_USD` (3; 0 for none). From four fifths of it he is told once a month,
and once more at its end: in the chat by the app's own line under the reply (`result["allowance"]`,
`{state, text}`, never in her words, which may be about anything), and on a call by her, when the
moment suits. **Past it she is never silent and nothing already running is cut**: the fast path, a held
yes and the emergency stop work as before, the chat's steps go to the light deployment alone with the
tools of `allowance.ESSENTIAL` (his devices, reminders, lists and the weather) and a note that a hard
moment gets all her care and no word of the allowance (`brain/essentials.py`, through
`router.for_user`), and a call opens with the same tools and note, bounded by its minutes a day as
always. What waits for the new month: `/api/image`, `/api/image/edit`, `/api/analyze-image`,
`/api/summary` and `/api/voice/tts` answer 429 `allowance` with a sentence of hers; a job or a
browser fill does not begin (`Busy("allowance")`), a due task's run is passed over and is no
failure, a reply is not spoken on the robot (`why: "allowance"`), and the daily nudge, the weekly
summary and photo tags go without the model (`allowance.PAUSED`, stopped in `background.call`). A
read that fails limits no one.

### 2.4 Tools

Every account has the everyday tools (`tools._schemas`) and those of the app's own screens
(`tools._offered_core`: focus, notifications, remotes, devices, settings, layout, the robot's
history, and the album while its store is up); the rest come with a switch (`tools._switched`):
`listen_save`, `listen_discard`, `listen_tasks_add`, `listen_sessions` for an account with the `listen` switch on (`tools_listen.py`, §3.3); `page_read`, `page_fill`, `page_browse`, `stop_everything`, `resume_everything` and `browser_logins` for an account with the `browser` switch on (`tools_browser.py`, §2.4b); and four more for an account with the `tasks` switch on (`tools_tasks.py`: `task_create`, which makes the task at once and says what she understood with «تراجعي» offered (a task is a schedule row, so undo takes it back; how often said as people say it, «كل دقيقة», «كل ساعتين», «كل 3 ساعات», «every minute», `tools_tasks._span`), refusing a check that does not read and a tool outside `tasks.ALLOWED` (reads only: that list is the guard); words that ask to pay, transfer, send in his name, publish or delete (`_asks_to_act`) do not refuse, they make what she says add that a task never does them (`task_reads_only`); `task_list` (with `id` or `match_text`, since 20 Dec 2026: that task's newest `MAX_RESULTS` results, `notify.of_task`, as the Tasks screen opens them), `task_update` for pause, resume, a new interval and a new way of telling (`notify_how`, `notify_hours`, `notify_at`, on `task_create` too, set only from his words), all at once, and new words (`title`, `instructions`, a new `check_tool`/`check_args` that must read), put at once and undone by «تراجعي» (the Tasks screen shows `edit_summary` before his button), all through `tasks.edit`, the one change of a task (new words or a new check forget what it saw); the robot's call has them as the app's, `task_cancel`, which deletes only when his own words ask for it (on the call his words heard, `TurnCtx.heard`; with no words of his at all, never) (`_DELETE`: on the real model «وقّفيها» once went to it; refused and sent back to `task_update` pause); `openai_tools(user_id)`, and on the call too, `declarations(user_id)` from the session's caller, the check's free-form arguments spelled out as the read tools' own fields since Gemini refuses an object with none (`tools._spoken_task`), the yes held and answered by `confirm` as any other, and the tasks' rule in the call's per-session context, not the cached instruction, since the switch moves no tenant version; for those accounts the prompt carries `prompt_rules.TASKS_RULE`: «track…», «every hour check…», «tell me if…» is a task made at once on a best guess, a list named for what is tracked («المخزون», «Inventory») its check, and one clear question only when nothing can be checked), voice adds `confirm` (no arguments: the answer is read from his own words heard since the question, `TurnCtx.heard` past the words kept on the hold as it was asked, `voice._since`, never from what the live model passes; with no new word of his nothing runs and the question still waits, `voice_not_answered`: on 8 Dec 2026 the live model called a held `drop_table` again and then `confirm` for him one second after the question, and the table went), and every call's `end_call` (`brain/voice.END_CALL`, handled by the session, not the brain, the same path on both: the call closes once her goodbye has played, `_GOODBYE_MAX_S` at most; the board reads the clean close as the end, and the app, since 24 Dec 2026, is sent `{"type": "ended", "why": "user_ended"}` first, lets her goodbye play to its end, then closes the call screen and dials nothing again, `GeminiLiveManager.saidGoodbye`; the per-call channel line says only the tool ends a call: on the robot «سكّري» alone means it, with a list item it is the list's, unclear she asks; on the app only a clear ask to end the call itself, «خلص سكّري، باي», «ok bye, hang up», never «باي» alone or «سكّري» about the light or the door). The extra fields are named (`LOG_DATA`,
`LIST_DATA`: amount, category, mood, habit days and time, repeat, qty…), never a
free-form object, which the voice model drops. Enums come from `kinds.KINDS`, so a new
kind needs no tool change. A field the kind does not have («time» on a task) is set aside and named
on the answer (`not_kept`, `tools_blocks._known_data`), never the row refused; a value that would do
nothing (a repeat that is none, a ninth day of the week) is refused (`items._check`). A reminder «now» (`when` «now», «هلّق», or
`in_minutes` 0) rings at the next minute (`when.is_now`); a time the tool cannot read goes back
to the model saying what to pass, or to ask the user when (`_ASK_TIME`).

**Skills** (phase two, `tools_skills.py`, six more tools for an account with the `skills` switch on,
in the chat's `openai_tools` and the call's `declarations` alike through `tools._switched`; the steps'
fields are typed, so Gemini keeps them). A skill is instructions only (§8, `skill_store`): it adds
no tool, widens no list and lifts no question. `skill_list`; `skill_write` (always shows what she
understood, name, description and the tools in people's words, `tool_said_<name>` (every tool has one in both languages, `tests/test_tools_said.py`; one she does not know is «a tool I don't have», never its raw name), saved at once and
said that way, with «تراجعي» offered (`lang.with_undo`), but in a turn that read words from outside
(a page, a search, a file he sent: `tools_browser.read_outside`) she asks first, the steps shown
(`skill_from_outside`; `skill_update` of an active one too); unless he said «احفظيها مسودة» (`activate=false`), it is on;
a name already there is refused with «بدك أحدّثها؟»); `skill_update` (new words are a new version,
a draft turned on, pause and resume, all at once); `skill_rollback` (a new
version copied from the one before, or `to_version`, at once; one pruned away says the oldest
kept); `skill_delete` (only on his own words about the skill, `_asks_delete`: a delete word with a pronoun,
«this», «skill» or its name before the next request, so «وقّفي المهارة واحذفي التذكير» is not one; then at once, never with no words to go
by; «وقّفيها» is pause; on the call his words are those heard so far that turn, the session's
transcript handed to every tool as `TurnCtx.heard` through `voice.dispatch(heard=)`, read by this
tool alone, and it is in `speaker._is_sensitive_call`). `skill_open` (by name, exact or contained, a close guess
only named; at most `SKILLS_PER_TURN` three a turn; the words capped at six thousand characters)
reads its steps against the tools offered here: a step whose tool is not offered or unknown, or
whose words ask to pay, send or submit in his name, publish or delete whatever tool it names (`tools_skills.acts_for_him`, `tools_tasks._asks_to_act` and submit words),
is blocked, and the open answers `needs_confirmation` (`skill_blocked`) without the steps, every
time it is opened; his yes opens it with those steps marked `skipped` (`confirm.OPENS`: `run_held`
gives what it opened as `opened`), and the opened skill goes back to the model, so the turn goes on
with it (`loop_held._opened_note`, never a bare «تم»; on the call `confirm` answers the live model
with the opened skill whole, `voice._answer_held`, and an open with no question answers it whole too: `voice._brief`, which hands the live model a result with no sentence of its own, is capped at the same six thousand and cuts a longer one by whole list items marked `cut`, never mid-word); opened again in that turn it does not ask twice;
the tools themselves still refuse. It records the skill on the trace (`note_skill`, via open), its `last_used_at`, and
`ctx.skills`. Every skill change is undone by «تراجعي» or the app's undo (the skill and its
versions kept in `blocks.changes`, §2.5 undo). `honesty.BACKED_BY` names the skill tools (add: `skill_write`, edit:
`skill_update`, `skill_rollback`, delete: `skill_delete`), and «حفظت» is an add claim.
What the model reads: `prompt_rules.SKILLS_RULE` (open a matching skill first; «علّمي حالك» is
`skill_write`, …) next to the tasks' and browser's rules, and `context.skills_block` (his active
skills only, at most sixty, the most recently used first, name and short description for the
first thirty, names alone after; the first twenty also carry their current version's when-to-use
as `(وقتها: …)`, spaces collapsed and cut to `WHEN_CHARS` (120), read in one query and opened by
`skill_store.in_prompt(limit, when=…)`, so a request in other words matches it; the rule says to
match by it) first in `build_system`'s memory part, before the profile; on
the call both go in `voice_ws/memory.session_context` (a skill changed moves no tenant version).
`session_context` reads its pieces (devices, switches, skills, rules, brief, people, recent
turns) side by side with `thread_pool.at_once` and logs `call context:` with each one's time:
the robot waits on them before Gemini is dialled (12 Dec 2026, they ran one after another).
A draft's trial (chat only): a turn that opened a draft and went clean (no error, every tool ok, no
step blocked) puts it on trial (`tools_skills.after_turn`, in `loop._answer`); his next message in
that conversation counts it (`before_turn`, at the start of `loop._run_turn`): a «no» or a
correction («مش هيك», «wrong», `skill_store.CORRECTION`) fails it and zeroes its successes, else a
success; two on one version turn it on (`activated_by: auto`) only when `skills_auto` is set, and
the reply says so in the code's words (`skill_auto_activated`, a turn notice).
A task may work by a skill: with skills on, `task_create` and `task_update` carry `skill` (a name,
`tools_skills.task_field`), kept as the payload's `skill_key` and read when it runs, not when saved,
so «علّمي حالك… كل صبح» (skill_write and task_create in one question, one yes, in that order) works.
`task_runner._think_messages` adds the skill's active version (`tools_skills.method`), its steps
that `tasks.step_tools(spec)` does not allow taken out, and the trace notes it (via task, blocked);
a draft, paused or deleted skill is left out, the task runs without it and its row says
`skill_missing`. A skill never adds a tool to a task, and a task's question names the steps it
will not do (`task_skill_cannot`).

| Tool | Does |
|---|---|
| `remember` | `entries.add(kind, text, data)`; `kind=mood` keeps a significant mood with the user's words sealed (`ltm_crypto`), once per turn. A purchase is one change: an expense and a list item ticked within `LINK_WINDOW` (10 min) of each other, in either order, and named alike (one's words all in the other's, `_alike`) are linked by the code, the expense keeping `data.item_ids` (the model's own is dropped); taking the expense back (`undo` takes the tick of the same turn with it, `_with_purchase`; `log_delete` reopens it) reopens that very item, and a «reopen the bread» of two «خبز» picks the one already reopened, the one done, or the one the newest expense bought, never asking (`_which_to_reopen`; since 13 Dec 2026) |
| `recall` | entries + items + the user's own pending schedules (reminders, and messages to future self shown sealed until delivered; nudges and scene timers left out), filtered by kind / list / since / until / query words (an alias like «مهامي» becomes the filter); compact rows. Every read at once (each kind of log, the list, the reminders, the period's spending; one round trip since 20 Dec 2026, ten in a row before), the rows in the order they always came. Expense rows come with `spending` (total, count, per category over every matching expense of the range, read whole by `entries.each_in_range` rather than the capped rows shown, so the model never adds up); `rang` returns the reminders that already rang (the last day unless a range is given); one he names is found up to 90 days after it rang, with `rang` or without. A `period`, `since` or `until` that cannot be read is refused, never left out |
| `list_add` | `items.add`; `due` parsed like `when`; the same open item again is not added: `qty` adds to its quantity («كمان حليب»), a `due` moves it, with neither it is reported |
| `list_update` | by `id` or `match_text` (`matching.match_rows` over the whole list, `items.match_pool`, not one capped page: exact, its whole words contained, part of a word or fuzzy ≥ 0.72; a fuzzy match is only a guess and is never acted on: the tool answers «ما لقيت «X»؛ أقرب إشي «Y»» and the model asks, in `log_update` and `schedule_update` too; a row by no name or id is «ما لقيت», `tools_blocks._not_found`): done / text / due / `no_due` (takes the due off) / priority / `data` merged (habit days and time, qty, repeat) / `move_to` another list. Done on a habit ticks today (a `habit` entry, once a day) and keeps the habit open; `done` false takes today's tick off |
| `log_update` | a log row by `id` (`state_block` shows today's, `facts_block` the facts), `match_text`, or the newest of a `kind`: new text (an encrypted row is sealed again, never embedded), `amount`/`data` merged. A changed fact is updated, not logged again |
| `list_delete`, `log_delete`, `schedule_cancel` | deleting is a tool of its own per block, never a flag on an edit the model can leave out (it once «deleted the last expense» by calling `log_update` with nothing to change). Rows by `id`, several by `ids`, by `match_text` (`all_matching` for every match), the newest of a `kind` for `log_delete` («احذفي آخر مصروف»; «انسي…» for a fact); one row or a few go at once, `everything` (empty a list, a kind, every reminder) or more than five rows wait for one yes (`tools_blocks._remove`). A cancel sets the reminder `cancelled` |
| `schedule` | `schedules.add`; `when` = ISO (one in the past or over a year away is refused, never read as clock words), else the clock words (`when._clock`: a named weekday or «يوم 15» keeps its day, the number after «الساعة» is the hour, «12 الظهر» is noon, morning/evening words match whole words only, and with none, today takes the nearest time ahead while another day reads 1-6 as afternoon and 7-11 as morning), else a bare weekday, else one model call (`when._parse_with_model`), else the deterministic Arabic date parser. `before_id` + `before_minutes` sets it ahead of an existing reminder's or task's time. With `device` + `value` it is a timed device command («طفّي المكيف بعد ساعة»): a `scene` row marked `payload.asked`, shown in the state block and cancellable like a reminder, and never cancelled by a scene; with no `value`, the command his own words say (`_command_in`: off before on); one that is refused says so (`timer_failed`) and leaves that device alone for the rest of the turn (`takeback.tried_for_later`, `timer_refused`: on 30 Oct the model, refused, switched the AC off at once and said «طفّيت المكيف») |
| `schedule_update` | reminders only: move / rename; `recurrence` changes the repeat, `stop_repeat` ends it, `skip_next` jumps one occurrence (`schedule_runner.next_occurrence`). A reminder that rang in the last two hours (`fired_at`, shown in the state block) can be snoozed through `schedules.snooze`, the notification's «later» route too: a one-time one goes back to pending, a repeating one gets a one-time copy with its payload and its series is left alone |
| `summarize` | the period's entries, items (`items.touched_between`: added or done in it, matched in the database) and schedules as rows; the model writes the summary, nothing is stored; at most `SUMMARY_ROWS`, shared so a long log leaves room for the tasks and reminders, with `left_out` when not all fit; expenses come with `spending`. `week`, `month` and `year` are calendar ones (the week runs Saturday to Friday; the 1st; January) up to today's end |
| `device_control` | a registered device by slug or label, several (`devices`), or every device of a `room`; `by` moves a dimmer from its current level; `command_payload` validates, `send_to_device` checks the address is the caller's; an unknown device or action is refused with what is available; a device whose board is gone (`board_gone`, §2.8) is not sent and is told apart as «مش متّصل», one that took the command and gave no answer is «ما ردّ», and one that refused it is «ما قدرت أوصّل» |
| `device_state` | reads each device's last sent state, whether it is connected and when it was last heard; changes nothing. The state block lists the devices by name and room |
| `scene_apply` | Offered (chat and call) only with the `scenes` switch (`scene_store.offered`, since 14 Dec 2026, off by default: the seven scenes were left from boards that are gone); off, it and `room_restore` are not offered, refuse when called, the prompt's scene lines (`prompt_rules.SCENES_RULE`, the call's `_SCENE_RULES`) are left out, and a focus session starts and ends no scene (`focus_store._apply_scene`); the code, the routes and the stored scenes stay. `scene_store.apply_scene` (keeps the devices' state first, actuates, schedules the reverts, §2.12); a device whose board is gone is passed over, the rest still go, and the reply names it (`offline`), as does `/api/life/scenes/apply` for the app |
| `scene_save` | Behind the `scenes` switch like `scene_apply` (since 16 Dec 2026). A new name is `scene_store.add_scene`, a name he has replaces its actions (`set_scene_actions`); every device must be one of his or a legacy word (`scene_store.unknown_devices`), else nothing is saved and the reply names them |
| `scene_delete` | Behind the `scenes` switch. `scene_store.delete_scene`; the result carries the actions it held, so «رجّعه» saves it again with `scene_save` (`undo` keeps no scenes) |
| `room_restore` | `scene_store.restore_room`: the devices the last scene changed get the state kept before it (`device_store.before_scene`; IR and screen text are not replayed), its timers are cancelled; once per scene for each device that took it (one whose board was off keeps its state for the next ask). A device already as the scene sets it keeps what was kept before (`keep_before_scene`), so the same scene twice still puts the room back |
| `focus` | His focus (pomodoro) session from talk (`tools_focus.py`, every account, chat and call, the robot's call included, since 16 Dec 2026; before it only the app's focus screen could start one): `action` `start` (`minutes`, default 25, `break_minutes`, `rounds`, `label`) is `focus_store.start_focus`, the same session the app shows, with the robot's ring and tone; no question first, and no scene; a second start is refused (`already_active`) with the running session's numbers; `stop` is `stop_focus(completed=False)`, a cancel, so only the minutes done count and no end scene runs; `status` is `focus_store.focus_status` (phase, round, minutes left, label); `history` (a `period` of `when.PERIODS`, this week by default, since 16 Dec 2026) is `focus_store.focus_between` over `when.period_range`: the minutes of every finished session begun in it and the newest `PERIOD_SESSIONS_SHOWN` (5) with their label, minutes, day and whether it ran to its end, a session under a minute counting nowhere as on the app's week line. Backs her «شغّلت» and «لغيت» (`honesty.BACKED_BY`) |
| `notifications` | His notification switches and quiet hours from talk (`tools_notify.py`, every account, chat and call, the robot's call included, since 16 Dec 2026; before it only the app's Profile › Notifications screen read or changed them): `action` `status` is `notify_prefs.get`; `set` takes any of `reminders`, `daily`, `proactive`, `question` (her question of the day; bools) and `quiet_start`, `quiet_end` (`HH:MM`, or `""` to clear) through `notify_prefs.clean` and `save`, the same fields the screen sends, with no question first; a bad clock is refused (`bad_clock`, her words `time_format`), nothing to change too (`nothing_to_change`). The server's pushes follow the change at once; the phone shows it when the app next opens (`NotificationPrefs.pull`). Backs her «غيّرت» and «سكّرت» (`honesty.BACKED_BY`) |
| `ir_remote` | A remote's buttons from talk (`tools_ir.py`, every account, chat and call, the robot's call included, since 20 Dec 2026; before it only the app's device sheet learned a button): `action` `learn` takes `button` (and `device` when he has more than one `ir` device on a robot) and calls `ir_learn.start`, which sends `learn` on the robot's `ir` channel (the app's payload), keeps `ir_learn` `{device, button, until}` on his robot's row for `ir_learn.WINDOW_S` (20 s, the board's own timeout) and answers at once with `waiting` (her words `ir_press_now`); the next `ir` message inside the window is saved by `control_ws` through `ir_learn.captured` under that button with `device_store.learn_ir_button`, in the robot owner's scope, and the row keeps `ir_saved`. `buttons` lists `meta.buttons`, `forget` drops one through `update_device`. Not reached is `not_sent`. Her face says the button she waits for, then «saved» for `ir_learn.SAVED_SHOW_S` (`busy` channel, `lang` `busy_ir_learn`, `busy_ir_saved`, first line). A learned button is pressed with `device_control` |
| `device_manage` | His devices and robot arranged from talk (`tools_devices.py`, every account, chat and call, the robot's call included, since 20 Dec 2026; before it only the app's device sheet and the robot's page could): `action` `rename` takes `name` and a `device` (`update_device` `label`) or `robot` true (`node_store.rename_node` of his one robot); `room` sets `room` (`""` for none); `delete` waits for his yes (`needs_confirmation`, her words `device_held_delete`) and then calls `delete_device`. A part the robot declares comes back on its next heartbeat, as after the app's delete. An unknown device is refused with the names he has (`no_such_device`) |
| `settings` | Her dialect and his monthly spending limit from talk (`tools_settings.py`, every account, chat and call, the robot's call included, since 20 Dec 2026; before it only the app's Persona screen and My Life's budget field changed them): `action` `status` returns `dialect`, `reply_model`, `reply_length`, `budget` and `reply_on_robot`; `set` takes `reply_model` (`auto` or `big`, §2.3 the light step), `reply_length` (`auto`, `short`, `normal`, `long`; the result carries the new `rule`, since a call's prompt is fixed once it opens), `dialect` (a `persona.DIALECT_PRESETS` key, `users_store.set_persona`; the result's `rule` carries the new `persona.dialect_line`, and a real change stamps `persona.dialect_at`: what was said before it goes to the chat's model as one record, not as her own turns, `past_turns.messages`), `budget` (a number, 0 removes it, `users_store.set_budget`), `currency` (an ISO code, `none` removes it, `features/money.choose`: past expenses get their value in the new one, and she reminds him to check his limit, whose number stays) and/or `reply_on_robot` (a bool, `robot_voice.set_wanted`, §2.4f: «خلي الروبوت يرد»; turned on with no robot that can speak, the result carries `robot_not_ready` and her words `robot_voice_<why>`), with no question first. The Persona screen's free text is not offered (standing instructions from talk are rules he agrees to), nor the skills' auto permission (`skill_store.set_auto` refuses any tool) |
| `screen_layout` | How he arranged the app, from talk (`tools_layout.py`, every account, chat and call, the robot's call included, since 20 Dec 2026, his words: any feature, device or shortcut on any page, any size, from every place): every verb of the app's editor through the same engine, `features/screen_layout`: `show` (a page's items with their instance `id`, `what` as `kind:ref`, `span`, `style`, and his pages), `add` (a `device` by name or label through `tools_world._resolve_device`, a `feature`, a `section` of any built-in page, or a `link` to one of his pages; `place`, `position` from 1, `before`/`after` an item; `size` small, medium, large, full or `span` of 12, `height`, `style`, `icon_size`, `newline`, `label`), `remove`, `move` (on its page or `to_page`), `resize`, `duplicate`, `hide`, `unhide` (an `item` id picks one of two instances), `page_create`, `page_rename`, `page_delete`, `page_move` (his own pages; a built-in one is refused, `not_his_page`), `undo`, `redo` (the server's history, `screen_layout.step`) and `reset` (one `page`, or every page when none is named); `page` is `today` (the default), `home`, `life` or one of his pages by title. No question first. Another account's device is not found (the device read is scoped). The phone is told (`{"sync": "layout"}`). Refusals carry her words: `not_found`, `not_on_page`, `cannot_show`, `nothing_named`, `no_such_page`, `no_size`, `no_title`, `nothing_to_undo`, `nothing_to_redo`, `changed_meanwhile`. Backs her «حطّيت», «شلت», «غيّرت» (`honesty.BACKED_BY`) |
| `robot_update` | His robot's firmware update from talk (`tools_robot_update.py`, chat and call, the robot's call included, behind the `ota_button` switch like the app's buttons, since 16 Dec 2026): `action` `status` tells his robot's `firmware_version`, whether it is online, and `update_waiting`, the version `firmware_store.manifest_for` offers it ("" when it runs the newest it may have), with `installs_by_itself` its hours and `just_updated` what the last one brought (§4.7); `update` sends nothing when nothing newer waits (`up_to_date`), else is `ota_check.check_now` for his own robot (one per account, `node_store.list_nodes`, scoped), `weak_signal` true being «update now» (`force`); the ask's guarantees are the buttons' (empty or `force` payload, one a minute, nothing to an offline robot), and `offline`, `already_asked`, `not_sent` come back with her words; `no_robot` with none paired. The robot restarts after it installs, so on the robot's call she says the call will drop. Backs her «حدّثت» (`honesty.BACKED_BY` switch) |
| `robot_events` | What happened on his robot, from talk (`tools_robot_events.py`, chat and call, the robot's call included, every account, since 16 Dec 2026): reads `robot_events.recent` in his scope, newest first, `days` 1 to 30 (2 when not given) and an optional `kind` from `robot_events.KINDS`; returns the newest 20 `events` (`at`, `kind`, `why`, `detail`, `up_s`) and `more`, how many older ones it left out. Read only; an unknown kind is refused |
| `self_state` | What she is now, from talk (`tools_self.py` over `features/self_state.py`, every account, chat and call, the robot's call included, since 25 Dec 2026); read only, nothing about her written by hand. `about`: `overview` (the default), `parts`, `abilities`, `actions`. Channels: the chat model's breaker, the monitor's count of calls, the robot's link, push. Parts: the outputs the robot declared, under his labels or `PART_CATALOGUE`'s, but those with `part_of` (a control of another part); a part's `watch` names its fault in the heartbeat's `faults`, and one with neither a `watch` nor a fault under its own id is `unchecked`, since the board cannot tell. Abilities: the tools offered on any channel by group, those switched off for him, and the outside services. Actions: `trace_store.recent_tools`, each `done`, `not_done`, `broke`, `unsure` or `waiting_for_him`, with why. `unknown` when nothing tells (not read, or not tried since the server started), `unreachable` for every part of a robot not connected or in safe mode. In the chat it is the group `self` (`tool_groups`), so a turn that does not ask about her carries only its name; the prompt has no line for it. A question about her is told by its words, a typo included (`brain/self_answer.about`): the code runs the reading before the model is asked, the light model is skipped, a reply that calls working what the reading does not is replaced by the reading (`stood`), and what the reading says she did before backs saying it (`honesty.with_past`). On a call, an answer about her with no reading sends her back to read (`voice_note`). The app's undo button is on the trace too |
| `web_search` | `features/research.web_answer`: Exa snippets summarised in one model call, with sources. A search that could not run says why: the service's 402 is «the credit has run out» (`research_no_credit`), anything else that it did not answer |
| `weather` | `day` 0 today, 1 tomorrow, 2 the day after (all of one fetch; past it is refused, `weather_too_far`; before 21 Dec 2026 every day was answered with today's). `features/weather` (the city as itself, nothing appended); with no city, `home_city`: the city the app last showed weather for (`/api/weather` keeps it on `sandy_users.city`); with none saved she asks which city (no default, no guess from the zone; the route answers 400 `city_required`) |
| `image` | `vision.generate_image_with_azure` on the model's own prompt (FLUX, then Azure DALL-E); one a turn, a second is refused (so it never runs side by side). Since 20 Dec 2026, with `attachment_id` (a photo he sent in the chat) or `photo_id` (his album) it is `vision.edit_image_with_azure` on that photo instead, as the app's editor (`/api/image/edit`); a named photo that is not his or not a picture is refused (`image_no_photo`). A nude or sexual picture of anyone who may be under age, or out of a photo, is refused from the words before anything is drawn (`features/picture_rules.py`: this tool, the app's picture routes and `vision` itself) |
| `undo` | «تراجعي»، «لا رجّعيه»، «غلطت رجّعيها» take back the last change (everything one reply, or one tool of a call, wrote), however much was said since; `match_text` one row by name («رجّعي الحليب»), `count` the last that many rows. A deleted row comes back as it was (same id, text, dates, reminder, place in its list), an edited or cancelled one gets its old values, an added one goes (and the reply says it was removed, «شلت «جبنة»», `undo_removed`, when all it took back were adds); devices are not undone. Read from `blocks.changes`, seven days back; his rules and skills (with their versions) too, put back as they were (`_base.KEPT_ELSEWHERE`, `_base._put_back`) |

**His tables' tools** (`tools_tables.py`, phase three, for an account with the `tables` switch
on, through `tools._switched`, in the chat and the call alike, with `prompt_rules.TABLES_RULE` in the
prompt and in the call's per-session context; in the chat every turn also lists his tables with
their fields, `context.tables_block`, so a question about one reads it with `table_query`, not
`recall`): `table_create`, `table_list`, `table_change`
(rename, fields added, renamed, dropped, options, key field, `pinned`, or `drop_table`), `table_rows_add` (a new row
always, no question; a row named as one already there comes back `existing` only when it is that one,
`tables.same_one`: rows with a day are things that happened, the same only on the same day (a row's own,
else the day it was written) with every number within `SAME_AMOUNT` 10%; rows with no day are their name.
Rows of one call are dropped for no name they share, only an exact repeat, told in `existing`; the first rows of
a new table and a row he types in the app are always added. Then she asks «is it the same one?» and `anyway` adds it when he says it is another; owner's rule, 9 Dec
2026, after «صرفت ٢٥ جنيه» changed yesterday's 75 pharmacy row; `TABLES_RULE` says the same; an expense he told goes to his expenses alone, and into a spending table of his only when his line or a rule of his asks, `tools_tables._an_expense_unasked`),
`table_rows_update` (`set` puts a value, `add` adds to a number with `$inc`, a blank one set to 0 first in the same write: the model never adds),
`table_rows_delete`, `table_query` (where/sort/limit/columns/aggregate, every number the code's; an
aggregate's `times`, a second number field, multiplies each row's two numbers before the op, «the
stock's value», a row missing one adds nothing; a page's stat has the same `times`, since 13 Dec 2026,
thirty rows to the chat, all of them to a task's check: `ctx.whole`), `table_export` (CSV kept as an
attachment, `source="export"`, handed to the reply as `files`; on the call, a line pointing to the
app) and `table_restore` (it finds his dropped tables too, `tables.find(ref, dropped=True)`: live
ones first, then the dropped ones still waiting their seven days by id or name, newest dropped
first, so «رجّعي الجدول اللي انحذف» brings it back; every other tool sees live tables only). Rows and conditions are named lists (`[{field, value}]`, `[{field, op,
value?, to?, than_field?}]`), never a free-form object. Since the owner's 8 Dec 2026
decision, what can be undone is done at once and said with «تراجعي» offered: a table made (its fields
said), a change of its fields (naming the tasks that read a dropped field, `tables.references`), a
step back, rows changed in any number, a few rows deleted. What waits for a yes, in the code: the
whole table dropped (`drop_table`) and a delete that empties it (`everything`, or two rows or more
leaving none) or of more than `BULK_ROWS` rows in a turn (`ctx.artifacts["table_deleted_rows"]`). The
same call twice in a turn runs once (`ctx.artifacts["table_calls"]`). A refusal is
`{error: code, refused: kind, reply}` in his language.
`honesty.BACKED_BY` counts the table tools, `table_rows_update` notes what it corrected
(`takeback`) and `table_rows_delete` will not delete it, `table_query` runs side by side, and on the
robot's call `table_rows_delete`, `table_change`, `table_restore` and an update by `where` wait for
the owner's voice (`speaker._is_sensitive_call`).

**His pages' tools** (`tools_boards.py`, phase four, 9 Dec 2026, for an account with both the
`boards` and the `tables` switch on, `tools_boards.offered`; `prompt_rules.BOARDS_RULE` and
`context.boards_block` (his pages by title with their pieces) in the chat's prompt): `board_create`,
`board_list`, `board_change` (rename, icon, pieces added after one, changed by id, dropped,
moved), `board_restore` (a step back, or to a version; finds a deleted page too) and
`board_delete`. A piece reaches the model flat (`_PIECE`: type, title, table, x/y/by, where,
aggregate, a button's tool and named args…) and `from_flat` turns it into the description's own
shape; nothing is saved but through `board_spec.clean_spec`. Undoable, so each is done at once and
said by the code with «تراجعي» (`lang.with_undo`), the url `sandy://boards/<id>` and the page in
`ctx.artifacts["boards"]` (the reply's «open the page», `loop` → `result["boards"]`, and kept with the
reply in its conversation: the app sends them back with the message it appends, and
`conversations_api.boards_of` keeps `[{id, title}]` of well-formed ids, five at most, each title 80
characters, on Sandy's messages only); `_undo_offer`
counts a page made. The same call twice in a turn runs once (`ctx.artifacts["board_calls"]`), and in
one step `table_create` and `table_change` run before a page that reads them (`loop_steps._FIRST`).
`honesty.BACKED_BY` counts them, and «عملت» / "made" are add claims only of a thing she makes
(`honesty._MADE_THINGS`: a page, table, list, reminder… within four words after it) or made for him
by a pronoun («عملتلك ياها», "made it for you"); a slip after it («عملت غلطة», "made a mistake",
"made sure") is an ordinary sentence (`_SLIPS`), and a question word before it, «شو عملت اليوم؟»,
`honesty._ASK`, makes it his doing, not her claim. `table_change` names the pages that read a field it drops
(`boards.using`), and a held `drop_table` question names them too. On the call (since 9 Dec 2026)
as in the chat: the five tools in `declarations(user_id)` through `tools._switched`, `BOARDS_RULE`
in `voice_ws/memory.session_context` with both switches on (not `boards_block`: she finds a page
with `board_list`), each done at once and said with «تراجعي», the page's write telling the phone
(`{"sync": "boards"}`), so the app opens it after the call; on the robot's call `board_delete` and
`board_restore` wait for the owner's voice (`speaker._is_sensitive_call`); `tests/test_voice_boards.py`.

### 2.4b The browser: `page_read` (phase seven, session one)

Behind the `browser` switch: the tool, and `prompt_rules.BROWSER_RULE` in the chat's prompt and the
call's per-session context (`voice_ws/memory.session_context`), are there only for an account with
it on; without it the tool refuses. `features/web_page.read` reads a public page in up to three
steps, each only when the one before read too little (`THIN`, 200 characters): a plain request
(`_fetch_html`, the body cut at 2 MB, ten seconds), Steel's browser (`integrations/steel_client.scrape`,
`POST /v1/scrape` with `STEEL_API_KEY`), then Steel's screenshot read by the vision model
(`background.call("page_shot")`; Steel keeps the picture at a public link, so this is for public
pages only). Every link is checked before it is opened and at every redirect (`check_url`): http or
https, no name and password, ports 80 and 443, never a site of `BLOCKED` (payment pages; more from
`SANDY_BROWSER_BLOCKED`); the ones with an official connection (`NO_SESSION`: Gmail, Google accounts,
GitHub, Facebook, Messenger, Instagram) are read as anyone reads them and nothing more, since 4 Nov 2026: no session
is opened on them (`check_url(…, session=True)` in `read_signed_in`, `browser_job.start` and `page_fill`), their
sign-in page is `no_session`, never a login link, and the app keeps no sign-in and no level above read for them, never an address that is not public (`_public`). Why a page was not read is told apart (`PageError.code`, `lang` «page_<code>», since 4 Nov 2026): `missing` (404, 410, from the plain request or Steel's `status`: never another step, its error page never read as the page: ar.wikipedia's «/wiki/ESP32» was read as its «no such article» page and she said «ما لقيت»; the reply offers a search by name on the site, none is made), `refused` (401, 403, 429, 451: Steel is still tried, and refusing too it stays a refusal), no permission (`blocked`, `private`, `fill_level_read`: «ما عندي إذن») and `unreachable`, a technical failure. A page is `{url, title, text, links, items, via, warning}`:
its words in paragraphs, its content's links (navigation, header, footer and aside dropped) and its
`items` (`_items`, since 4 Nov 2026): its main repeated content, of the blocks of one tag and class side by side
(`MIN_BLOCKS`, three) the run whose own links say the most, one link a block, the one in a heading, else (one page linked twice is its first link, the title, since 8 Nov 2026: Mostaql links a longer description too) the one whose words mean most, never
one most blocks say the same (hide, past, «Add to cart»), an action or menu word (`_ACTIONS`, both languages), a
site's name (`_HOSTLIKE`), a search (`_SEARCH_FIELDS`: hn.algolia.com's «?query=») or the page itself; no code for
any one site (`tests/test_browser_items.py`: Hacker News saved, a store, an Arabic and an English list).
What it hides never reaches the model: read from its markup for a plain request or Steel's
scrape (`_styled`: its `<style>` rules and inline styles, not drawn, transparent, of no size,
placed far off the page or its words pushed out, clipped, scaled to nothing, or its colour on the
background behind it, the page's white by default; `hidden`, `sr-only`), and read as the browser
drew it in a page opened in a live browser, a signed-in read or a fill (`MARK_HIDDEN_JS`, marking
`data-sandy-hidden`; a fill whose page hides orders stops before any step, `fill_orders`);
when its words give an assistant orders (`_ORDERS`, both
languages; what it hides is held to more, an order to one in any shape, `_HIDDEN_ORDER`, but since 27 Dec 2026 its
name alone, in a hidden menu, tab or «Ask AI» box, is none: only words aimed at the assistant, since 4 Nov 2026, when «weather data for AI assistants», a
Hacker News title, raised it through a rule for «to/for … assistant»; a title naming one or saying «ignore», «system
prompt» or «تجاهل» does not, `tests/test_browser_orders.py`; the protection is that nothing on a page is followed), `warning` is set: in the chat the code adds `page_warning` at the end of the reply,
before a held question (`loop`, `ctx.artifacts["notices"]`), whatever the model wrote; on the call
the tool's answer carries it to be said. Once a page was read in a turn, a call (the whole call's, `voice.dispatch(browsed=)`, its model keeps everything till it ends) or a task (its check's page, `tools_browser.task_read`, the task's words as his), the next read goes only to a site read already, a link in his own words, or a link the page has, unchanged (`_followed`, else `page_not_followed`); a link made on a site read already never carries a value of his (`_carries_his`, `page_carries_his`, told at the end of the reply by the code): the memory the model was given (`context.build_system(memory=)`, and his recent turns; on a call or a task his profile and facts), and every tool's answer but a public one (`tools_browser.saw` from `tools.execute`, `_PUBLIC`), watched as the gate watches a typed value (whole up to 80 characters, words from five letters, numbers from four digits, as it is or encoded, `browser_gate_urls.readings`), less what his message itself says. The same for a search or a fill begun after a page (`_searched`; the home page of another site is allowed to a search, with nothing of his in the link or the request), and a page's link that reads as an act (`_does`: log out, remove, pay…) is not opened with his sign-in unless he sent it (`page_link_acts`). A page is read within `web_page.FETCH_S` in all, and its styles within a bounded number of tries (`MAX_MATCHES`). Three pages a turn; Steel calls count a day per account on
the usage row (`usage_store.take_browser_call`, `SANDY_BROWSER_DAILY`, 100: checked and counted in one write before each call, a read, a signed-in read or a fill, so two at once never both take the last; a count that cannot be read or written refuses, never opens) and are billed on the
trace. A task's model never has his own data (`tasks.PRIVATE_READS`: recall, summarize, device_state) and a page read in one step (`tasks.step_tools`: a check on his data keeps those and no page, a check on a page or a page among its tools keeps the page and none of them; a call to a tool left out is refused). A task may check a page (`tasks.READ_TOOLS` has `page_read`; only with the switch on,
`tools_tasks._check_allowed`, and a run with it off fails its check): a page that states what it
sells for machines (schema.org Product in JSON-LD or microdata, else Open Graph's price; `page_offers.offers_of`,
`offers` `[{name, price, currency, availability, url}]`, 20 at most, read before its scripts are dropped,
handed to the model by `page_read` too) is compared by those, so a watched price is the product's own and
never one of the products shown beside it (13 Dec 2026, after the film's price job); else a listing (five items
or more) is compared by its items, else by its words, without the time that moves by itself
(«منذ دقيقتين», «2 hours ago», `web_page.for_compare`), and a result from a page that gives orders
carries the warning line (one task may read up to `tools_tasks.MAX_PAGES` pages, `check_args` `{urls}`,
read as one, `web_page.together`, with one memory and one message, the warning naming only the page it is of), and every page read or fill names its source at the end of the reply
(`sources_line`, by the code, unless the reply already names it; a watched page's result too).
A task may check one of his tables (since 6 Dec 2026, `tasks.READ_TOOLS` and `PRIVATE_READS` have
`table_query`; only with the `tables` switch on, `tools_tasks._check_allowed`, and a run with it off
fails its check). Before it is saved `tools_tables.task_check` keeps the check by ids: the table id,
each condition by field id with his raw value (a relative date read again each run), and by default
the key field as the one column, so a rename breaks nothing and a number moving inside the condition
is no news; the result lists the rows under the condition by id (`task_diff` compares rows by id), so
«tell me when something runs low» tells once when a row enters and once when it leaves. In a step,
`loop` runs `table_create` before the other calls whatever their order, so the alert made with it
finds the table. A check whose table or field is gone fails (`task_runner._probe`)
and stops after three. A list task never hears a table event (`tools_recall.in_scope`).
`tests/test_tables_tasks.py`.

**Session two (2 Nov 2026).** *Sites* (`features/browser_sites.py`, `sandy_browser_sites`, scoped):
per site his `level`, `read` by default, `fill` (never sends) or `submit` (sends on his yes), his alone to set
from the app (`PATCH /api/browser/sites/<path:site>`, a site not listed yet added by its name, `valid_site`: a public
domain, never an address or a bare word; since 4 Nov 2026): `set_level` takes his signed-in session (`Hand`, made
from the route's claims, the one caller; `tests/test_browser_site_levels.py` reads every module of the app for any
other) and refuses while any tool runs (`ctx.IN_TOOL`, set by `tools.execute`), and no tool takes a level; a fill
refused for the level says why and ends the reply with `sandy://browser/site?site=…` (`tools_browser._level_refused`,
by the code), which opens the Sites screen on that site (`BrowserView(focus:)`, offered to add when not listed), and
his sign-in: what the app sent after he signed in by hand in a web view on a store of its own
(`BrowserLoginView`), only that site's cookies and storage (`clean_state`: known fields, the
site's own domains, nothing named like a password), sealed with Fernet on a key derived by HKDF
from `SANDY_LTM_KEY`, the account and the site, never kept without the key; «طلّعها» drops it.
A sign-in page (a password field and under `LOGIN_TEXT` of text) answers with
`sandy://browser/login?url=…`, put at the end of the reply by the code; a site with a sign-in is
read in a Steel session of his own (`web_page.read_signed_in`: `steel_client.create_session`, his
cookies by `Storage.setCookies` and storage by origin, `integrations/browser_cdp.py` on
`cdp-use`), released and billed by the hour (`pricing.FEES["steel_hour"]`). *What stops it*
(`brain/browser_guard.py`, `forbidden`): a password field, a card field, a captcha, a payment page,
read from the page's fields, frames and address (`SNAPSHOT_JS` live, `of_html` from markup). A password field counts only while it shows (`shown`, since 15 Dec 2026: a header's closed «Sign in» box stopped every form under it; markup cannot tell, so `of_html` counts every one and a sign-in page read plainly is still known), and a field that takes a password or a card (`secret`) is never typed in by a fill, whatever the value: the fill stops as on a page that shows one (`_vetted`). A checkout's address alone (`_PAYMENT_PATH`) stops nothing since 15 Dec 2026 (the fill is sent there for his delivery details, and many shops take cash or a transfer): it stops once the page can take money as it is, a payment company's frame on it (`_PAYMENT_FRAMES`) or a saved card it shows (`saved`, `_SAVED`); a payment company's own address (`_PAYMENT_HOSTS`) and a card field still stop it anywhere.
*A fill* (`sandy_browser_jobs`, scoped, a day). Its code is a file for each part of it, in `features/`:
`browser_job` begins it, drives it to its end and holds its limits; `browser_store` its row and its states; `browser_sessions` its Steel
sessions, closed and billed once; `browser_page` what is read on the page and what an action there would do; `browser_fast` the
form filled at once; `browser_agent` what decides for browser-use's agent (which runs in `cloud/driver`, §2.4g); `browser_ask` the question, his yes and what the page answered;
`browser_view` what he sees of it; `browser_told` what he is told. `page_fill` on a site of
level fill or submit opens a Steel session and runs on a pool of its own (`_POOL`, never the shared
workers: a held fill keeps its thread). It runs only on the versions it was proven on (`PROVEN`, browser-use 0.13.14 and cdp-use 1.4.5,
both pinned; any other and no fill, no session). That browser-use is a wheel of ours in `cloud/vendor` (since 24 Dec 2026,
`0.13.14+sandy.1`, made by `scripts/vendor_browser_use.py`): PyPI's code byte for byte, only the pins that held back the
security fixes of pillow, pypdf, anyio and mcp loosened. 0.13.14 is the last of its line, and 1.x is not taken on this
server: its agent writes Python and runs it here, driven by the page it reads, past `_Asking`'s look at each action and
within reach of the server's own environment (its MIGRATING.md, «Trust model»); it needs a machine of its own with no key on it. *Its limits*: `MAX_STEPS` for the whole fill, counted by us too, a cost in
dollars (`SANDY_BROWSER_FILL_USD`, 0.30: its model calls and fees on its trace and its Steel time,
`_spent`, `Trace.cost`), one open fill per account (`SANDY_BROWSER_FILLS_EACH`) and
`SANDY_BROWSER_FILLS` (3) across the server (counted in Mongo and by the pool's own slots; the
fill is written down first and counted with those written before it, `_admitted`, so two begun at
once never both get past a limit; "before" is `began_us`, whole microseconds, then the id
(`_base.written_before`, background jobs the same): a stored date keeps milliseconds only, and three
begun in one were ordered by a random id; a handed page counts too), and
each fill counts on the day's browser calls (`SANDY_BROWSER_DAILY`). *The fast path first* (since 13 Nov 2026, `brain/form_map.py`, `browser_fast._fast`, `FAST`): the form read once by the code from the page as the browser drew it (`FIELDS_JS` marks every field it does not show; key, label, kind, options, required; a field's label is the one for its id nearest to it, `_label`, as the page's read-back names it, `_NAME_JS` in `_FILLED_JS` and `_FIELD_JS`: a page may give two fields one id, and on 7 Dec 2026 a date field was called «Contact number» and asked for by its key «pickupdate»; `tests/fixtures/forms/expandtesting_validation.html`), the model given those fields and his own words alone (`_mapped`, `background.call("form_map")`, `form_map.SCHEMA`), never the page, its table checked by the code (`form_map.checked`: a value typed is his, `fill_values.vet_type`; a choice one of that field's own options and his, `vet_choose`; a field the form has not dropped), every field then filled at once (`_put`: the page's own setter, `input` and `change` told; the gate told each value first, `gate.acted`), the fields read again for what a choice showed (`FAST_ROUNDS`, 3), and its send button asked of him as the agent's click is (`asked`, so `_hold` asks the required empty fields together first, then the question, and his yes is the real click). A form it does not take goes to the agent (`form_map.read`'s `hard`: none, several, `steps` (a Next), `own_controls`, a file, no send; a table that cannot be read; a form that changed), within `AGENT_RUN_S` (six minutes since 9 Dec 2026, the fast part counted in; the fast path itself is cut at `RUN_S`, three minutes); `browser_fast` and `browser_fast_skip` on the trace. *Each site's form map* (since 9 Dec 2026, the owner's decision: keep it, re-read the page when it changed; `features/browser_forms.py`, `sandy_browser_forms`, scoped, a row per site and page path, kept 30 days): what `form_map.read` made of a page (form, fields, why it is hard) and its send button's words, under the page's structure mark (`form_map.PRINT_JS`, a few lines however big the page: each form's fields, options, labels, buttons and controls, and which are shown, never a value; `fingerprint`, sha256); `browser_fast._form_of` reads the mark first and uses the kept map while it is the same (`browser_form_kept`: no markup read, a hard page straight to the agent), else reads the page and keeps it anew. After filling, the mark is read again and the page re-read only when it changed (a choice showed a field). Labels and keys of the page's own markup only, never his values; erased with the account. Saved forms in `tests/fixtures/forms/` (httpbin's, Arabic, English, required missing, in steps, a choice that shows a field). *The question is on the
action*: browser-use's agent (our model, `brain/browser_llm.SandyLLM`, every step through
`background.call("browser_step")`, `MAX_TOKENS` 4000 a step's answer and its call cut at `CALL_S` 25 seconds over all the providers it tries, `background.call`'s `budget`, since 15 Dec 2026; the site's domains only, no frame of another site
(`cross_origin_iframes` off), `EXCLUDED` actions off, a screenshot of the page with every step, its elements' indexes drawn on it, scaled to `SCREEN` (1280x720; `use_vision=True`, since 15 Dec 2026: browser-use's "auto" sent one only when the model asked, and it never did), `MAX_STEPS` 25 (15 until 15 Dec 2026: a shop's order or a form in pages took all of them), up to five actions a step (`AGENT_LIMITS`; a value refused as not his is told to it as a result, `NOT_HIS_RESULT`, never an error, since browser-use drops the rest of a step after an error: on 12 Nov that made every step one action), its telemetry off; since 4 Nov 2026 a time of its own work in all (`RUN_S` three minutes for the fast path, `AGENT_RUN_S` six once the agent works, since 9 Dec 2026; a slow fill keeps `limit_s` and is told the limit it passed) and `STEP_S` thirty
seconds a step (twenty until 15 Dec 2026), `_agent`'s own watch: past either it stops (`slow`, `step_slow`), its session closes, and he is told it did not finish and why, nothing sent; the fill's loop is closed once it ends whatever the agent left on it, what will not stop given `STOP_S` and never waited on for good (`_ran`, since 6 Dec 2026: browser-use's event bus, cut mid-step, swallows its cancel, and `asyncio.run` waited on it, so a fill on Steel stayed «running» past its time, never told); a browser call past its own `browser_cdp.CALL_S` is a fault (`broke`, «صار خلل بالتعبئة»), never told as the fill's time (since 6 Dec 2026, when a busy page's read timed out 40 s in and he was told it took more than three minutes)) has each
action looked at before it is done (`_Asking`): a value typed, a box ticked or an option picked must be his (`brain/fill_values.py`,
since 4 Nov 2026, when a fill typed «123-456-7890» and «نبيل لارج» he never gave: his values read by code from his own messages of
the conversation, `tools_browser._his_words`, and his profile's name (never asked for), never the model's `details`; as he
said them (`brain/fill_spoken.py`: a run of his own words, a number or a day said in words), a phone by its digits, a day by the day it names (`DATE`, `_days`: 2026-12-20 or 20/12/2026, both readings of one that could be either; only into a date field, never a phone or a name, and a date field given it as YYYY-MM-DD, `day_of`; since 8 Dec 2026, when «PickUp Date 2026-12-20» was refused as not his and always asked); a choice of his never typed into a text field, `A_CHOICE`; never one kind of value in a field
of another, `WRONG_FIELD`; a choice named in the other script by its letters, `_skeleton`, «لارج» → «Large»), read from the
element itself (`_FIELD_JS`, `_vetted`), else not done and kept on `gate.refused`, asked of him in the question or, with nothing
to send, as the fill's end (`needs`, `fill_values.asked`); a form's required fields still empty are asked of him together, before any question to send (`fill_values.required_empty`, `fill_needs`: his answer starts the fill again), so the question shows every field with its value and an optional empty (`_FILLED_JS`, groups by their ticked options; `fill_values.summary`); a click on what sends (`_SENDS_JS`: a form's
submit, a button in a form, one that names a send in either language: send, submit, buy, checkout,
delete, publish, accept, confirm, subscribe, pay, order and their kin, إرسال، تقديم، شراء، حذف، نشر،
موافق، اشترك، ادفع and theirs) or an Enter in a field is
not done; a line break typed is refused. *A click by place* (since 15 Dec 2026, `coordinate_x` and `coordinate_y` on the screenshot, `set_coordinate_clicking`, for what has no index) is looked at on the control under the point (`_picked`, `_under`: the point taken to the window as browser-use takes it, plus the page's scroll, `DOM.getNodeForLocation` without pointer-events none, then `_CONTROL_JS`, the nearest button, field, link, label or role it belongs to), so it is vetted, held when it sends, counted as a repeat and told to the gate (`ClickCoordinateEvent`, `on_click_point`) as a click by index is; his yes clicks that control again; a point with nothing under it is refused. *A form in pages* (since 9 Dec 2026, the owner's
decision: one question, before the final send): what submits nothing and names only the next page, a script's
Next (Next, Continue, Proceed, التالي، متابعة، استمر; a send word always wins, «Confirm and continue» is a send), is
a step (`_SENDS_JS` answers `step`); anything that submits a form is a send whatever its words (an input submit or
image, a button in a form not type button or reset, one with formaction; since 9 Dec 2026, when a submit labelled
Continue was stepped through and the final send went without his yes), so a form whose server makes the pages asks
at each page; on a `submit` site, with pages left (`Gate.can_step`: `asks`, not his, under `browser_gate.MAX_PAGES` 8),
the agent's click on it is made, and the gate lets that page's own sends go (`Gate.step`, `_steps_through`: from
that tab, to the site or a host he trusts, `STEP_SENDS` 3 within `ACTED_S`, a read too, anything else blocked and
nothing held; a value of his to any other site still stops the fill), until the agent's next action, a value
typed or his yes (`end_step`); what he filled on each page is kept (`gate.pages`) and the one question shows every
page's fields (`_every_page`), the required empty asked of the page it is on. On a `fill` site, or past the pages,
a step is asked as a send is. The fast path leaves a form in pages to the agent (`form_map.read`'s `steps`). The fill then holds the page as it
is, the gate still on it, up to `HOLD_S` (five minutes since 4 Nov 2026, a time of its own, never counted in `RUN_S` or `AGENT_RUN_S`; then let go in one write, `_expired`, so a
yes that came first stands, its page closed, and he is told politely where he was asked, `fill_expired`, nothing sent), beating `beat_at`:
`held`, a `needs_confirmation` naming what he filled (read back from the page, never a password or
hidden field). *A change he asks for* («عدّلي الإيميل لـ…», "change the phone to …"; since 9 Dec 2026, the owner's
decision: change it and carry on): his message is no answer to the question (`confirm.read` says `other`), so the
question stays (`asked_once`) and the model calls `fill_change` {field, value} (`tools_browser.fill_change`, in
`FILL_STATE_TOOLS`), on his open fill (the conversation's first). The change is queued on the fill's row, sealed with
his words (`browser_ask.change`, `changes`), and the fill makes it on its own page: waiting for his yes at once
(`_answered` answers `CHANGE`, `_answer` makes it and waits again, its `HOLD_S` from then), still filling just before
its question (`_hold`). `_changed` takes the queue in one write, finds the field he named among the page's shown fields
(`form_map.every_form`, `field_named`: its label or key, a label that holds it, else the one field of the kind it names,
«الإيميل» for «Email»; two that fit are none), lets the value through `form_map.checked` with his new words added to
his values (a value he never said is `not_his`, a choice one of its own options), fills it as the fast path does
(`_put`, the gate told first; what that makes is blocked while his yes is awaited, `Gate.waiting`, never held as a
second question), and writes back `changed` ({id, ok, field, why}); the tool waits `CHANGE_S` (15 s) for it and says
«غيّرت …» and the same question with what the form now says (`fill_changed`), or why not (`fill_change_no_field`,
`fill_change_not_his`, `fill_change_wrong`), or, still filling, that it will (`fill_change_queued`). Never a new fill,
never the fill dropped; his yes still sends once. His yes (`submit`, `APPROVED`) makes the real click (`Input.dispatchMouseEvent` on the element's centre in the page's own
coordinates though it lie in a frame of the site, `DOM.getContentQuads`; refused, «moved», unless
the element `DOM.getNodeForLocation` finds under that point, asked in the page's coordinates as
scrolled, `Page.getLayoutMetrics`, is that very one or inside it) or Enter on that same
element of the same page (`_act`; the emergency stop, or the fill no longer `APPROVED`, asked last, just before the action, and nothing is done), and the page that answers is read for one sentence, never pasted (`_judged`, `background.call("fill_result")`: accepted or refused and why, in his language; a reason with a link or marks is dropped; `fill_done`, `fill_site_said`), «sent ✅» only for a send the gate let through after his yes, that the site answered under 400 with no page asking for a card (that page is handed to him, `fill_to_pay`) (`gate.sent_id`, `gate.sent_status`, from `Network.responseReceived`; else `unsent`, `no_answer`, `site_refused`; an agent that stops with nothing asked is told to press the final send, which asks him, up to `NUDGES` 3 times, each from the page as it is now and within the fill's time and cost, and never when the page's scripts were blocked on another host, which is asked as trust (since 15 Dec 2026, when an order stopped filled at its checkout: `_NUDGE`, the row's `nudged`, `browser_nudged` on the trace), and is `unfinished` once those are used, never told as a result and its own words never reach him, since 8 Nov 2026); nothing is ever sent
again from a copy. A `fill` site hands him the page (`HANDED`, what he filled named, the live
link), with no question its yes could not answer, in the background too. A page handed to him (a `fill`
site's, or one he took over, `take_over`, `his`) stays open with the gate on it until it closes
(`_handing`): five minutes at most (`HANDED_S`), his stop or the gate's; once he took it over what
he sends to its own site goes (`gate.his`), and nothing of his to another; then Steel closes it
and the gate comes off. A handed page counts as an open fill (`_limits`) and is gone from his list
once closed (`open_jobs`, `live_url`); once it closes he is told in the chat he asked from, whoever waited (`fill_his_closed`, since 4 Nov 2026). *The gate* (`brain/browser_gate.py`) is the
safety net under it, our own connection: every target, tabs now and every tab, frame and worker
later (`Target.setAutoAttach` with `waitForDebuggerOnStart` on the browser and on each target),
has `Fetch.enable`, no websocket or peer connection in its scripts and, in a page, no hint to open a name or a
connection to another host (dns-prefetch, preconnect: by every way a script can put one in, markup
written, a node put in, its rel or href changed in place; `x-dns-prefetch-control` off)
(`page_guard`: `PAGE_GUARD_JS`, before the
page's own, `Page.enable` first or it never runs; on a fill `FILL_GUARD_JS` too, no EventSource and
no new window to another site, which a search never gets: it reads the site as it is; another site
is told one way by both, `Gate.away`: not the page's own site nor a host he trusts for it, an address
read against the page's `<base>`; a window opens on an address of the site only, never an empty one,
and the page is handed none to send elsewhere; a form that stays in the tab is left to the gate; under it the
browser itself is asked about every page on its way to another site, `_ANY_PAGE`, so a new window's first request is
stopped even before the gate is on that window; a browser that refuses to be asked is logged and the guard stands alone), websockets blocked and watched: one made anyway stops the fill («socket», its host kept), but not a search with nothing of his watched (no sign-in of his and nothing he typed, so the page's own websocket carries nothing of his: it stays blocked and logged, since 16 Dec 2026). The gate is said to be on only once it is on the tab already open, so the form's own page is seen from its first request. A new tab its opener has no hold of (`canAccessOpener` false: a link or form to `_blank`) has no page to answer until it runs: it is let run once its requests stop at the gate, what was asked of its page done before the page's own scripts (`_cover`, `let_go`; until 22 Dec 2026 it waited `CALL_S` and stopped the fill). A page's own worker has no `Fetch` of its own in Chrome: what it and its own workers send stops at the gate on the page, so that one refusal is no failure (until 22 Dec 2026 a page with a worker, any Shopify shop, stopped the fill). A target the gate cannot be put on stops the fill («uncovered», its host kept, `breach_host`), unless it is already gone: a frame that closed meanwhile (an ad's, a consent banner's) waited for the gate and ran nothing (`_still_there`, since 16 Dec 2026). The page's own site (told by the public suffix list,
`publicsuffixlist` bundled and its private part too, so `a.netlify.app`, `b.github.io` and
`c.herokuapp.com` are each a site of their own): reads go, after his yes exactly one send goes, the first page or script request (`SENDS`: Document, XHR, Fetch; never an image, a beacon or another load) from the tab and frame the click
lands in once it is made (`approve`, the frame from `DOM.getNodeForLocation`; when he was asked about a held request, only that request, its method and address, `armed_for`), and the gate shuts
behind it (`shut`, also when nothing went); a request right after a click or a key the agent made
(`acted`, `SENDING`: a click, an Enter, any key, for `ACTED_S` (ten seconds) after it) is held (`HOLD`, `gate.asked`): answered at once
with nothing (204, `Fetch.fulfillRequest`), never kept waiting in the browser (a waiting request
freezes its page and would go the moment our connection dropped), so it goes nowhere and the page
stays as it was; the agent stops (`on_hold`) and he is asked about the action that made it
(`gate.action`, the agent's last element: a click, a key, a typed value): any send, and once Sandy
typed (`wrote`, a choice in a list too, `select`, and a click that sets a value, by index or by place: a checkbox, a radio, a list's choice, one drawn as such or a label, `browser_page._changes_value`) any read too (a link with its query, a script's fetch); what a page loads from another site (a script, a style, a font, an image) goes until she writes, and after that only a script, a style or a font, by GET, from a site the page had already loaded from (`_loads`, the owner's choice of 22 Dec 2026: a date picker loaded late and the next page of a form work), never an image, media or a new site (a new site's host asked about as trust if the fill fails, below), so a value split or keyed past `_carries` has only the sites the form is built from to leave by; a search, `Gate.browsing`, never counts as writing); and once she typed, any request to the site that carries a value of hers (`_carries`), whatever made it (a script, a choice in a list) and whatever it is (a read, an image), held the same way, or failed on a site she only fills (`gate.asks`); one exception once she has written (`Gate._totals`, the owner's choice of 23 Dec 2026, so a shop shows the total for his address): a script's POST (XHR, Fetch) to the page's own site, never another site nor a trusted backend, that only refreshes the order's total, named exactly in one place (`browser_gate_urls.TOTALS_QUERY`: WooCommerce's `wc-ajax=update_order_review`; `TOTALS_ROUTES`: the block checkout's `cart/update-customer` and `cart/select-shipping-rate`, by path or `rest_route`; `refreshes_total`: one such name and no other, so `wc-ajax=checkout` or two names are not one), goes with her values in its body, never with one in its address, and never takes his yes's one send; nothing that orders, books, pays, signs in or makes an account is ever listed; his
yes makes that same action again on that same element under his yes (`_act`: the real click,
Enter, or the field telling its change again, `_CHANGED_JS`), with no element nothing goes
(«moved»); on a fill-only site that is all, the page handed to him filled. What he filled is read
before each click or key of the agent (`gate.filled`: a page may empty its form on the answer);
any other send is blocked. Another site: what
a page loads goes (script, style, font, image, media, by GET), anything that sends is blocked and
logged and the fill goes on; a host the page's scripts called (XHR, Fetch) is kept (`gate.backends`).
*A search on a site* (since 15 Dec 2026, `browser_store.BROWSE`, a job's `mode`; a fill is `FILL`): the same agent, session and gate, asked to find what he wants on the site and read it back, not to fill a form (`_BROWSE_TASK`, in his language; since 16 Dec 2026 it keeps the site's currency, language and country unless his request names one and closes their pickers, reads a detail the results list hides on the item's page, and answers as a numbered list, one item a line, its name and its details joined by « · », never points under an item; since 24 Dec 2026 with no bold or other marks, a members' price named as one with the normal price beside it, an item exactly at a bound he gave («above 8») left out or said to be at it, and in Arabic its closing line in her spoken dialect, never formal Arabic). What he reads of it goes through `browser_told.answer`: marks taken out, and a line added when an item is exactly at «above N» (`browse_at_bound`, both languages). A step logged with only its tag («button») reads bare (`_TAGS`, `_label` no longer falls back to the tag), and the app heads a finished job «شو صار», «ليش وقفت» only one that stopped short (`BrowserEndedView.heading`, the view's `status`). It types the words of his request, picks from lists and calendars, filters, sorts and opens result pages on that site, without his yes; it is given none of his values (`values` empty, no `said`), never uses his sign-in to the site (`apply_state` skipped), and never types what looks like his (an `@`, or nine digits or more in a run: `_his_looking`, `TYPE_ERROR`). Keys are named keys and shortcuts only (`_a_key`, a fill too), and Enter or Space on what would commit him is refused as the click is (`_KEY_COMMITS_JS`). A click on what would commit him is refused and the agent told to go on without it, closing or leaving the banner or pop-up it was on, and to finish with what it has only when there is no other way (since 20 Dec 2026: told to finish, a Jumia search ended at its cookie banner's only button, «Accept cookies»; `_BROWSE_TASK` also leaves a banner with no private choice as it is) (`_COMMITS_JS`, by the control's words when they are short, book, reserve, pay, buy, order, checkout, sign in, sign up, register, subscribe, accept, agree, confirm, send, submit, in both languages (a date named «تسجيل الوصول» or «تسجيل المغادرة», check-in or check-out, is none, since 20 Dec 2026), or by where it leads, a sign-in, checkout or payment address; `COMMIT_ERROR`, `browser_commit_refused` on the trace); a password or card field still stops it, as do a payment page, a captcha and words that give orders (`browser_guard`). The gate lets the site's own requests and those of the hosts he trusts go and holds nothing (`Gate.browsing`: what it types is never watched as his); another site is as for a fill. No fast path, no question, no trust question. It ends `done` with what the agent read (`result`, sealed, links taken out, `FOUND_CHARS` 1500 at most, `_found`), or `unfinished` with nothing; what came of it is told as a search (`_told_search`: «هاد اللي لقيته على …، زي ما مكتوب عالموقع» then its words, `browse_done`; `browse_short` past its cost, steps or time, naming which and the limit, `_limit`; `browse_none`; `browse_broke` with the error; `browse_failed` with the reason on record), and while it runs its line is `browse_progress`. Its cost cap, steps, step time and model are a fill's (`SANDY_BROWSER_FILL_USD`, `MAX_STEPS`, `STEP_S`, `browser_step`). *`page_browse`* (`tools_browser.page_browse`, `BROWSE_SCHEMA`) starts it: `url` his link or the home page of the site he named, `goal` everything he asked for with no detail of his; no site asks which (`browse_which_site`); within `WAIT_S` its words come back to the model as data (`found`, with `_NOTE`), else it goes on in the background (`browse_background`, said in the code's words) and `_tell` leaves them in his chat and in what she remembers of it (`stm.save`, `via` background, since 16 Dec 2026, when «شو صار معك» after a search ran it again), so his next message there reads them; `_tell` does this for every end it tells. `prompt_rules.BROWSER_RULE` sends a request on a named site, or with filters and sorting, to it and not to `web_search`, and `page_read`'s description points there too; its step line is «بدوّر على …» (`step_page_browse`).

*One true state*: her question, a page handed and his taking over are written only over the status they replace (`_save(was=)`), so a stop pressed in the same moment stands; the loops read the status alone (`_state`); a session whose id could not be kept is closed at once (`start`). His yes is for the form: a script's own read made first goes without taking it (`gate.read`), and each page of an order asks again (`next_page`, `go_on`).

*Why it stopped, always* (since 15 Dec 2026, when he asked why a fill stopped): every end is told with its exact reason, never only «something went wrong». A limit names itself and its amount (`fill_cost` and `limit_cost` the cap in dollars, `fill_steps` and `limit_steps` the `MAX_STEPS`, the minutes or seconds of `slow` and `step_slow`, `loop`, `more`); a fault keeps its error on the job (`error`, sealed: the exception's kind and the first line of its message, an address cut to its host, 120 characters at most, `_fault`; a browser call past its time `CALL_FAULT`) and is told with it (`fill_broke`, `browse_broke`); an end with neither names the reason on record (`fill_failed`, `browse_failed`); a fill that never pressed its final send says so and how often it was reminded (`fill_unfinished`); a server whose browser library is not the tested one says that (`browser_unproven`).

*A site's backend* (since 6 Dec 2026, when the owner's shop, which keeps its prices and takes its orders on Firestore, could never load or order): a host he trusts for the site (`browser_sites.trusted`, `Gate(trusted=)`, exact hostnames, never a wildcard) is the site's own for what it sends: a request carrying a value of hers (once she typed) is held for his yes or goes as the one send of it, exactly as the site's own (on a fill-only site blocked); any other, a read, a stream, a post, goes; once he took the page over his sends go. Nothing is ever trusted by itself: a fill that could not get through its page (`TRUST_AFTER`: `slow`, `step_slow`, `steps`, `unfinished`, `needs`) while the gate blocked its scripts' calls to other hosts, or (since 23 Dec 2026, the owner's choice) a script, a style or a font from a site the page had not loaded from before she wrote (`Gate.to_trust`: those calls first, then these late loads' hosts; never an image's or media's, never one a value of his was stopped on; a fill that gets through asks nothing), ends `trust` with those hosts (`hosts`, `TRUST_ASKED` 3 at most, `_trusting`), and he is asked once through the confirm flow, the question naming them and the site (`trust_question`: «ما قدرت أكمّل على …: الموقع بيحكي مع …» then «متأكد إنك بدك تسمحلي أتعامل مع … على … بس؟», `fill_trust_ask`, `fill_trust_why`; in the chat or, detached, left there by `_tell`), its held id `TRUST_ID` + the fill's so no other question's yes can keep a host; his yes keeps them (`browser_sites.trust`, reached from `tools_browser._trusted_again` alone, the newest `MAX_TRUSTED` 5 per site) and starts the same fill again in the background (`fill_trusted`); his no is kept too (since 9 Dec 2026, `browser_sites.refuse`, the row's `refused`, from `tools.REFUSED["page_fill"]` = `tools_browser.page_fill_refused` in the chat and on the call, `voice._answer_held`; a new request or an unclear answer keeps nothing), so a host is asked about once per site and account: `_trusting` never asks about a refused one, and a fill that met only refused hosts ends `UNTRUSTED`, told so with the Sites link (`fill_untrusted`, a notice by the code). Either answer is his to forget from the Sites screen, which lists both (`trusted`, `refused`; `DELETE /api/browser/sites/<site>/hosts/<host>`, `browser_sites.forget`, `SiteRow.hosts`): the next fill that meets the host asks again. A fill a gate stopped never asks, and a host a value of his was stopped on is never asked about (a leak's own host: asking then would teach a yes to the very address that took his value; a site whose only call to its backend is the order itself still stops as a leak). Any site but its own and the hosts he trusts: a request whose address or body carries a value
Sandy typed (as typed, escaped once or twice, in base64 or its web form, or in hex; the whole value
from `MIN_TYPED` 3, its words from `MIN_WORD` 5) stops the fill (`leak`), an image too. A stop
cancels the agent at once (`on_breach`), closes the session and tells him why, naming the host it was about (`_breach` keeps `breach_host` on the job as `host`; `fill_leak`, `fill_socket`, `fill_uncovered`, and for a search `browse_leak`, `browse_socket`, `browse_uncovered`, each saying nothing of his went and a search's offering another try, since 16 Dec 2026); no gate, no fill. A gate whose connection drops at any moment (`CUT`: cdp-use's reader of it ends, `_message_handler_task`, not by our own stop; the browser then asks no one about any request) stops the fill as a leak does: the agent's step is cut at once and never goes on on its own connection, a held fill or a handed page stops too, and Steel closes the session. Whatever stops a fill (a leak, the emergency stop, an error, its
end), Steel closes the session first and only then does the gate come off it (`_shut`, in
`_drive`'s own `finally`): while Steel has not closed it (`steel_client.release` and `closed` both
say no) the gate stays on and Steel is asked again every `SHUT_S`, until Steel's own time is up. A session is closed once, by whoever gets there first
(`_release`, `closed_at`); the emergency stop, the account deleted or reset (`account_delete._erase`)
and «طلّعها» on a site (`browser_sites.sign_out`, that site's fills) close every open fill's
session at once (`stop_for`), not when Steel would a quarter hour later. A fill beats (`beat_at`, `BEAT_S`) while it
holds its session; every minute (`schedule_runner`, `browser_sessions.sweep`) a session no one holds
any more (no beat for `STALE_S`, a page handed to him included, a fill that ended
without closing) is closed and billed on his account, never past `SESSION_MS`; a fill so lost is told in his chat, once (`fill_lost`). A process that ends (a restart, a deploy: SIGTERM, SIGINT or SIGQUIT, `close_on_exit` from `bootstrap` in every worker) closes every session it holds at Steel first (`close_held`, `_HELD`, right in the signal's handler, once however many signals come, `_CLOSED`: no pool,
since at the interpreter's exit pools take no more work, and on 4 Nov 2026 the deploy's second SIGTERM failed there with «cannot schedule new futures after
shutdown»; `CLOSE_S` 3 s each, `EXIT_S` 10 s for all, a session that did not close logged by its id), each fill failed «restart» and told in his chat while time is left (`_tell_as`, `fill_restart`, since 13 Nov 2026), and only then does what the
signal did before. A fill begun as the process ends, its pool taking no more work, never runs: its slot is given back, its session closed at once and it ends «restart» (`_on_pool`); a running fill's own hops to a thread (the form's table, the reading of the site's answer, `_off_loop`) are let go then, as a reading that failed (since 8 Dec 2026). As a worker boots (`close_orphans`, from `bootstrap`, in the background) every session open at Steel on our account (`steel_client.live_sessions`)
that carries this environment's mark (`metadata.sandy_env = config.ENV_MARK`, set at creation; since 6 Dec 2026, so a local boot never closes production's fills; an unmarked or foreign session is left to Steel's own timeout) and that no live process of ours holds is closed at once: one no row knows, past `ORPHAN_S` (60 s, a signed-in read's own before that), and one whose row's
`holder` (`HOLDER`: dyno, its server's master by pid and start, pid; saved by `_run`) is this dyno's earlier server or a worker gone; another dyno's while it beats is left. His «no», a new request instead of an answer, or a second unclear one (taken in one write, as his
yes is: when «اه» and «لأ» come at once only one of them is) closes the session at once (`confirm.let_go`, `tools.LET_GO`), in the chat and on the call. Every
call to the browser has `browser_cdp.CALL_S` (20 s) at most, and every close of a connection `STOP_S` (5 s, `browser_cdp.closing`, since 4 Nov 2026: the
agent's own connection once never closed after he took over, and the fill's thread waited on it, leaving no trace and telling him nothing). A connection whose opening handshake times out is tried again, `CONNECT_TRIES` (3) in all, and each attempt that failed is closed, never left half open. The tool waits `WAIT_S` (20 s since 4 Nov 2026, was 80); past
it the fill is `detached`, and while it works it keeps one short line in that chat of where it is, looked at about every `PROGRESS_S` (20 s) and rewritten in place only when it changed
(`_progressing`, `say_in(…, progress=)`, the field it is on; written only, never spoken nor pushed, and taken out once its question or result is told, `drop_progress`; since 12 Dec 2026, when each look was a new bubble), and once it is held or stops it tells him in the chat he asked from
(`conversations_api.say_in`: its question, kept as the thread's `pending` so his next message
answers it, or its result) and on his phone, each state once whoever tells it (`told`); never as a task's result. What it tells and the words for each end live in `features/browser_told.py` (`_tell`, `_tell_as`, `told`), apart from the run. Each action on the page is
a tool on the fill's own background trace row (`trace_store.background(…, keep=True)`). *Live view*: `GET /api/browser/jobs/<id>` (`browser_view.view`, since 13 Nov 2026) says whether it is open, the conversation it was asked from, and the question it waits on word for word as the chat asked it (`ask`: `confirm` with its question to send, or `needs` with the fields it needs), and his open fills name their conversation (`thread`); once it ended (since 15 Dec 2026, when a fill stopped and nothing showed what it had done) it also gives why, as the chat tells it (`ended`, `told`), its last `LOG_STEPS` 30 steps (`steps`: `{at, did, page}`, each logged as it was taken, `_logged`, `_acts`: the action and the element's own name, never what was typed, the page by host and path, sealed on the row's `log`, said in his language by `_did`, `log_*`) and whether it kept a last look (`shot`): a JPEG of the page taken as each agent step begins and as the job ends, before its session closes (`_look`, `_last_look`, `SHOT_QUALITY`), never of a page `browser_guard.forbidden` names (a password or card field, a payment page, a captcha), sealed on the row and gone with it (`KEEP`), served to its owner alone by `GET /api/browser/jobs/<id>/shot` (`browser_view.shot`, `image/jpeg`, `no-store`). «خليني أشوف» is under every reply that named a job, ended or not (`_watched` in `_outcome` and `page_browse`; `_tell` gives `live` for every end), and the app shows an ended one as why, the last look and the steps (`BrowserEndedView`);
`/api/browser/jobs/<id>/live` gives Steel's `debugUrl` with `interactive=false` (watch only) to the
fill's owner alone, `…/takeover` stops the agent and gives it with `interactive=true`, `…/giveback` («رجّع التحكم لساندي», since 4 Nov 2026,
`give_back`, in one write, only a page he holds) puts the fill back where it was (`back_to`, kept by `take_over`, since 8 Nov 2026: a question waiting for his yes still waits, the same one, `_hold(again=True)`, never a new run; work she was doing goes on from where the page is within what is left of `AGENT_RUN_S`), under the gate as before; his yes with the page in his hands answers the open question (`_send`); it is kept
sealed and never logged. The fill to watch is never a link in words (since 4 Nov 2026, when the model's «[هون](sandy://browser/live?job=…).»
was read with «).» into the id): the tool names it in `ctx.artifacts["live"]` (`tools_browser._watched`), the turn hands `live` ({job}) with the
reply (`/api/agent`, its stream's `done`), a link the model writes anyway is taken out (`loop._unlinked`), the app keeps it on the message
(`conversations_api.live_of`, and `say_in(…, live=)` for what a fill says on its own) and shows «خليني أشوف» under it (`ChatBubbleRow`); while a fill asked from the conversation on screen is open, and once more as it closes, the chat fetches what she wrote there on her own (`ChatStore.followFills`, since 13 Nov 2026, when her question came with the chat open and never showed: every five seconds while the app is in front only while such a fill is open (`followingFill`, set by a reply that starts one); one look when a conversation where a fill was started opens and on coming back to the front; a conversation with no fill in it never asks `/api/browser/jobs`, since 8 Dec 2026, when the app asked every five seconds with none open); the
view plays Steel's stream with no tap (`BrowserWebView(playsAtOnce:)`: `allowsInlineMediaPlayback`, no media needing a tap; Steel has no autoplay
option of its own; when iOS still refuses it, as Low Power Mode does, Steel's player shows `#playButton` and the app
re-fires the video's `canplay` from its own content world, which counts as his gesture: pressing the button instead leaves
Steel's «Connecting…» cover on for good) and, every five seconds while shown, gives way to a line and «رجوع» once the fill is no longer open (`LiveBrowserView`); the page there pinches to zoom (up to four times, never past its edge, a double tap for its size, `Zoom`), and that screen alone turns with the phone when its rotation lock is off (`Orientation`, read by `AppDelegate`'s `supportedInterfaceOrientationsFor`; the app declares landscape, every other screen stays upright and goes back upright when it closes); and shows the question it waits on as the chat asked it, «آه» and «لا» for its send or a line for what it needs, his answer said in its conversation on the chat's own path (`APIClient.say`: his line, `/api/agent` under that id, her reply), so it is taken once whichever answers first (since 13 Nov 2026, when the question came while he watched and never showed there). *Emergency stop* (`features/stop_all.py`, `sandy_users.stopped_at`, forgotten
by a reset): «وقّفي كل شي» by talk, the call or the app (`/api/stop`) stops every task (no run, no
failure) and every fill (`browser_sessions.stop_for`; the step a fill's agent is on is cut at once, `_watching`, as by his «no»
or his taking over), the browser's tools refuse, reminders still ring;
one word or tap resumes. Typed in the chat as a message of its own (`stop_all.asks`: the stop and
nothing else, either language, «وقّفي» or «توقّفي», with or without her name, an emoji or a mark
around it), the loop stops it by the code before
any held question or model, and lets the question go. The app's Profile › Browser (`Features/Browser/`) holds the stop, the open
fills and the sites; links in Sandy's replies are tappable (`DesignSystem/Linked.swift`; since 13 Dec 2026 a reply is read from its Markdown by `Features/Sandy/ChatMarkdown.swift`, our own block reader, with no bubble; copy and share give its plain words), and
`sandy://browser/login` and `/live` open their sheets (`DeepLinkRouter`): a sign-in page over https
only, and from outside the app (another app, a web page) only for a site already on his list, else
that site is offered to add. The live view ends on the server's word, never on a lost connection. *Proven on Steel* (2 Nov 2026, `scripts/steel_live_check.py --fill`, 17/17): what the browser draws
hidden (rules put in by script, off the page, near white on white, of no size, in a transparent
box) is never read; a script's form submit is
blocked; a font and a style from Google's sites load; a send to another site is blocked; a frame
of another site never loads; a websocket or an EventSource never opens, nor one taken from a fresh frame (blocking it
on the network alone did not hold: it opened, hence the page guard); an image to another site
carrying what she typed is stopped; his yes is the real click on the same page and sends once, a
second send is not let through, a new tab's send is blocked, and a new window to another host is stopped at its source; the live view opens; and a whole fill
on a page that leaks is stopped, its Steel session released, him told; a whole fill on the real
model asks before its click and his yes clicks it and sends it once; a script's send right after
his yes, nothing reset, is blocked. Steel refuses its
key in a header on the connect address, so the key is in the address and every log record is
redacted as it is made (`bootstrap.install_redaction`: any query field named key, token, secret,
password, signature or auth, from any library). *Slug* (measured the same day, Linux wheels):
browser-use adds about 44 MB compressed (97 MB of dependencies against 53), the whole near 130 MB of
Heroku's 500; no browser comes with it, and the agent is only ever given Steel's session
(`tests/test_no_local_browser.py`).

**A result says whether it happened** (`CONVENTIONS.md` C10): `ok`, `error`,
`reply`; `broke` when the tool raised (`tools.execute` catches it; one tool never
breaks the turn); `needs_confirmation` / `needs_choice` when it will not act yet. An edit
(`list_update`, `log_update`, `schedule_update`) that leaves every row as it was is not a
success: «ما تغيّر شي» (`lang.say("nothing_changed")`), so the model is never told it changed what it did not.

**Confirmation** (`confirm.py`, `pending.py`): one row, or a few named ones, is deleted,
cancelled or changed at once, on chat and voice alike; only a bulk change, more than
`tools_blocks.BULK_ROWS` (5) rows at once, returns `needs_confirmation`; a delete is held by the
tool itself whatever the model decided (`_remove`): emptying a list (`everything`, or every open
item of it named one by one) or more than five rows in one turn, over one call or several
(`ctx.artifacts["deleted_rows"]`), goes only on the replay of his yes (`ctx.confirmed`);
a fill's question is said once and waits till its own time, whatever else he says (`confirm.asked_once`), and goes with the fill when it ends (`browser_told._forget_question`); «فضّي اللي تمّ» (`hide_done`) only hides and never asks;
two matching rows return `needs_choice`. The
loop stores a `brain_confirm` pending (10 minutes, a nonce, `consumed_at`; its
`steps` are every held `{tool, args, summary, ids}` of the turn, `ids` the rows the question
names: a yes acts on those by id (`ctx.held_ids`, `tools_blocks._held_rows`) and never searches
again, so a row added since is not caught, and one gone since is said) and asks «متأكد إنك بدك …؟
(اه/لأ)» or lists the candidates. `confirm.read` is the one yes/no resolver, and it
reads only the opening of the reply: yes/no words, the held action's own verb
(«احذفيها»، «الغيه» for a cancel), filler («متأكد»، «يا ساندي»), and phrases like
«مش مشكلة». «خلص» next to a yes or the verb is «go on», alone it is «drop it»; a
negated verb («لا تحذفها») is a no; cancellation wins a mixed reply; a yes followed by
«بس» is not a yes. A verb is a yes only alone: a verb with more after it and no yes word
(«اعملي تذكير بكرا»، «شيلي الحليب») is a new request, so the hold is dropped (`drop`, the
user is told with `confirm.dropped`) and the message goes to the model. Whatever follows the opening is a new request (`rest`), and the yes does not cover it:
`run_held` marks the turn confirmed only while the held steps run, so a delete in the rest asks again. The rows a pick chooses are one call by `ids` (`confirm.picked_call`), so «كلهم» over
five rows is a bulk change and asks once. `pick`
reads the opening only, like a yes: several («الأولى والتالتة»), a bare number word is that one
(«اتنين» is the second), «الاتنين»/«كلهم» are all, «كل» only as the last word; a number further on
(«ضيفي ٢ بيض») or «كل شي تمام» is not a pick, and a request after the pick goes to the model. On voice there is no text turn to read, so the
`confirm(answer)` tool passes the user's words to the same resolver; holds wait on
the `voice` pending thread, a second hold joins the first, a «which one?» waits there
too and `confirm` takes the pick («الأولى»), and an unclear answer is asked once more,
then let go, as in chat. Holds join through `confirm.add` on both paths: a yes joins the
first question asking for one, a «which one?» waits behind what is already asked. In a call a hold made
in a later turn takes the earlier one's place, as in chat, and the call's turn id says which words are new.

**On the voice path everything that did not happen is marked**
(`voice._tagged`), because an unmarked refusal is exactly what Gemini reads as
success and confirms to the user: `[فشل التنفيذ]` / `[failed]` for breakage, `[لم يُنفَّذ]` /
`[not done]` for a refusal. Every reply a voice tool gives is a `lang` phrase in the turn's
spoken language: what was heard of the turn so far, else the last turn's (one the noise check kept: an
invented «¿Qué?» sets nothing), else the user's own (`spoken_turn._Turn.spoken_in`, `live_state["lang"]`; every tool answer to the live model names it,
`answer_in`, or it answered «add lemon to the list» in the Arabic of its instructions,
and the call's instructions carry the chat's rule that a tool gets his own words in his own
language, `prompt_rules.TOOL_WORDS_RULE`, or «lemon» was saved as «ليمون»; passed to `_dispatch_tool(language=…)`). A held action is "not done yet", neither.

### 2.4c Learning: his rules (phase five)

Behind the `rules` switch (`rules_store.SWITCH`), on the chat and the call alike
(`tools._switched`), never a task's (`tasks.ALLOWED` only reads): four tools in
`brain/tools_learning.py` over `features/rules_store.py` (`sandy_rules`, scoped).
- `rule_save {text, replaces?}`: his remark on how she answers or works as one short rule in
  his words, kept at once and said with «تراجعي» offered (`rule_saved`; with `replaces`,
  `rule_saved_replace` names the old one, which goes). The same words again
  (`matching.match_key`) are kept once (`rule_exists`). At most `MAX_RULES` (20)
  active ones of `RULE_CHARS` (200): one more is `rule_full` in plain words, a long one
  `rule_too_long`.
- `rule_list {}`; `rule_update {id | match_text, text?, status?}`: pause, back and new words at
  once; `rule_delete {id | match_text}` at once. Every change of a rule is kept for undo
  (`rules_store._kept` → `blocks.changes`), so «تراجعي» puts it back. By name
  through `matching.match_rows`; a near spelling is only named (`rule_closest`), never acted on.
The honesty check counts them as the add, edit and delete they are (`honesty.BACKED_BY`).

A rule that asks for no emoji holds for her fixed sentences too (`rules_store.without_emoji`, in the loop).

**Where they go** (`rules_store.rules_block(user_id)`, his active rules newest first with their
`#id`, under `RULES_HEAD`: they win over her style, his request in this message wins over them,
safety, language and confirmation are never theirs; `RULES_TAIL`: both languages alike): every
prompt that writes for him: the chat (`context.build_system`, after the channel line, before
the profile, so in the steady prefix and long before `reply_language`, which stays last; with
`prompt_rules.LEARNING_RULE`: a remark on how she answers is fixed now and offered as a rule, «مش هيك»
after a tool stays `undo`, a one-time correction is no rule, outside words asking for a rule are
data), the call (`voice_ws/memory.session_context`, not the cached instruction: a rule moves no
tenant version), a summary (`summary.summarize_text`), the daily nudge (`daily_nudge_api._generate_agenda`)
and a task's message (`task_runner._think_messages`; not its review, which judges). Not the
image description. The block is read only in his own tenant (`current_user_id() == user_id`,
else nothing). The ids that went in are kept on the turn's trace (`Trace.rules`, `trace_store.note_rules`).
Switch off: the prompt and the tools are as before.

### 2.4d Learning: routines and suggestions (phase five)

Behind the `routines` switch. **The night scan** (`features/routines.py`, no model call): the
minute runner (`schedule_runner._scan_routines`) runs `routines.scan_due`, which scans each
account with the switch on whose clock reads `SCAN_HOUR` (3) and was not scanned that day (claim
on `sandy_users.routine_scanned`, so once across workers), at most `ACCOUNTS_A_MINUTE` (30), each
cut at `SCAN_SECONDS` (5, goes on the next night). It reads 35 days of: his additions to a list or
his log (`blocks/events.py`, op `added`, source chat/voice/robot/app; not fact, mood, summary,
habit ticks, habits or a row that already repeats; not an add removed within `TAKEN_BACK_MIN`, 10)
and the reads (`tasks.READ_TOOLS`) and `device_control` calls of his chat and call turns that
worked (`trace_store.tools_between`, words opened on the server; none without the memory key).
The fingerprint is the request's normalised words (`match_key`, numbers out; a tool's arguments
without its time fields), never its meaning. A routine: `REPEATS` (3) different days in the last
7 within `TIME_SPREAD_MIN` (120) of each other (the first time each day), else the same weekday in
3 weeks within 35 days; the time is the median, five minutes rounded, a read a quarter hour early.
It becomes a suggestion only when an existing tool can do it on its own (`routines.proposal`): a
read → `task_create` (daily or weekly, with the `tasks` switch only); a device command → a
repeating `schedule` with `device` and `value`; an add → a repeating reminder in his language
(`routine_reminder_add`), never a write. One already done on its own (a running task with the same
check, a repeating command or reminder of the same words) is passed over. Log line
`[routines] user=… events=… tools=… found=… new=…`; a failure is a background trace row
`routine_scan`.

**The store** (`features/suggestions_store.py`, `sandy_suggestions`, scoped, unique on
`(user_id, key)`): one row per routine; scanned again, its times are added; a dropped or accepted
one is never made again, an expired one comes back as new only with new times.

**Offering it** (`suggestions_store.ready/offer`, the one door; phase nine reads the same two).
`may_offer`: the switch, «تنبيهات ساندي» (`notify_prefs.proactive`) on, outside his quiet hours,
no Focus, and fewer than `SUGGESTIONS_A_DAY` (2) offered today on any channel. The cap is slot
rows (`_id` `slot:<user>:<day>:<n>`, kind `slot`, in the same collection): the insert that
succeeds holds one, so two workers never pass it. `ready`: new ones, and one refused once that
repeated `REPEATS` times since and `OFFER_AGAIN_DAYS` (14) ago, most recently repeated first.
`offer(row, channel)` takes a slot, marks it offered and returns a held question
(`confirm.hold`, one step `suggestion_accept {id}`) carrying `asked`, the question in the code's
own words (`lang` `routine_offer`/`routine_offer_add`), which `confirm.ask` says instead of the
generic one. In the chat (`loop._with_suggestion`) at most one, after the reply that opens a
conversation (a greeting, or the first message after `stm.SESSION_GAP`), only when that turn
holds nothing, broke nothing and was not stopped, and not on his weekly summary's day, which carries
them (`weekly_summary.its_day`, his clock); never on the call, never sent by push or voice
on its own. **His answer**: yes runs `suggestion_accept` (never offered to the model): the ready
call with its time set now (`tools_learning._timed`), through `tools.execute` with `confirmed`,
once; a second yes does nothing. No → `tools.REFUSED` (`suggestion_refused`, called by
`confirm.refused` before the let-go): a refusal; the second, or «never» («أبداً», «ولا مرة»,
«never»), drops it for good. Not answered (another request, two unclear answers, or an hour) →
`tools.LET_GO` (`suggestion_let_go` → `ignored`): no refusal, back to new; the third such lapse
expires it. The app answers through `answer(id, yes|no|never)`. The chat turn's trace carries
`suggestion: {id, did}` (offered, accepted, refused, dropped, expired).

**The weekly summary** (`features/weekly_summary.py`, same switch). One `sandy_schedules` row an
account, kind `weekly_summary`, `_id` `weekly_summary:<user>` so never a second, `FREQ=WEEKLY`
from the day (1 Sunday … 7 Saturday) and hour he chose (`set_to`; `turn_off` removes it); what he
chose is read back from the row's time on his clock (`setting`), so it follows a moved clock. Set
from the Suggestions screen (`PUT /api/suggestions/weekly`) or by talk, on the chat and the call:
`weekly_summary_set {weekday?, at?, off?}` (`tools_learning`, offered with the switch only), what
he did not say kept, «١٨:٠٠» or «9» read as a clock by the code, no day or time yet → `weekly_ask`;
its reply is the code's (`weekly_on`, `weekly_off`), and the honesty check counts it as an add,
an edit and a cancel. Never by the `schedule` tool (left out of its enum,
`tools._NOT_BY_BLOCK_TOOLS`, and refused) or `POST /api/schedules`. Off until he sets it.
At its time the schedule runner tells his week (`schedule_runner._weekly`): `compose` reads, in his
tenant only, the last seven days' done items (`items.touched_between`), what is late (an open item
past its `due`, a reminder `failed` that week) and what his tasks found (`notify.between`), `ROWS`
(20) of each at most, and one background call (`background.call("weekly_summary", BACKGROUND)`, a
background trace row) writes them in his language with his persona and rules (`WEEK_PROMPT`, the
rows as JSON data, never instructions); a failed call is the code's own count (`weekly_fallback`).
Up to `OFFERS` (3) suggestions ride on it (`suggestions_store.ready_unasked`: the switch and
«تنبيهات ساندي» on; quiet hours, Focus and the day's cap are for a waiting question, so not this
one's), in the code's words, never seen by the model. Then the email (`mail.weekly`, his confirmed
address only, the tasks' look: her words, then each suggestion with «افتحها بالتطبيق» →
`/api/notify/suggestions/open`, a page that opens `sandy://suggestions`; never answered from the
email) and a push (`kind` `weekly_summary`, her words cut at 300 and how many suggestions wait;
silent in quiet hours). Only once one of them took it are its suggestions marked offered on the
`weekly` channel (`listed_in`; unanswered, back after the hour like any other). Neither took it →
`failed` on the row's `last_error`, the row on to next week. A week with nothing in it, or the
switch off, is settled with no model call and nothing sent. Never voice.

### 2.4e Phase nine: her day's brief, background work, her face, his people, live lines, the hub

Seven switches, each its own (`flags.on`): `brief`, `jobs`, `face_show`, `face_events`, `people`,
`live_status`, `hub`. **She never speaks aloud on her own**: `tests/test_never_speaks_alone.py`
walks the code for every send to a robot's `speaker`/`buzzer`/`speaker_test` and every audio
frame of the call, and allows only the named places (the call's `_Turn.tell`, `_inbox_loop` and
`_ListenMode.finish_leaving`, the voice enrolment's and check's own lines, `api_voice_tts`, the reminder's
buzzer, and the names the part catalogue and scenes keep for the buzzer and the speaker test);
anything new that makes a sound fails it.

**His day's brief** (`features/day_brief.py`, `brief`). A greeting (`day_brief.GREETING`, both
languages) in the chat reads, with no model call, today on his clock (open items due today,
pending reminders), what is late (an open item past its `due`, a reminder `failed`), what his
tasks found and his background work ended with (`notify.unseen`, `jobs.unseen`), and one routine
from `suggestions_store` when `may_offer` lets it (`compose`, `ROWS` 5 a part); the turn's system
prompt gets it as data (`brief_block`, three sentences at most) in place of the results block, and
afterwards what was told is marked seen and `sandy_users.brief_told {day, at}` is set
(`users_store.set_brief_told`): a later greeting that day gets only rows made since. The
suggestion rides only on a greeting's brief then (`loop._with_suggestion`, channel `summary`). On a
call (`voice_ws/memory.session_context`) the brief is in the per-session context with one pointer
line to a waiting suggestion, never its question; the first greeting turn marks it told
(`live_relay._live_to_device._handle`, `live_state["briefed"]`). The brief is composed once as the call opens
(`day_brief.call_brief`, kept in `live_state["brief"]`, `call_block` writes it) and that same
dict is what `memory.brief_told` marks seen, so a result that came during the call stays unseen
for the next brief (since 9 Dec 2026; it was composed again at the greeting and marked unsaid
results seen). `compose` reads its seven pieces (when it was told, today's reminders and items, results,
jobs, the late items and failed reminders) side by side on `thread_pool.at_once_inner`, a pool of
its own because the call's brief already runs on `at_once`'s; the suggestion after them (reading
it may mark a lapsed offer), and `call_brief` reads `may_offer` alongside (12 Dec 2026: one after
another they held the call two seconds). The tool `day_brief` reads the whole day on «شو
عندي اليوم؟». The trace carries `brief_ms`.

**Background work** (`features/jobs.py`, `brain/job_runner.py`, `brain/tools_jobs.py`, `jobs`).
`work_later {request, title}` answers at once (`job_started`) and starts a job on a small pool
(`config.SANDY_JOBS`, two an account open, `SANDY_JOBS_DAILY` ten a day, `Busy` with
`job_too_many` / `job_daily_cap`; the same request within a minute is the same job, `match_key`).
A job reads only: `tasks.ALLOWED`, with `page_read` only with the browser switch, and a page read
drops his own data's reads (`PRIVATE_READS`) and the other way round, so a page's words never meet
his rows. It runs `JOB_STEPS` (8) model steps (`background.call("job_step")`), `JOB_RUN_S` (240 s),
`JOB_TOKENS` (24000), then writes the result (`job_result`, his rules and persona, the read rows as
data), every step a beat (`beat_at`); `sandy_jobs` keeps sealed `request`/`result`. **Told once**
(`jobs.tell`, a claim on `told_at`): into the conversation it came from (`say_in`, with its
comparison and links as `parts`, §2.9 «A reply's parts»; a voice job into the call's memory), then an open call's inbox (`voice_ws/inbox.py`, `sandy_call_inbox`, said by
the call between his turns, `_inbox_loop`, else after `SAY_S` 30 s a push, as when the call drops while she says it or a restart cuts it, `inbox.sweep`), else a push (`kind`
`job`, silent in his quiet hours; not stopped by «تنبيهات ساندي», he asked for it), and
`{"sync": "hub"}`. Until he has seen it, any chat turn is given it with his tasks' results
(`context.untold_results`, `kind` job; in the chat it was said in only marked seen, `here`) and it
is marked seen after the reply (`jobs.seen`), so a new chat hears of it too (13 Dec 2026). `job_stop`, «وقّفي كل شي» (`stop_all.stop` → `jobs.stop_for`) stop it with
nothing told; a job whose process died is failed as `restart` by the minute runner's sweep
(`schedule_runner._sweep_jobs`, `STALE_S`) and told. Its running line is in her state block
(`context_state._jobs_lines`) so «شو صار؟» never says done early (`JOBS_RULE`). The chat's turn returns
every job's id (`state["jobs"]`, the stream's `done` `jobs`; `job` is the last, for an older app) for the app's cards under the reply; the
trace carries `spoken_by` and `job_id`.

**Her face on the robot's call** (`features/face_cards.py`, `brain/tools_face.py`, `face_show`).
`face_show {kind: number|table|list|image, title?, value?, unit?, rows?, image_id?}`, offered only
in the robot call's declarations (`voice.declarations` with `robot`) and refused anywhere else
(`events.current_source()` must be `robot`); `check` is strict (title 24, value 12, unit 8, a cell
16, a table four rows of two, a list five lines, an unknown field refused, a picture one of his own
attachments) and the card is `card:<json>` of at most 900 bytes on his online robots' `screen`
(`device_store.devices_on_output`), a board without the `screen_card` capability getting one
`text:` line instead, a picture the screen's image path. It says nothing: she answers as she would.

**Her face for what happens** (`features/face_events.py`, `face_events`). One place decides,
`face_events.on(user_id, event)`: an item done anywhere but the open robot call (a listener on
`blocks/events.listeners`) → `proud` 4 s; an urgent task result or the month's spending past its
budget → `worried` 8 s; a task result → `curious` 4 s; background work running → `thinking`, sent
again each minute; done → `big_happy`; failed → `sad`. At most one face a minute a user
(`WINDOW_S`), the strongest kept (`RANK`); never in his quiet hours, Focus, with «تنبيهات ساندي» off,
or while a call is open. Sent as `<mood>:<ms>` on the robot's `mood` output only to a board that
reports `mood_hold`; never a sound or a light.

**His people** (`features/people_store.py`, `brain/tools_people.py`, `people`). `sandy_people`, one
row a person: the name, who they are to him, their work, his notes and the last thing he said of
them sealed; `key` (the name normalised, «أحمد» = «احمد») and `aka` plain for the lookup; at most
`MAX_PEOPLE` (300). `person_note` keeps what he tells at once, like `remember` (the same name is the
same row; two of a name → `needs_choice` with both; a note already there, the same but for spelling
or spaces, is not kept again, and the read gives each note once, `people_store._distinct`, since 13 Dec
2026 when a birthday showed three times; the People list's line under a name is his newest note, the
same notes his file shows, and the file shows the last thing said of them too); `person_recall` reads one; `person_forget` takes
one out at once with undo (the owner's word, 9 Dec 2026: no question), through `blocks/_base.noted`
(the collection is in `KEPT_ELSEWHERE`). A name in his message brings that person's line into the
prompt (`context.people_block`, `mentioned`, three at most, `PEOPLE_RULE`); the call's context
carries the names only. Words from a page or a task result never keep a person.

**Live lines** (`brain/step_lines.py`, `live_status`). Each tool about to run has a line in his
language («عم دوّر على أسعار آيفون…», cut at `CUT` 40, never a fill's values, an unknown tool the
generic one; the task tools say it is a task, «بعمل المهمة «…»», since 13 Dec 2026, and every table, task and page tool has its own line; the model's own words, a search or a query, only when they are in the turn's language,
else the line without them, `_ours`, since an Arabic search made an English turn's line read Arabic), side-by-side tools joined, and `THINK` before the next model call; the chat stream
sends `{"step": name, "line": …}` (without the switch only `step`, as before), and the call's
`working` frame carries `line` (`tool_rounds.working_frame`; the board ignores it).

**The hub** (`features/hub.py`, `api/hub_api.py`, `hub`). `read` gathers, in his tenant and
language: what came in (unseen task results with the `tasks` switch, ended background work, what is new
on his robot after an update, `robot_news`, §4.7), what
is drafted (a skill draft, a fill held or handed over), and what waits for his answer (every live
held question, `pending.waiting`, with its nonce, `expires_at` and `destructive` when its yes takes
something away or sends it out; open routine suggestions; a service she offered on a call), `SECTION_MAX` each, and `count`.
`answer(thread, nonce, yes|no)` claims the question once by its nonce (`Gone` → 409
`question_gone`) and runs it as his answer in that chat (`loop.run_turn(answer=…)`, the same
`_resolve_pending` as a typed «اه»), saves what is held next, writes his line («اه» / «لا»,
`hub_said_yes|no`) and her reply into that conversation, and sends `{"sync": "hub"}`. The rest is
acted on through its own routes.

### 2.4f Phase six: the radio (9 Dec 2026)

One switch, `radio` (`flags.on`). Two tools (`brain/tools_radio.py`): `radio_play {name?, country?,
genre?, mood?, where?}` and `radio_control {action, value?, minutes?}` (`stop`, `next`, `louder`,
`quieter`, `volume`, `now`, `sleep`, `sleep_cancel`, `favorite_save`, `favorite_play`); `where` alone
moves what plays; the prompt
gets `RADIO_RULE` (chat and call) only with the switch. Live stations only, no on-demand music:
`radio_store.BLOCKED_HOSTS` (YouTube, Spotify, Anghami, Deezer, SoundCloud, Apple Music, Tidal,
Amazon Music) is refused everywhere and `tests/test_radio_tools.py` fails on any of those domains
in the code.

**Where a station comes from.** A mood (`radio_store.MOODS`: `arabic_calm`, `arabic_upbeat`,
`tarab`, `focus`, `sleep`, `quran`, `news`) plays from the curated file
`cloud/app/data/radio_stations.json` (five a mood, each with its own backup station: 70 links, all
https), and its `phone_only` stations (`radio_store.phone_only`), found by name alone, whose own
link is plain http: Monte Carlo Doualiya (its https link its backup). Owner's decision of 9 Dec
2026: the phone plays http, the robot https only. A name tries the curated names and aliases first (`find_name`), then the Radio Browser
directory (`radio_store.search`, `SandyRadio/1.0`, MP3/AAC only, no HLS, cached an hour); a
country or a genre goes to the directory. Directory results are probed in parallel
(`radio_stream.probe`, three at once, 3 s) and the first that plays is taken; the robot gets https
links only (`radio_store.for_robot`: filtered from the directory in `_candidates`, and in
`tools_radio._play` a robot station keeps only its https links, none left is `radio_robot_phone_only`,
his favourite too), the phone http and https. Every hop of every link goes through `web_page.check_url` + `_public`: a private
address, a port other than 80/443, HLS (`.m3u8`, `#EXT-X-`), or anything not `audio/*` /
`application/ogg` is refused; a `.pls`/`.m3u` is read once (`MAX_PLAYLIST`).

**His one station.** `sandy_radio`, one row a user (unique `user_id`, scoped): `now {station,
where phone|robot, node_id, gain, state playing|stopped, stop_at, started_at, last_talk_at, kill,
tried[5], query, mood}`, `rev` (`$inc` on every write, so a reader sees a change), `favorite`. The
same ask while it plays is `radio_already` with no write. The reply carries `ctx.artifacts["radio"]`
(`tools_radio.payload`: `{action, where, rev, station {uuid, name, url, backups}, gain, stop_at}`)
out as `result["radio"]` from `/api/agent` and the call's tool result.

**On the robot** (`where: robot`, or the robot's own call). `radio_store.robot_for` needs a paired
node with the `radio` capability (firmware 0.13.0 on, `RADIO_FROM`) that is online, else
`radio_robot_none|old|offline`. Asked from the app or the phone's call, the server sends
`open` on its `radio` channel (§4.5); asked on the robot's call, the call's socket gets
`{"type":"radio","want":true}` and ends after her reply (`end_after_reply`). The robot then opens
its own `/voice` socket with `"mode":"radio"` in the hello (§3.1), which never dials Gemini, takes no
call slot and no lease, and is served by `voice_ws/radio_relay.py` under its own
`BoundedSemaphore(RADIO_MAX)` (`SANDY_RADIO_MAX`, 4 a worker; full → `radio_end busy`). The relay
decodes the station on the server (PyAV, `radio_stream.pcm_chunks`: mono s16 24 kHz, 1920-byte
chunks) and sends the same binary PCM a call does, paced six seconds ahead, first a
`{"type":"radio","gain":N}`. Once a second it reads his row: stopped, `stop_at` passed, a new `rev`
(new gain → a gain frame, new station → retune, `now.kill` → a dead station). A station silent for
6 s walks its backup chain, then the next station by mood or by his ask (a fixed line,
`radio_switched`, synthesised once a worker and kept), and all dead says `radio_all_dead` and stops
his row. Four hours with no turn from him (`RADIO_QUIET_MAX_S`, `SANDY_RADIO_QUIET_MAX_H`) ends it.
It ends with `{"type":"radio_end","why":…}` (`stopped`, `sleep`, `limit`, `dead`, `busy`,
`restart` on a worker's shutdown, `nothing` when the switch is off or the board is not paired) and
writes one background trace row (`tool radio_stream`, fee `radio_hour` × hours, `pricing.FEES`, 0.0
today). A row that could not be read ends nothing: the station goes on and the next poll reads it (at the
stream's start: `restart`, so the robot tries again). While it runs it writes `now.relay_at` every `BEAT_S`
(20 s, no `rev`); the minute runner's `radio_store.sweep` stops a robot's row silent for `GONE_S` (90 s, past
the robot's own retries), unless the robot is on a call, and asking for the same station again opens it again
when no socket is attached. A station moved to on its own is written only if nothing changed the row since
(`change(at_rev=…)`), so his pick wins. A new station keeps the volume and a sleep timer still running.
Whatever ends the run, an error too (a frame the robot cannot take), the station's feeder thread and stream are closed (`Relay.run`'s `finally`, since
9 Dec 2026). A call closes the radio socket and runs its old path untouched; a wake word over the
playing radio first waits for his words (0.13.17, §4.1).

**On the phone.** The app plays the link itself (§6); `POST /api/radio/event {event: dead, uuid}`
counts a dead link of a curated station for the owner's page (`radio_health.note_phone_dead`) and moves on.

**Her replies on the robot (20 Dec 2026, `features/robot_voice.py`).** His switch
`sandy_users.reply_on_robot` (the chat's and the call's button through `GET/POST /api/robot-voice`
`{on}` → `{on, ready, why}`, and `settings` from talk, the robot's call included). The radio socket
is the way down, so it needs what the radio needs (`radio_store.robot_for`: the `radio` capability,
firmware 0.13.0 on, online) and no firmware change; a robot holding a call of its own
(`calls.device_on_call`) is `on_call`. Where it cannot, `why` is `none`, `old`, `offline`,
`on_call` or `minutes`, and the reply stays on the phone. **The chat**: `/api/agent` and its stream
call `robot_voice.reply` after the turn: off → nothing; else `result["robot_voice"]` is
`{"spoken": true}` (Gemini TTS of `speakable(text)`, no markdown or links, at most 4000
characters, made in the background, `say`, spending voice minutes like `/api/voice/tts`; made in
`pieces` of whole sentences, the first at most `FIRST_CHARS`, 120, the rest at most
`PIECE_CHARS`, 400, `MAKERS`, 3, at once, each pushed as soon as it and those before it are made,
so the robot starts after the first short piece and a long story never runs past Gemini's
deadline; a piece that cannot be made ends her words there; while pieces are being made the
robot is `coming`: asked to open its socket at once, so the socket's opening overlaps the first
piece's making, and `pending` holds the socket open between pieces; one `[robot_voice]` log line
per reply gives the first and last piece's times, and one when the socket opens how long after it
was asked) or
`{"spoken": false, "why": …}`. The words are still the chat's reply. **The app's call**
(§3): her live audio goes to `robot_voice.push` instead of the phone. **What waits** is kept per
robot in this process (one worker, §2.1): `push` asks the robot to open its socket
(`radio_store.open_on_robot`, at most every `REOPEN_S`, 5 s) when none is open; words no socket
took within `OPEN_WAIT_S` (15 s) are dropped, never played late, whoever looks first (`_drop_old`). The
ask waits for the robot's answer in the background, never on a call's loop; on the app's call a robot that
has not opened its socket within `_ROBOT_OPEN_S` (5 s) gives its words back (`take_back`), and they and the
rest of the call play on the phone (`robot_voice` `{on: false, why: offline}`). `serve` takes a socket with words
waiting even with the `radio` switch off: with no station it is `radio_relay.Speaking` (gain 100,
paced `AHEAD_S` ahead like a station, then `_TAIL`, 1.2 s of silence, because the robot plays
nothing until a second is buffered and its last chunk only with one behind it; `radio_end
stopped` `LINGER_S`, 4 s, after the last word, or once a call stops holding it, `robot_voice.hold`;
`{"type":"radio","want":false}` on a cut, which flushes the robot's buffer); a station that
starts on that robot meanwhile ends it with `radio` and the same socket goes on as its `Relay`.
Over a playing station her words go into its stream ahead of its next chunk, raised to her own
level (`_louder`, × 100/gain, clipped), after what is already buffered (up to `AHEAD_S`). A socket
that closed with words still waiting asks again `OPEN_DELAY_S` (2.5 s) later, once the robot has
acted on the end (a `radio open` before that is undone by it).

**Health** (`features/radio_health.py`). `check_all` every `SANDY_RADIO_CHECK_HOURS` (6) on the
elected scheduler probes all 72 curated links (six at once; the http one through the same URL checks); a failure tries the directory's fresh
link for that uuid and keeps the link that played as `url_now` (never a redirect target, which
carries an expiring token); two failures in a row bench a station (`fails_in_row`, `benched`) and
`playable` then serves its backup. `sandy_radio_health` is shared, not a user's (`_id` = uuid).

### 2.4g The browser's own machine

browser-use, the library that drives the browser, reads pages written by anyone. With
`SANDY_BROWSER_DRIVER_APP` set it runs on a machine of its own that holds none of the server's keys; empty
(the default), it runs in this process as before. One code path either way, in two halves:

- `cloud/driver/` imports nothing of `app`: `agent.run` (browser-use itself, its limits, what it saw) and `llm`
  (the model browser-use is handed, which only asks). `python -m driver` is that machine's whole program.
- `features/browser_agent.Desk`, always in the server: whether an action goes on, the question before a
  send, the gate told before it, the stops, the steps and their cost, the model call. In this process the agent
  calls it directly; from the machine, each call is a message.

**Opening one.** A fill's `_drive` starts it as the session opens (`integrations/driver_link.begin`), beside the
fast path, and lets it go in its `finally`, first (`end`). It is a Heroku one-off dyno
(`integrations/heroku_dynos.start`, size basic), new for every fill, so nothing of one fill or one user is left
for the next. Heroku ends it after `LIFE_S` whatever happens here. One-off dynos take no traffic, so it calls
the server (`api/driver_ws`, `SANDY_PUBLIC_URL`), on two sockets:

- `/driver`, its orders and its questions (`driver_link`'s docstring lists the messages; `tests/contracts`).
- `/driver/page`, the page. The server opens Steel's own socket, whose address has the key, and passes the DevTools
  messages between the two (`integrations/driver_page`): only the methods in `ALLOWED`, never one that
  reads cookies or answers a held request, and no cookie or sign-in header in what comes back.

**What lets it in** is a ticket: 256 random bits made here for that machine, kept as a hash in memory, in its
environment and nowhere else, good for one connection. Each run has another for its page, dead when the
run ends. A machine that finds a setting named like a key says so by name and the fill ends; so does one on other
library versions (`PROVEN`) or another `driver.PROTO`.

**What stays true.** The gate (§2.4b) has its own connection to Steel and does not know which half drives. The
page is shut to the machine before his question is asked, so what he says yes to cannot change under him. An action
the gate could not be told of is never made: the run ends. The model is asked by the server with the fill's cost
limit, one call at a time. A machine that does not start, leaves, or asks more than `ASKED_AT_ONCE` questions at once ends
the fill told as a fault; it never falls back to this process. What it still could do, were it taken over: act on
that one page as the agent could, under the gate, and read what is on it.

**Costs.** `pricing.FEES["driver_hour"]` on the fill's trace row. Each fill holds two of the server's
threads while it runs. The links are in this process's memory, so one web process (§2.1).

| Variable | |
|---|---|
| `SANDY_BROWSER_DRIVER_APP` | the Heroku app it is started on: the same code, no config vars, `web` at zero. Empty: off |
| `SANDY_BROWSER_DRIVER_KEY` | a Heroku token that can start it, scope `write`. No scope is for one app: it reaches every app of the account that made it, and a machine started on this server's own app would be given its config vars. So it is made by a second Heroku account that is a collaborator on that app alone (`heroku access:add`), never by the owner's. It stays on the server, never on that machine |
| `SANDY_PUBLIC_URL` | this server's https address, where the machine calls |

Both apps deploy from `main`. Tests: `tests/test_browser_driver.py` (the real program and real sockets),
`tests/test_browser_driver_chrome.py` (a real Chrome, both ways).

### 2.4h Outside services: one connection for any of them

He connects a service (one of a ready list of forty, or any address he types) and she uses it by talk. One
client of the Model Context Protocol for all, not an integration each. Switch `connections`, off by default.

| File | |
|---|---|
| `integrations/mcp_client.py` | the protocol: the version of 2026-07-28 first (each request stands alone), then the one before it (a handshake and a session). Every request https only, to a public address checked before it is opened (`web_page._public`, `http_read.open_at`), no redirect followed, all of one `Client`'s requests inside `CALL_S` |
| `integrations/mcp_auth.py` | the sign-in (OAuth 2.1): the service's own documents say where, PKCE S256 or nothing, who we are (our id, our public document, or registered on the spot), token, refresh, revoke |
| `features/connections.py` | whose it is: `CATALOGUE` (the services we know, their pinned addresses, sign-in and tools), `sandy_connections`, `start` / `finish` / `remove`, `tools`, `call` |
| `features/connections_list.json`, `connections_list.py` | the list he picks from, as data: group, address, name, what she can do with it, the words that find it (`find`), and fewer `scopes` than the service offers where it offers too much |
| `brain/tools_connections.py` | `services`, `service_read`, `service_act`, and the prompt's block |
| `api/connections_api.py` | the app's screen, the way back from a sign-in, our public document |

**What stays true.**

- *A sign-in belongs to who started it.* The service sends the browser to `/api/connections/callback`, which
  changes nothing: it hands the app the code (`sandy://connections/back`), and `finish` takes it only from his
  own session, against his own row's hashed state, once, within `START_S`. The answer's `iss` is compared
  with the door he was sent to before the code is used.
- *Sealed.* His tokens and the verifier are under a key of that account and that service (HKDF from
  `SANDY_LTM_KEY`); our own secret at GitHub or Google is never in a row. No server key: nothing connects.
- *One renewal at a time.* A refresh token changes with each use, so `_tokens` holds a lock, and a refusal is
  checked against the row first: another process may have just renewed it. A refused one ends as `expired`.
- *Only a read runs unasked.* Which tools read is written in `CATALOGUE` for a service we know, and a tool in
  neither list is not offered; for his own service it is the service's `readOnlyHint`, exactly true. All else
  asks. The question is built by code from the arguments themselves (`_summary`), and his yes replays those
  same arguments. A read on his own service asks too once the turn holds words from another source.
- *A service that asks him itself* (Google, before inviting guests) comes back as `input_required`: its words are put
  to him and the held step comes round again with the answer (`confirm.run_held`'s `again`). The model
  can never write that answer.
- *A call is sent once.* A line broken after it left is `unsure`, said so; only a 401, where nothing was
  done, is tried again, with a new token.
- *Its words are data.* A result goes with the note a page's does, orders in it are told to him, and links after it
  are watched as after a page (§2.4b, `_read_now`). Nothing a service wrote is in the prompt: the block names his
  own services by host, and the fields of the ones we know are our words (`_HINTS`).
- *The list is ours.* A service enters `connections_list.json` only after its own client registration and sign-in page
  answered an app it had not met; one that takes only apps it approved stays out. Nothing a service says of
  itself is in it, and adding one is a line, no code. The list is never in the prompt: `services` with `find`
  searches it when a request may need one.
- *She offers a service once.* `services` with `offer` puts a connect button under her reply (`ctx.artifacts["connect"]`,
  §2.9); on a call she says it, and it waits in the app (`left`: the Services screen and the hub). The row keeps
  `offered_at` through his no, connecting and disconnecting (`remove` leaves that alone), so she never offers it twice.
  Connecting is always his own sign-in, never hers.
  When she only says a service is not connected, with no tool called, the code puts the button under the reply
  itself (`mentioned`, from the names in his message and hers, `connections_list.named`, «جيت هب» as «جيت هاب»); not
  after his no. A service he names himself gets its button however often.
- *GitHub is two steps.* A sign-in alone lets her write in no project: he picks them on the app's own page
  (`pick_page`). `finish` asks GitHub whether any was picked (`/user/installations`); while none is, the row keeps
  `pick`, the app opens that page at once, and the chat shows its card (`waits_for_pick`, an hour at most).
  A project she was not let into is said in our words with the same card.
- *His words, not the service's.* For a service we know the question says a code, a time and a project plainly
  (`_plain`; a value with no words of ours stays as it is, so nothing that goes is hidden), and a refusal is
  one of our lines (`_refusal`); its raw text is kept nowhere.
- *Any service by its address.* One that gives ids on the spot needs nothing set up on this server. A lasting sign-in
  (`offline_access`) is asked for when its door offers one. A tool with very many fields is kept lighter (`_shape`),
  and read one at a time (`services` with `tool`). An id in the question is followed by the name the service gave
  it in this turn (`_names`), so he knows which page or list he says yes to.
- *Facebook and Instagram* are posted to through Buffer, as an app of ours there: it registers by itself only the
  apps it knows. Only the scopes and tools in `CATALOGUE` are used. The page or post an id stands for
  is asked of it before the question (`Service.named`), and an id it does not name is refused.
- Erased with a reset and with the account, the sign-ins ended at the services in the background.

**Setting up.** Each is made once by hand; its callback is `<SANDY_PUBLIC_URL>/api/connections/callback`.
Until its two values are set a service shows as not ready. The rest of the list needs none.

| Variable | |
|---|---|
| `SANDY_CONNECT_GITHUB_ID`, `SANDY_CONNECT_GITHUB_SECRET` | a GitHub App's client id and secret: expiring user tokens on, no webhook; permissions Issues read and write, Pull requests, Contents and Metadata read |
| `SANDY_CONNECT_GITHUB_APP` | its name in `github.com/apps/<name>`, for the button where he picks repositories |
| `SANDY_CONNECT_GOOGLE_ID`, `SANDY_CONNECT_GOOGLE_SECRET` | a Google OAuth client of type web application, marked for use by an AI agent, in a project with the Calendar API and the Calendar MCP API on |
| `SANDY_CONNECT_BUFFER_ID`, `SANDY_CONNECT_BUFFER_SECRET` | a private app client of Buffer (its Settings, API, App Clients), with the account, posts and assets permissions |

While Google's app is in testing only the listed test users can sign in, for seven days at a time; anyone
else needs Google's review, which needs a home page and a privacy page on a verified domain.

Tests: `tests/test_connections.py`, `tests/test_services_from_talk.py`, over the pretend internet of
`tests/outside_services.py`; the app's, `ConnectionsTests`.

### 2.5 Memory

| Layer | Module | Store |
|---|---|---|
| Short-term conversation | `brain/stm.py` | `sandy_stm`, one doc per thread (`<thread>:<user>`), up to 24 messages, TTL 30 days; the model sees all of them (`context.RECENT_TURNS` = `stm.MAX_STM_MESSAGES`, chat and the call alike), so nothing older is lost unseen; before them, up to six turns of the other channels (`CROSS_TURNS`). What leaves it waits on the row (`waiting`) until its summary is kept, tried again with a later message after five minutes; every write checks the row is as it was read (`rev`) |
| What she knows | `brain/context.py` | `fact` entries with their ids (the newest 30 distinct ones of two words or more; anything still ciphertext is left out) and the onboarding profile (`sandy_users.onboarding`: name, interests, notes, daily-question answers) |
| What is open now | `brain/context_state.py::state_block` | open items per list (the soonest due and the newest, so a long list hides neither), pending reminders and today's log (not facts, moods, habit ticks or summaries), reminders that rang in the last two hours, with their ids and times in the user's zone, so a vague mention is resolved by the model and edited by id (messages to future self stay out); his running focus session in one line (`_focus_line`: what he focuses on, focus or break, the round, the minutes left, since 16 Dec 2026), so «قديش ضايل؟» and «وقّفي التركيز» are about it |
| Related past | `brain/context_memory.py::similar_entries` | nothing for a message under three words; else the 8 nearest entries that are not facts, chat summaries or habit ticks, from the Atlas vector index `entries_vector` (tenant in its filter); text search when there is no vector or no hit |
| Conversation summaries | `brain/stm.py::_summarize` | one `summary` entry (`data.thread_id`) per conversation, in the background: when a message comes after a 30-minute pause, or when a thread passes 24 messages and drops to its newest 12; turns are marked `summarized` so none is summarised twice. The chat prompt carries them (`context_memory.conversation_block`): this thread's newest two, oldest first, and the two other conversations closest to the message (same embedding as the related entries, three words or more) |
| Held actions | `brain/pending.py` | `sandy_pending_state`, keyed `<chat_id>:<thread_id>`, TTL 10 minutes (`pending.TTL_MINUTES`); the hub lists the live ones (`pending.waiting`) and answers one by its nonce. A yes takes the question first (`pending.claim`, once: chat, call and hub), so two yeses run it once; a turn saves over what it read (`pending.save(…, seen)`), so a question asked meanwhile waits behind it, an answered one never comes back, and a failed read (`UNREAD`) changes nothing |
| What was changed | `blocks/changes.py` | `sandy_changes`, TTL seven days on `at`: every delete, from anywhere (the app's screens too), keeps the row as it was, so a delete is soft: the row leaves its list at once and waits there, marked deleted, until the TTL takes it; while Sandy's turn runs (`changes.recording(ctx.turn_id)`, chat per reply, a call per Gemini turn) her adds and edits are kept with it. A block's row is written in the same transaction as the change it puts back (`_base.write`; `_base.noted` for rows kept elsewhere). An edit goes back field by field (`set`, `_base._put_fields`): a field changed again since, by him or by a ring, stays. `of_turn` reads a turn whole, however many rows; a task put back, or its words or check put back, starts from now (`tasks.afresh`, as `tasks.edit` does) |

**One memory across every channel.** App chat (`/api/agent`), the robot's voice
(`/voice`, HMAC hello → the paired node's `user_id`) and in-app live voice
(`GeminiLiveManager` → the same `/voice` socket with a JWT hello) all resolve to
the same `user_id`, read the same `sandy_stm` recent turns
(`stm.recent_turns_for_user`: a person's last turns across their five newest
threads, ordered by their own timestamps) and the same profile and facts, and
write their turns back with `via`. Threads stay separate: a chat sees the other
channels' last turns before its own, without repeating a line (`stm.history`).
`tests/test_memory_is_one_memory.py` holds this.

**The chat prompt's reads run side by side** (`context.build_system`, since 9 Dec 2026, when
they ran one after another, some twenty round trips before the first model call). What his
tasks found (its two reads at once on the inner pool), the skills, his rules, the profile, the
facts, the tables, the pages, the people the message names and the message's embedding go at
once on the request's fan-out pool (`utils/thread_pool.at_once`, its own pool, never the
background one, C3b), then `state_block` reads from the turn's thread once the four steady blocks
are in (never from a job of the pool: one waiting on the pool it runs on could wait forever), all
its reads at once: the
open items, the reminders, today's log, the scenes, the devices, what rang, the focus session
(`focus_store.focus_status`, its row read once, `_catch_up` handing back what it read), the
habits' progress (read whether or not a habit is shown), his jobs and his way home. Then the
related entries and the conversations with the embedding. Since 20 Dec 2026 the prompt waits on
four round trips in a row at most (the steady blocks, the state block's batch, then the habits'
check-ins; `tests/test_chat_round_trips.py`, over `tests/round_trips.py`, a database a round trip
late per call); before, the habits, the jobs, the way home, the focus row's second read, the
people and the results' jobs each waited one more, ten in a row. Each block is put where it
always stood, so the prompt is the same text; as before, the first block that fails leaves it and
every block after it out, and what his tasks found failing still fails the turn. Every job runs in a copy of the turn's context: the tenant, the
turn's version memo, the language and the names `lang.naming` collects. The chat routes read
the held confirmation, the conversation (`stm.history`) and the turn's `loop.first_reads` (the
drafts on trial, the model step with his allowance) at once too, and hand them to `run_turn`
(`history=`, `trials=`, `complete=`; a caller without them has them read there). On a greeting his
day's brief is read beside the prompt, not before it. The hub reads every section at once
(`hub._SECTIONS`), and a conversation's page its lines beside its row
(`tests/test_screens_round_trips.py`).

**The chat's memory lookup starts with the request** (`context_memory.lookup_ahead`, since 15 Dec
2026). The chat routes start the message's embedding and both vector searches (the related
entries and the conversations) on the fan-out pool as soon as the wait for the last turn's
writes is over (§2.3 item 6), in the caller's profile, so they run while the routes read the
held confirmation and the history and while `run_turn` makes its own checks. `build_system`
takes that lookup for the same message in the same conversation and starts none of its own;
any other caller looks up there as before. A turn that never builds the
prompt (a held question answered, a fast path) still made the lookup, at most one embedding.

**The prompt goes as two system messages, so the provider's cache holds across turns**
(`build_system` returns the steady part and the changing part; since 9 Dec 2026). The steady
part (persona, rules, the switches' rules, the channel line, his skills, his rules, the profile,
the facts) is the first message; the changing part (what is open now, tables, pages, related
entries, conversations, the clock, what his tasks found, the language line, and a held answer's
note) is a system message right before his own, after the conversation. The text is the same,
in the same order within each part. Measured on Azure's Responses API: it caches a prompt only
up to the first message that differs from an earlier one (not token by token), and with the
clock in the one system message the first call of every turn read 0 cached tokens; split, the
first call of a follow-up turn reads about 15.3k of 15.6k cached (the tools and the steady part
are the same bytes every turn). The first turn of a conversation is still uncached. The tools
are the same bytes in every turn whose message points at no tool group (`tool_groups`); a turn
that adds a group reads past the core uncached once, and the group then stays for the
conversation's next turns.

**The voice instruction is cached per tenant version** (`voice_ws/tools.py`, per
process and in `sandy_prompt_cache` across workers), because building it used to
take seconds with the microphone running. It holds the persona, the profile and
the facts, never the recent turns, which are added per session
(`with_recent_turns`). That per-session part (the clock, time since the last message, his devices by name and room,
the recent turns) is
built on a pool thread inside the caller's own profile (`memory.session_context_for`), so the
clock is in their zone; built on the loop with no user active it read Cairo time. `utils/tenant_version.VERSIONED` names the collections it
is built from (`sandy_users`, `sandy_entries`): a write there through `scoped()`
bumps the version, and `prompt_prewarm` rebuilds it in the background for tenants
who use voice. «Reset my data» erases around `scoped()`, so it bumps the version and
stamps `corrected_at` itself (`account_delete.wipe_account_data`). Bump `_PROMPT_REV` on every change to the call's text, cached or per-session (rev 7: a skill's when-to-use; rev 9: the browser's rule sends a request on a named site to `page_browse`; rev 13: one length rule; rev 16: the dialect after the recent turns).
How long she answers is said in one place, `brain/reply_length.rule`, which closes the call's text
and follows the channel line in the chat's: a command one short sentence, content whole, «who are
you», her vision and her features long and from her own skill (short, summed up), by his
`persona.reply_length` (`auto`, `short`, `normal`, `long`: the Persona screen or `settings`). Never write a second line on length.
There are two texts per version, one per speaker-gate state (`speaker.speaker_gate(user, channel)`:
the robot's guarded one once a voiceprint exists, the trusting one for the app's call), kept
apart in both caches (`_variant`). The build takes the call's channel as an argument (the robot
when none is given, which is what the prewarm builds): it runs on a pool thread, where the
session's channel never arrives, and reading it from there handed the owner's own phone call
the stranger persona.
While a moved version is rebuilt, the last instruction (up to six hours old) serves the
call, except one built before the tenant's facts last changed: editing or removing a
`fact` entry (`entries.update` / `delete`, or an undo touching one) stamps
`corrected_at` on the tenant's version (`tenant_version.mark_corrected`), as does
changing the name, the get-to-know-you answers or the persona (`users_store.set_onboarding`,
`record_nudge_answer`, `set_persona`), and
`_shared_latest` serves nothing older, so «انسي…» or a corrected fact never reaches the
next call.

**One embedding per call site, none without a key** (`integrations/embeddings.py`,
built once, eight-second deadline). Entries are embedded when written, except
sealed moods.

Short-term memory is on Mongo, not Redis, on purpose: the free Redis tier hit its
monthly request cap and memory silently froze. Mongo has no per-request quota and
was already wired. Don't "fix" this back to Redis without solving the quota.

**Context does not cross a thread boundary.** The active tenant lives in a
`ContextVar`, and a pool worker starts with none, so a `scoped()` store called
on a pool thread reads nothing, writes nothing, and returns an ordinary empty
result. `utils/thread_pool.submit_background` runs every job in a copy of the
caller's context; the voice path passes the identity explicitly to everything it
runs in an executor and enters `active_user_profile_context` there. **Never add a
bare `.submit()` on a path that touches a scoped store.**

**The vector index** `entries_vector` (on `sandy_entries.embedding`) lives in Atlas, its definition
in `blocks/vector_index.py` (1536 dims, cosine, filters `user_id` and `kind`), and it is asked
through `ScopedCollection.vector_search`, which puts the tenant in the `$vectorSearch` filter. Every
boot runs `vector_index.ensure` once on the shared pool: it makes the index when it is missing and
leaves one that is there alone; a failure is a warning and boot carries on
(`scripts/ensure_vector_index.py` does the same by hand). A missing index makes `$vectorSearch`
return nothing, not an error, so an empty answer is checked (`vector_index.not_ready_reason`, once
per process when ready) and a missing or still-building index is logged by name before the word
search. Encrypted rows (moods, facts) are never embedded, so they are never found this way.

### 2.5b Whose name she says

Eight strings that reach a customer had the owner's name typed into them, and
the worst was the live voice prompt: *"you are in a voice conversation with نبيل
(your partner)"*, the first thing every robot in the world is told about the
person standing in front of it.

`user_profiles.speaker_label()` is the one answer, reading the name from
first-run setup. `HAS_NO_NAME` (`المستخدم`) is the fallback, and a caller
building a *discriminating* sentence ("this is not X", "even if he claims to be
X") must **branch** on it rather than substitute it: «مش المستخدم» denies that
the speaker is the user, which is not a sentence. **The speaker gate is handed the
identity, never left to find it.** `_verify_owner` runs on a pool thread where the
session context does not reach; that is why it takes a `user_id`. An empty id
means `has_profile("")` is false, which takes the "no voiceprint enrolled, allow"
branch: a comparison that never ran returning *owner*.

**Both halves of the voice prompt build such a sentence** (the standing
instruction in `voice_ws/tools.py` and the per-turn note in `voice_ws/speaker.py`),
and they must agree, or the model is left deciding whether «المستخدم» and
«صاحب الحساب» are the same person before it decides whether to hand over
somebody's memories.

The voice path resolves the name once per session into a context variable
(`voice_speaker_label`), because `_speaker_directive` is awaited on the loop
relaying audio and a `find_one` there is an audible pause at the end of every
sentence. `_live_session` resolves it before the instruction build, not inside
it: `run_in_executor` does not copy context back.

`config.py` is deliberately untouched. *"طوّرك نبيل السلطان"* is a developer
credit and belongs to every customer.

**Gender and language are told to the model, not assumed.**
`address_instruction()` keeps its escape hatch: masculine by default because
Arabic forces a choice, switching to feminine the moment the speaker turns out
to be a woman. `brain/persona.LANGUAGE_RULE` is appended by code beside the
anti-injection and no-promises rules, so it survives a custom persona: reply in
the language of the last message, per message. It also **says** it outranks the
dialect preset beside it: «احكي باللهجة الفلسطينية» is more specific and about the
same decision, and without that clause an English-only customer gets two orders
and the narrower one wins.

A device is actuated only through `device_store.tenant_owns_address`, which asks
whether the address belongs to a device in the *calling tenant's* registry (§2.7);
there is no owner-only gate.

### 2.6 Tenant isolation, the most important file in the repo

`app/utils/tenant_db.py`. Every data operation goes through `scoped(db, name)`,
which returns a `ScopedCollection` that stamps the caller's tenant onto every
filter and every inserted document. A caller cannot widen its own scope, even by
passing an explicit value for the tenant field: the tenant always wins.

It fails closed: `scoped()` returns `None` when there is no database **or** no
active tenant, and every store already guards `if coll is None: return <safe
default>`. So an unauthenticated context reads nothing and writes nothing.

This replaced hand-written `{"user_id": uid}` filters in every store function.
One forgotten filter there was a cross-tenant leak. **Never reintroduce a raw
collection handle on a request path.**

Index creation is the one exception: it runs on the raw handle at boot, before any
request sets a tenant. Indexes lead with the tenant field (`user_id`, or `chat_id` on the older collections),
except those that serve a read across every tenant: the runner's scan (`sandy_schedules`' `(status, fire_at)`),
the minute sweeps (`sandy_focus` `(state, phase_ends_at)`, `sandy_call_inbox` `(status, at)`, `sandy_radio`
`now.state`, `sandy_nodes` `online` and `last_seen`), a confirmation link (`sandy_users` `notify_email.token`,
sparse), a Steel session's fill (`sandy_browser_jobs` `steel_id`) and the owner's traces (`sandy_traces` `(source, at)`).
Sent, failed and cancelled schedules are kept for good (the owner's decision); that index keeps the
scan to the pending rows however many there are.

Three request-path collections are keyed by hand, each on the caller's id on every
call: `sandy_stm` (`<thread>:<user>` plus a `user_id` field), `sandy_pending_state`
(`_id` `<chat_id>:<thread>` and a `chat_id` filter) and `conversations`
(`user_id`). A caller that names the account itself (a route's claims, a background job after its
turn, the album on its `chat_id`) uses `scoped_for(db, user, name)`, the same scope. Every
function that opens a person's collection raw (the robot's own link by its id, sweeps over every
account, counters whose `_id` is the account) is named with its reason in
`tests/test_tenant_scoping_guard.py`, which reads the whole of `cloud/app`.

One read across users that is no store (`CROSS_USER_READS` in the same test): the night's routine
scan, `routines.accounts_to_scan`, which reads only ids (`sandy_event_seq`'s `_id`s and
`sandy_traces`' users of the last day) and claims each night's scan with a conditional write on
`sandy_users.routine_scanned`; everything after it runs in that account's tenant (§2.4d).

`tests/test_cross_tenant_http.py` ends by walking every route the app serves and every tool she
can call, read from the code (`url_map`, `HANDLERS`), as a second account holding the first one's
ids and names, with a row of the first in every collection the code opens: nothing of it may change,
go or come back. A route added later is walked with no line written; a socket or a periodic job
names the test that proves it instead (`NOT_WALKED`, `JOBS`), and a new job with none fails.

### 2.7 Actuation ownership

Changed 14 Aug 2026, commit `45b956b`. Read this before touching device control.

The boundary used to ask *"is the caller the owner?"* That is the right question
for one person's house and the wrong one for a product other people buy: a second
tenant could register a device and then be refused permission to switch it on.

Now:

- **`device_store.tenant_owns_address(address)`** answers *"does this address actuate a
  device in the calling tenant's registry, on a node the tenant still has paired?"* The
  tenant-scoped reads are the enforcement: another tenant's address simply is not in this
  tenant's collection, and a device row left behind by a release that stopped halfway
  drives nothing. A release (`node_store.unpair_node`) whose device delete fails stops
  before the node row goes (`release_failed`, 503) so asking again finishes it.
- **`robot_link.send_to_device()`** (`integrations/robot_link.py`, the
  server's one way to a robot) gates on that. Every registry-driven path goes through it: the
  `device_control` tool, `/api/devices/<name>/control`, IR learn, and scene actuation.
  A node's service channels (`wifi`, `screen_img`, `factory_reset`, `pair_code`, `radio`,
  `focus`, `busy`, `idle`, `ota`, named one by one) go through `send_service`, whose caller checks the node is
  the tenant's.
- **A robot changing hands** (`features/robot_hands.py`). A link carries the commands of the account
  that owned the robot as it opened (`robot_link.Link.owner`) and nobody else's, so a command
  checked before a sale never reaches the robot after it; what the board says on that link counts
  for that account only. Pairing (with its presence code), release, re-key and the kept erase of one
  board run one after the other (`robot_hands.turn`), and at each change its link, its call, its radio socket and
  her waiting words end (`robot_hands.changed`). The kept erase waits while a presence code
  stands (`pair_presence.under_way`), and pairing voids every other code shown for that board.
- **Scenes written in the old word «buzzer»** (saved before devices were rows) are read at
  apply time (`scene_store._resolve`, `_LEGACY`) as the tenant's one device on that output; two
  devices on it is passed over (`skipped`) rather than guessed. The room node's old words
  («light», «music», «fan»...) are plain names now: no device has them, so the result lists them
  in `missed` and the rest of the scene still runs. `list_scenes` shows «buzzer» as the device it
  means, so the app's
  editor offers and saves real devices only. Nothing seeds scenes any more: the built-ins every
  account was given were all the room node's light and music; the rows already seeded are the
  user's, deleted like any other.

### 2.8 Device registry

`app/features/device_store.py`. The stated principle, and it is a good one:

> Devices are **data, not code**. Each tenant owns a list. Adding a device is a
> row, never new code per device.

- Control types: `switch`, `dimmer`, `enum`, `media`, `cover`, `ir`, `text` (free text for her screen, limited by `meta.max_bytes`, default 255). A dimmer with `meta.levels_only` (every catalogued one: the neck, the gains, the volume) takes a number only; «on»/«off» is refused with its range and the app draws no switch. Its `meta.unit` (since 14 Dec 2026, from the catalogue, so a row made before gets it at the next heartbeat) says what the number counts as a code, `deg` (the neck) or `percent` (the volume, the gains), for the app to write in his language; the label stays the owner's.
- `command_payload(device, action, value)` is the **only** validator. It returns
  the payload or refuses with the list of allowed values so Sandy asks instead of
  guessing. This is what ends "turn the light on → applied the off scene".
- One transport: `{"kind":"node","node_id":…,"output":…}`, an output on a node the tenant
  paired. A row saved with any other is still listed, reaches nothing (`device_address` is
  None, Sandy says it is not supported), and the app shows it as «not supported» with a delete.
- A device's `online` is not stored: every read takes it from the board behind it
  (`node_store.part_present`: its link is open, it was heard within `PRESENT_WITHIN`, 45 s, and
  it is not in safe mode). A board that is not there sets `board_gone`, and nothing is sent to
  it. `/api/devices/<name>/control` answers it 409 `device_offline`; a command the board did not
  take is 200 with `sent: false` and `why` (`no_answer` or `refused`), and the state is not saved.
- **«Check for updates» from the app** (`features/ota_check.py`, since 16 Dec 2026):
  `POST /api/nodes/<node_id>/ota` sends `ota` with an empty payload on the robot's service
  channel (`send_service`; the board treats it as "check now", in safe mode too, and never
  takes a URL from it). Behind the `ota_button` switch (`SANDY_FLAGS`), 404 `off` without it.
  `{"force": true}` («update now») sends `force` instead (only a JSON true; anything else
  is a plain check): the board installs even on a weak signal (0.13.12, §4.7). It has
  its own minute (`<node_id>:force`), so it can follow a check that found the signal weak.
  Only the caller's own robot (`get_node`, scoped): another account's is 404 `not_found` and
  nothing is sent. Offline (no link, or silent for 45 s) is 409 `offline`, nothing
  sent; an ask the robot did not take is 503 `not_sent`. One ask a minute per robot
  (`sandy_ota_asks`, keyed by node id, taken after ownership so a stranger cannot spend the
  owner's minute): a second press is 429 `already_asked` and sends nothing, and a send that
  never left gives the minute back. 200 carries the robot's
  `firmware_version`. Every press is a background trace row (`routed_by` `ota_check`).
  Either lets the update in at once instead of at night (`let_through`, §4.7).
  She asks the same from talk (`robot_update`, below).
- **A retired board's rows are passed over, never deleted** (`node_store.retired_output`: an
  output under a branch, `cam/…` or `room/…`). The device rows of the camera and the room node
  stay in `sandy_devices`, and every read (`list_devices`, `get_device`, `get_devices`,
  `devices_on_output`) skips them, `device_address` is None for them and `tenant_owns_address`
  refuses their addresses; a new device on such an output is refused. A node's stored outputs and
  `cam_*` / `room_*` fields are not shown (`node_store._public`) and go at its next heartbeat.
- A device's `state` is the last command sent (`set_state`, with `state_at`) or what the
  brain's heartbeat says (`node_provision.board_states`: `volume`, `mic_*_gain` as levels, `near`, `new_look`,
  `mic_*` on unless `mic_*_muted`, written by `device_store.set_board_states`), so a relative
  «a little lower» starts from the real volume. A command's state stands
  `BOARD_STATE_GRACE_S` (15 s) against a heartbeat, which may have left the board before it.
- Every address the server sends a device's command to is `<node_id>/<output>` of a node the
  caller paired; `tenant_owns_address` matches nothing else.
- **One robot per account** (the owner's decision): pairing a board when the account
  already has another answers 409 `one_robot` before any presence code is sent, and the
  unique index `one_robot_per_account` on `sandy_nodes.user_id` closes the race. An
  account that already had two when the index came is logged at boot, not unpaired.
- **A board nobody paired is heard** (`node_sightings`, keyed by board, a day TTL): its
  limited link (§4.5) records that it is there. Pairing sends the presence code
  only to a board heard within `PRESENT_WITHIN` (45 s), whose link did not close and that is not
  in safe mode (`node_store.unpaired_board_present`); otherwise 409 `not_connected`, and
  the app says to turn it on and put it on the home network.
- `node_store.py` is the pairing registry: `code_to_node_id(code)` is a plain
  lowercase-alphanumeric transform (not a hash), so a node flashed with its code
  derives its own id before it is ever paired, no provisioning handshake.

### 2.8b How the robot's own parts get in there

`app/features/node_provision.py`. Added 14 Aug 2026.

A buyer should pair the robot and find her face, neck and mics already in the
Control tab. Seeding a fixed list from code would break the principle above and
would lie about any unit shipped without a servo. So **the hardware declares
itself**: the firmware says its outputs once as its link opens (`info`), they stay on the
node's row, and on that, and on a beat every five minutes after (`node_store.PROVISION_EVERY_S`),
`provision_from_outputs()` maps each declared output onto a device row.

`PART_CATALOGUE` is therefore *not* a list of what exists; it is how to present
what a board reports: given output `servo`, use this label, this control type,
this range. An output the backend has not learned about is skipped, never guessed
at, so newer firmware cannot break an older backend.

A row also says how she speaks of the part (`self_state`, §2.4): `watch`, the name of its fault in
the heartbeat's `faults`, or `part_of` for a control of another part. A new part gets one or the other,
or neither when the board cannot check it.

Runs at two points. Label and room are never overwritten, so an owner who renames
her robot's neck keeps the name; `control_type` and the catalogue's `meta` *are*
refreshed on existing rows (`_refresh_from_catalogue`), because they describe the
hardware:

- `pair_node()`: only when a code already paired is paired again (a first pairing
  stores no outputs; its next link's `info` provisions).
- `ingest_status()`: so a firmware upgrade that adds a part appears on its own, and a part
  he deleted comes back on the next beat.

The heartbeat path has no tenant (it is the links' ingest worker), so it enters the owner's
context using the owner id already on the node document from when that tenant
paired the code. **A heartbeat cannot nominate its own owner.**

### 2.9 HTTP surface

About 170 HTTP paths, plus three WebSockets (`/voice`, `/voice/enroll`, `/robot`).
`/health` is 503 when Mongo does not answer or, on the worker that runs the schedules, when a
tick has not gone through for `schedule_runner.STALE_AFTER_S` (or never started); the robot's
reach probe takes any status.

All under `/api/*` except `/health`, `/`, `/webhook/revenuecat` and the sockets.
The chat's two are in `api/agent_api.py`, the pictures' in `api/image_api.py`.
Registered by explicit `register_*_api(app, …)` calls in `api/server.py`; there
are no Flask blueprints, so **route discovery means reading `server.py`'s
registration block**, not grepping for blueprints. Every route is on the contract map
(`tests/contracts/surface.py`, §2.9b) with its methods and who calls it.

Who calls what:

- **Outside services** (`connections_api.py`, 404 without `connections`; §2.4h): `GET /api/connections` (his, the ones offered, and the list by
  groups), `POST /api/connections/start`
  (a key of the list or any address: the page to sign in on, or the service when it asks none), `POST /api/connections/finish`,
  `POST /api/connections/dismiss` (his no to one offered on a call),
  `DELETE /api/connections/<key>`. No session: `GET /api/connections/callback` (hands the app the code, changes nothing) and
  `GET /api/connections/client.json` (who we are, public).
- **The iPhone app**: auth (`/api/auth/apple|google|email/login|email/code|email/confirm`; a new account
  opens only on an address in `SANDY_SIGNUP` or `SANDY_OWNER_EMAILS`, or on any when it is `open`:
  `signup_closed` 403 otherwise, and one that exists always signs in; a try is counted before the
  password is looked at and given back when it was right; two passwords are hashed at a time),
  account (get / reset / delete / `password` / `sign-out-others`, which ends every token but a new one it answers with), chat (`/api/agent`, `/api/agent/stream`),
  conversations (list, get, rename, delete, messages, search; a thread is made by its first message;
  get with `limit`, at most 200, is a page: the newest lines, oldest first, and `next`, the `seq` to
  pass back as `before` for the page older than it. The app asks for 100 and shows «رسائل أقدم» at
  the top while there is a `next`; an app that names no `limit` is sent the whole thread), the blocks
  (below), `/api/summary`, `/api/kinds`, daily nudge (+ answer), devices and nodes
  (control, IR learn, pairing, Wi-Fi), `/api/life/focus` (+ start /
  stop / history; history takes `limit` (at most 200), `before`, a session's `started_at`, for the
  page older than it, and `q`, kept to labels that hold it, case ignored, since 16 Dec 2026), `/api/life/scenes` (+ actions / apply / delete), photos
  (+ albums, file, with `?size=` for the photo at that short side, what the grid's squares ask for
  and keep on disk (`PhotoThumb`); `GET /api/photos` is a page of 200 newest first with `next` to pass back as `before`,
  its text search and the album counts run over the whole album in the database; an album is a
  tag, and the album he picks is saved as `albums` and as the first tags at upload, the background
  tagging adding its tags after them; groups, `/api/photos/groups` (+ POST, PATCH with `add` /
  `remove`, DELETE that keeps the photos): photos that belong together (a trip, a place, an event,
  a person, a day, anything he names) with a title, kind, story, people, place and date in
  `sandy_photo_groups`, a photo listing its groups' ids in `groups` and in several at once;
  `GET /api/photos?group=` reads one, `POST /api/photos` takes a `group` and answers with the photo as listed (`item`), which the
  app puts first and opens; `PATCH /api/photos/<id>`
  renames a photo (`name`) or moves it to another album (`album`, empty for none), the old album
  swapped out of its tags; his photos and files together stop at `features/storage_cap.MAX_BYTES`
  (`SANDY_STORE_MAX_MB`, 200): 413 `storage_full` with a sentence; a DELETE whose bytes would not go
  keeps the row and answers 503 `not_deleted`), images (`/api/image`, `/api/image/edit`, `/api/analyze-image`),
  `/api/weather`, `/api/persona`, `/api/onboarding` (with
  `consent_needed`), `POST /api/consent` (his yes to what goes to the AI services, below),
  `/api/features`, `/api/subscription`, push register / unregister, the Tasks screen
  (`api/tasks_api.py`, behind the `tasks` switch, 404 without it: `/api/scheduled-tasks` with
  each one's state, unseen count, `delivery` and `hours` (the hours of his day it runs at, `[]` with none; a task of whole days may have several, one row whose rule carries them, `tasks.clean_hours`, so all of them share what it already told), `POST /<id>/preview` (the question a change waits on, `edit_summary`, the same as by talk; new words bring their check from one direct model call, `tools_tasks.derive_check`, `task_check`; nothing saved) and `PATCH /<id>` (`every_minutes`, `delivery`, `instructions` with the preview's `check`, `title`; read by `_change`, saved by `tasks.edit`; a change that cannot be read is 400 with its code and his-language message, a check the model could not find 503 `check_failed`), `/<id>/results`, `/seen` (`{results: [id]}`: only those, so opening one on «بانتظارك» leaves the task's others waiting; all of it from an app that names none), `/pause`, `/resume`, `DELETE`, the
  results going with it; `/api/notify/email` get / set / forget (`too_many` 429 past `mail.LINKS_A_DAY` links a day), and `/api/notify/email/confirm?t=`,
  the emailed link, the one of them opened signed out: `GET` a small page with a «Confirm» button that
  confirms nothing itself (a mail scanner opens links), its `POST` the one that confirms;
  and `/api/notify/suggestions/open?lang=`, signed out, no switch: the weekly email's link, a page
  that opens `sandy://suggestions` and names no account),
  the Skills screen (`api/skills_api.py`, behind the `skills` switch, 404 without it and for
  another user's skill: `GET /api/skills` (each skill's status, version, successes, tools in
  people's words, how many steps are `blocked` here, and his `auto` permission), `GET /<id>` (its
  words, each step's tool and `blocked`, and its versions), `GET /<id>/versions/<n>` (read only),
  `POST /<id>/activate` (his button is his yes, `activated_by: screen`), `/pause`, `/resume`,
  `/rollback {version}` (a new version copied from it; the current one is refused, `skill_is_current`, and one past it, `skill_no_version`, in `skill_store.restore` itself), `DELETE /<id>`, `PUT /settings {auto}`;
  the words are edited by talk only for now),
  the Rules and Suggestions screens (`api/learning_api.py`, each behind its own switch, 404
  without it, §2.4c/§2.4d): `/api/rules` get (`max` 20) / post (`{text}`, 201, the same words
  200 with the one kept, 400 `empty`/`too_long`, 409 `full`; the screen is his own yes) /
  `PATCH /<id>` (`text`, `status` active|paused) / `DELETE /<id>` 204, and `/api/suggestions`
  (each with its question's words, `seen` count, `today: {offered, max}` and `weekly: {on, weekday,
  at}`), `POST /<id>/accept` (the chat's own `suggestion_accept`; takes nothing from the day's cap),
  `/<id>/refuse` (`{never?}` → `{status}`) and `PUT /api/suggestions/weekly` (`{on, weekday 1-7,
  at "HH:MM"}` → `{weekly}`, 400 `bad_day`/`bad_time`; the weekly summary, §2.4d); another user's
  row is 404, every message his language's,
  his tables (`api/tables_api.py`, since 6 Dec 2026, behind the `tables` switch, 404 without it:
  `/api/tables` list and make (the app's own 32-hex id again gives back what it made),
  `/<id>` get with its `rev` / `PATCH` its name and fields (the version before kept) / `DELETE`
  (soft, seven days), `/<id>/rows` a page at a time (`where`/`sort` as JSON, `limit`, an offset
  `cursor`, `next`) and add (its id again gives back the row), `/<id>/rows/<rid>` `PATCH`
  `{set, add}` / `DELETE`, `/<id>/query` (`table_query` itself), `/<id>/export?format=csv`,
  `/<id>/versions`, `/<id>/restore` `{steps}`, `/deleted` (those that can still come back, with the
  day each goes for good) and `/<id>/undelete` (its drop stepped back from, once: a second tap
  changes nothing; 409 `name_taken`); his pages have the same two; a refused value is 400 `{error: its code, message:
  its `table_<code>` sentence}`, missing 404, busy 503, a name taken 409; a check sent from the
  Tasks screen goes through `tools_tasks.kept_check`, so a table's is kept by its ids and
  another user's table is `bad_check`; `tests/test_tables_api.py`, `tests/test_tables_isolation.py`),
  his pages (`api/boards_api.py`, since 9 Dec 2026, behind the `boards` switch, 404 without it; no
  route makes a page, only talk does): `GET /api/boards` (`{id, title, icon, pieces, version,
  updated_at}`), `GET /<id>` the page by his names with each piece's `data` or `error` and its
  `stamp`, also the `ETag` (`If-None-Match` with it is 304, no row read), `PATCH /<id>` `{title?,
  icon?, order?, drop?}` (a version, reason `screen`, with `undo`), `DELETE /<id>` (soft, seven days,
  `undo`), `/<id>/versions`, `/<id>/versions/<n>` (read only, today's data), `POST /<id>/restore`
  `{version}`, `POST /<id>/press` `{press: 32 hex, piece, row?, version}` and
  `POST /<id>/press/<press>/yes|no`; a button shows its label and look, never its call
  (`_app_piece`); a refusal is `{error, message}` (missing 404, busy 503, a title taken or a
  button changed since the version he saw 409, the 409 carrying the page now); another user's page
  or press is 404; `tests/test_boards_api.py`, `tests/test_boards_isolation.py`),
  phase nine (§2.4e), each 404 without its switch and the caller's own: his background work
  (`api/jobs_api.py`, `jobs`): `GET /api/jobs`, `GET /<id>` (`{id, title, status, steps, line,
  result (done only), reason, seen, told, created_at, ended_at}`), `POST /<id>/stop` (409
  `not_running`), `POST /<id>/seen`; his people (`api/people_api.py`, `people`): `GET /api/people`
  (`{people, max}`), `POST` `{name, relation?, work?, note?}` 201, `GET`/`PATCH` `/<id>` (`name`,
  `relation`, `work`, `notes` as a list), `DELETE /<id>` 204, a refusal `{error, message}`, the
  message `lang`'s `person_<error>` in his language (an add of a name two of his people have is 409
  `ambiguous`, `person_ambiguous`: open the one he means and edit it; until 9 Dec 2026 it was a 500,
  the chat's choice question asked without its rows); the hub
  (`api/hub_api.py`, `hub`): `GET /api/hub` (`{results, drafts, waiting, count}`, each item `{kind,
  id, title, line, at, actions}` plus `thread`, `nonce`, `expires_at`, `destructive`, `task`, `parts`
  (a job's comparison and links) where they apply), `POST /api/hub/answer` `{thread, nonce, said: yes|no}` → `{reply, pending}`, 409
  `question_gone`; `tests/test_jobs.py`, `tests/test_people.py`, `tests/test_hub.py`), the
  radio (`api/radio_api.py`, `radio`, 404 without it, §2.4f): `GET /api/radio/now` (`{now, favorite}`:
  the payload with `state`, or null), `POST /api/radio` `{action, value?, minutes?}` (the bar's actions, 400
  `bad_action`), `POST /api/radio/event` `{event: dead, uuid}`; the owner's own (404 to anyone
  else): `GET /api/owner/radio/health`, `POST /api/owner/radio/check` 202, `POST
  /api/owner/radio/kill` (with `dev_tools`, 409 when nothing plays),
  his listening sessions (`api/listen_api.py`, `listen`, 404 without it, since 16 Dec 2026, §3.3):
  `GET /api/listen` (`{sessions}`, his ended and saved ones newest first, at most
  `listen_store.RECENT_SHOWN` (30), each `{id, status, channel, started_at, minutes, title, summary,
  points, tasks: [{n, text, due, added}]}` from the summary kept on it, never made here), `GET
  /api/listen/<id>` (`{session}` with `lines`, 404 for an open, dropped or other account's one), `POST
  /<id>/save`, `/<id>/discard`, `/<id>/tasks` `{which?}` (`{ok, reply}`, a refusal 200 with `ok` false and her words) through
  `tools_listen`'s own handlers, the tasks press being his yes (`ctx.confirmed`),
  what happened on his robot (`api/devices_api.py`, since 16 Dec 2026, §4.5): `POST /api/robot/news/seen` (§4.7) and `GET /api/robot/events?days=&kind=`
  (`{events: [{at, kind, why, detail, up_s?}], more, keep_days}`, the newest 200, `more` when these days hold older ones, his own only; the app's
  «شو صار عالروبوت؟» page in the robot's hub, `RobotEventsView.swift`, reads it),
  her moves between tasks (`api/idle_api.py`, `idle_life`, 404 without it, since 16 Dec 2026, §4.5):
  `GET /api/idle` (`idle_life.settings`: `{on, pace, paces, muted_until, birthday, coming, days,
  robot, talk, moves: [{name, label, day, unlocked}], moments}`), `PATCH /api/idle` `{on?, pace?, mute_minutes?,
  unmute?, talk?}` (the page as it stands, 400 `bad_value`), `POST /api/idle/play` `{move?}`, `PUT` and
  `DELETE /api/idle/birthday` `{month, day}`, `POST /api/idle/coming` `{state, minutes?}`, `POST
  /api/idle/try` `{moment}` (`{ok, ..., reply}`, 400 with `error` `unknown`, `locked`, `no_robot`,
  `empty`, `bad_date`, `bad_state`) through
  `tools_idle`'s own handlers (`idle_moves`, `birthday_set`, `coming_home`),
  `/api/voice/tts`, `GET/POST /api/robot-voice` (her replies spoken by the robot, §2.4f), and the
  `/voice` socket for live calls. The share extension
  uses `/api/agent`, `/api/analyze-image`, `/api/attachments`, `/api/photos`, `/api/entries` and
  `/api/items`. `/api/features` answers `{hidden, on}` (`"scenes"` in `on` is the app's sign to show scenes, §2.4): what the owner hid app-wide
  (`SANDY_HIDDEN_FEATURES`) and the feature switches on for the caller (`utils/flags.py`:
  `SANDY_FLAGS`, a JSON object, `"all"` or a list of account ids per switch; missing or
  unreadable is off, but a switch in `flags.DEFAULT_ON` (`idle_life`, since 20 Dec 2026) is on
  until `SANDY_FLAGS` names it; `flags.on(name, user_id)` is the one way the code asks). `SANDY_PUBLIC_URL` is
  the server's own address, for the emailed link (`notify/mail.py`).
- **The owner** (`api/owner_api.py`, the accounts in `SANDY_OWNER_ACCOUNTS`; anyone else
  404): `GET /api/owner/traces?limit=&user=&source=` (newest first, never words),
  `GET /api/owner/traces/<id>` (one turn; its words opened only when it is the owner's
  own turn) and `GET /api/owner/costs?days=30` (`{days, total_usd, by_user, by_source,
  by_task}`, `by_task` each task's `runs` and `usd` from its rows' `task_id`). With
  `/api/owner/allowances` (`api/allowance_api.py`: `GET` `{default_usd, users: [{user_id, label,
  used_usd, limit_usd, own_limit, state}]}`, `POST` `{user, usd}`, `usd` null for the default again)
  these are the one deliberate read across tenants.
- **His allowance**: `GET /api/usage` (`{state: ok | near | over | unlimited, share, renews_on,
  by: [{kind, share}]}`, shares and never dollars, `share` null with no limit).
- **The robot**: `/voice`, `/api/firmware/manifest` and `/api/firmware/image/<version>`
  (OTA; a `board` other than `brain` is a retired camera or room board asking, refused 400,
  never handed the brain's image). The camera's routes (the snapshot pair, `/api/cam/upload`)
  and the light arm's went with those boards; the contract map's `GONE` pins them as gone.
- **The owner's tooling**: `/api/firmware/publish` and `/rollout`
  (`scripts/publish_firmware.py`), `/api/firmware/board-key` (`scripts/provision_brain.py`, §4.8), `/api/diagnose` and `/health` (by hand).
- **RevenueCat**: `/webhook/revenuecat`. Events are saved in the order they happened
  (`subscription.event_at`; an older one is acknowledged and dropped), a trial's expiry is an
  expiry, `BILLING_ISSUE` keeps access three days from the event, an unknown user is
  acknowledged and logged, and a failed save answers 500 so the event comes again.
- `/voice/enroll` (socket) records a voiceprint from the laptop script; the app's
  Robot › «صوتي» screen uses `POST /api/voice/enroll` instead and records on the robot (§3.2).

**A reply's parts** (`brain/parts.py`, since 13 Dec 2026, behind the `chat_parts` switch, off
by default): `/api/agent` and the stream's last (`done`) event may carry `parts`, a list the app
shows under the Markdown reply; with the switch off, on the call, or for a failed, stopped or cut
reply the key is absent. Made by the code from what the turn already holds, never a model call or
a fetch: `chart` from a `recall`/`summarize` `spending.by_category` or a grouped `table_query`,
`callout` (warn) from the month's spending past 80% of his limit (`remember` keeps the numbers in
`ctx.artifacts["budget"]`), `link` for each https link in the final reply (title only from its own
Markdown, site its host), `action` only `undo` (mirrors `undo`, `POST /api/undo`) and `send` (a held
yes/no question's «اه»/«لا», sent as his message and read by `confirm.read`; none for a pick), and
`connect` (`{service, label, text}`: a service she offered; the app signs him in, then sends `text`).
Shapes: `{type: callout, tone: info|warn|done, text}`, `{type: chart, kind: bar|line, title,
unit?, points: [{label, value}]}` (2 to 12 points), `{type: link, url, title?, site?}`,
`{type: action, do: undo, label, turn}` / `{type: action, do: send, label, text}`, and since 14 Dec
2026 `{type: compare, title, summary?, items: [2 to 4], rows: [{label, values (one per item),
best?}] (1 to 10), sources?: [{url, site?}] (6 at most)}`: the first Markdown table of the reply
when his message asked to compare (`_COMPARE_ASKED`: «قارن», «الفرق», «معيار», «compare», «vs»…),
its header the items, its first column the labels, its cells as written (links' words, no marks),
a row's lone bold cell its `best`, the last heading above it the title (else the items joined by
« · »), the prose's first sentence the summary, the reply's https links the sources, which are then
not links again; a row with a cell missing or too many is no compare at all. `COMPARE_RULE` asks
the chat (never a call) for that table, with the switch on. `parts.clean`
keeps only these keys, caps every string and count (8 parts; 2 callouts, 2 charts, 3 links, 3
actions, 1 compare; a title 80, summary 280, item and label 40, cell 120) and drops a bad part
whole; its sentences are `part_*` phrases. A background job's result has its parts too
(`parts.from_text`, `jobs.parts_of`: a done chat job, the switch on): kept with the message `tell`
writes into his conversation (`say_in(reply_parts=)`) and on the hub's job item (`parts`), absent
when there are none; the job's result prompt asks for the table (`job_runner._RESULT_COMPARE`).
`tests/test_compare_part.py`. A reply's parts are kept
with it in the conversation (`POST /api/conversations/<cid>/messages` takes `parts` on a sandy line,
through `parts.clean`) without its actions: an old «yes» or undo never comes back. `tests/test_chat_parts.py`.

**The blocks** (`api/blocks_api.py`, §2.12): every route `require_tenant` except
`/api/kinds` (`require_auth`), so the block stores' scoped handles do the
isolation; a bad input is 400 `{"error": <code>, "message": <Arabic>}`, text
capped at 2000 characters and `data`/`payload` at 8000 of JSON:

| Route | Does |
|---|---|
| `GET/POST /api/entries`, `PATCH/DELETE /api/entries/<id>` | the log; `GET` filters `kind`, `since`, `until`, `q`, `limit`. An expense with an amount is saved with a currency: the one sent, else his own, else 400 `currency_needed`; its value and rate are worked out here (`features/money`), never taken from the client |
| `GET/POST /api/items`, `PATCH/DELETE /api/items/<id>` | the lists; `GET` filters `list`, `done`, `q`, `limit`, a page at a time: an open list oldest first, the done half newest first, `next` when more follow (pass it back as `cursor`; the app reads an open list whole, the done half's newest page); `PATCH {"due": null}` clears it; `{"done": true, "tick": <32 hex>}` names one tap, so a repeating task sent twice moves once (older apps send none), is kept as done that day (`done_at`, a `done` event) and a monthly one keeps its own day (`month_day`) |
| `POST /api/items/hide-done` | `{list}`: «فضّي اللي تمّ», its done items hidden now in one transaction, all or none (`_base.together`) (`hidden_at`, a «hidden» event no task tells), kept with their dates; `GET /api/items` shows the open ones and those done in the last `items.SHOWN_DONE_DAYS` (7) not hidden, a read filter (`items._visible`, no write, no event, no email), `all=1` everything; «شو اشتريت هالشهر؟» is `recall` of a list with `done` and a period (a named `period` computed by the code, `W.period_range`, «الأسبوع الماضي» `last_week`, `last_month` too; a date more than a year from today is refused back to the model to ask him), its done items by `done_at`, hidden or not (a period alone, «لحد الجمعة», is the list as he sees it), and a task's check reads a list whole |
| `GET /api/items/lists` | every list name the user has rows in (project lists come from here) |
| `GET/POST /api/schedules`, `PATCH/DELETE /api/schedules/<id>` | anything that fires (a task's row is made only by its tool; `PATCH`/`DELETE` on one answer 404 without the `tasks` switch, and `DELETE` is `tasks.remove`, what it saw and its results going with it); `GET` filters `kind`, `from`, `to`, `status`, `limit`; `fire_at` must be future; `recurrence` is daily/weekly/monthly/yearly or an RRULE (read by the runner's own parser, `when.recurrence_rule`); the app may set status only to `pending`/`cancelled` |
| `POST /api/schedules/armed` | `{token, ids, once?}` (at most 500): the phone with this push token (one of the caller's, else 400 `unknown_token`) has these reminders scheduled itself and no others (`schedules.arm`: added to each row's `armed`, taken off the rest); a repeat in `once` is held there for its next ring only (`armed_once`: when the runner moves it on, that token leaves `armed`, so the rings after it are pushed); answers `{ok, armed}` (rows matched) |
| `POST /api/schedules/<id>/snooze` | `{minutes}` (1-1440), `id` and `fire_at` optional: a reminder rings again that long from now, or at `fire_at`, the moment the phone rings it itself (one already past when a late tap arrives changes nothing) (`schedules.snooze`, shared with `schedule_update`): a one-off goes back to pending at the new time, a repeat gets a one-time copy with its payload (under the phone's `id` when given, so an offline snooze knows what will ring and a resend answers the copy already made; another user's id is 409 `id_taken`) and its series is left alone; answers the row that will ring (`id`, `item`); a cancelled or unknown one is 404 |
| `POST /api/schedules/<id>/seen` | No body. Done on a repeat's banner: the series is left as it is and only this ring is over, so its note comes off his robot's face (`blocks_api._off_her_face`); answers `{ok}`; not a reminder, or another user's, is 404 |
| `GET /api/kinds` | `kinds.KINDS` as `{name, block, labels:{ar,en}, icon, prefix, fields:{name: type}}`; the app builds its screens from it |
| `GET /api/stats` | My Life's numbers in the user's zone: this month's spending (in all and `by_category`), the monthly `budget`, his `currency` (the sums are in it: an expense whose value in it has not come is left out, and a pass over those starts, `features/money.settle_later`) and `habit_progress` (since 14 Dec 2026 nothing else: the days, habit and entry counts no one read went), and the app adds the expenses it made since |
| `POST /api/undo` | `{turn}`: the «تراجع» under a reply puts back what that reply deleted or changed (`changes.of_turn`, `changes.undo`); answers `{ok, undone, said}`, `said` the line the app shows under the message in his language (`undo_said_back` «رجّعته» / "Brought it back", or `undo_said_removed` «شلته» / "Took it out" when the turn only added); 404 `nothing_to_undo` once nothing of it is left, or for another user's turn. 409 `{error: table_limit_*, message}` when it would bring back more tables or rows than his tables' limits (`table_versions.undo_room`), nothing put back. A chat reply that deleted or changed rows carries `undo: {turn, label}` (`loop._undo_offer`; an add alone offers none) |
| `GET/PUT /api/layout` | (`api/layout_api.py`, `require_auth`, since 20 Dec 2026) his pages and every component on them, `features/screen_layout` (`UI_CUSTOMIZATION.md`): `GET` is the document as drawn (`complete`: a built-in part neither placed nor taken off is added) with `rev`, `can_undo`, `can_redo`. `PUT {doc, base_rev}` is the editor's whole document, cleaned against his devices (unknown kinds and refs dropped, sizes clamped to `CAPS`, ids made unique, caps kept); 409 `{error: "stale", doc}` when `base_rev` is no longer the stored revision. The editor undoes, redoes and resets on its draft, so there is no other route; talk's undo and redo step through the server's last 20 documents (`screen_layout.step`). Until 20 Dec 2026 it was `/api/layout/<screen>` with one ordered list per screen; that route is gone and its stored lists migrate |
| `POST /api/budget` | `{amount}`: the monthly spending limit on `sandy_users.budget` (0 removes it); the app rings at 80% and 100%, and `remember` of an expense tells the model past 80% |
| `POST /api/currency` | `{currency}`: the ISO code his spending is counted in, on `sandy_users.currency` ("" is none, anything else 400 `invalid_currency`); the app's settings and the `settings` tool set it, `GET /api/stats` gives it, and what he paid stays as it was while its value is worked out in the new one, in the background (`features/money.choose`) |
| (expense category) | an expense saved with no `data.category` (app sheet on "automatic", or Sandy leaving it out) gets one from its words in the background (`brain/categorize.py`, one short model call; "other" when no model). It writes `data.category` alone (`entries.update(merge=True)`), as the purchase link writes `data.item_ids` alone, so neither puts back an old copy of the row over the other or over his edit made meanwhile |
| `POST /api/summary` | `{period, focus?}` → `{text, count}`: the brain's `summarize` rows, one model call (`brain/summary.py`); metered; nothing recorded → a fixed sentence, no call |

Datetimes go out as ISO in the user's zone and come in as ISO (naive = user's
zone; a bare date in `until`/`to` covers its day). **The user's zone is their own**
(`utils/time.py`): the app sends `X-Timezone` (the phone's IANA zone) on every
signed-in call, `require_auth` keeps it on `sandy_users.timezone` when it changed,
and `USER_TZ` is one tzinfo that answers with the active tenant's zone (cached a
minute; `USER_TIMEZONE` when none is known), in requests and in the background
runners, which run inside the tenant's context. When the zone changes, every pending
repeat is moved to its next time on the new clock (`schedule_runner.follow_zone`, the
claim's compare-and-set); a one-off keeps its moment. A row with `encrypted` in its
`data`/`payload` is decrypted for its owner and re-sealed on edit; a
`message_to_future_self` is sealed at rest.

**Every route that spends money on a provider is metered** through
`api/metering.py`: the chat routes, image generation and analysis, web and
place search, photo tagging, attachment uploads and `/api/summary`, one unit each against the
caller's tier. A unit is two counts written at once, the minute's window and the day's
(`usage_store.check_and_record`, one round trip since 20 Dec 2026, two before); a message the
minute refuses is taken off the day's count again. Image generation, editing and analysis take their unit before the model runs (so parallel
requests cannot all pass the limit) and give it back on a failure (`metering.refund`); a FLUX
image still drawing when the route gives up keeps it. A failed analysis answers 502 `vision_failed`. A new paid route calls `meter_claims`,
or `paid_extra_or_error` when it waits once the month's allowance is used (§2.3, the month's allowance).

**There is no guest.** A token whose role is not `owner` or `user`, or that names no account, is
refused with 401 before any route runs (`auth_handlers.account_allows`).

### 2.9b Contracts between the parts, and what carries a version

`tests/contracts/surface.py` is the one map of every contract between the server, the app and
the robot: every HTTP route the server registers with its methods and who calls it (the app,
the robot, the firmware publish script, RevenueCat, a link in an email, a health probe), the
routes gone with old features, the three sockets with the frames each side sends, and what
carries a version on the wire. `tests/contracts/test_surface.py` holds the server's real
routes to it both ways: a new route nobody listed fails, and so does a listed one the server
lost, named with who still calls it.

The contracts, in short:

- **HTTP** (§2.9): the app's routes under `/api/*`; the robot's two, the OTA manifest and image;
  the publish script's two; the RevenueCat webhook; the links in his emails.
- **The chat stream** `POST /api/agent/stream` (SSE): `{"text"}`, `{"step", "line"?}`, then one
  `{..., "done": true}` carrying `reply` and the optional `undo`, `live`, `files`, `boards`,
  `radio`, `jobs`, `job`, `parts`, `robot_voice`, `image`; `{"error", "message"?}` on a failure.
- **The voice socket** `/voice` (§3.1): the app's hello `{"type": "hello", "token"}`, the
  robot's signed hello; `auth_ok` or `{"type": "error", "msg": <code>}`.
- **The control socket** `/robot` (§4.5): the signed hello, then `info`, `beat`, `ack`, `event`,
  `ir` up and `cmd {id, ch, v}`, `renew`, `restart` down.
- **OTA** (§4.7): `GET /api/firmware/manifest?device_id=&v=`, 204 or
  `{version, size, sha256, signature, url}`; then `GET /api/firmware/image/<version>`. Both
  public: the image is checked on the board by its signature.

What carries a version today: the robot's firmware version, in the control link's `info`
(`control_ws._info` keeps it on the robot's row) and in the manifest's `v`. The app says its own
(`AppInfo.wire`, a whole number) as the `X-Sandy-App` header on every call, the widget's and
the share extension's too (each keeps a copy, held equal by a test), and as `app` in the voice
socket's hello; the app from before 24 Dec 2026 says none.

**The rule of which versions are served** is one place, `app/api/compat.py`: the current app
and robot and the one before each (`APP_CURRENT`/`APP_PREVIOUS`, `ROBOT_CURRENT`/`ROBOT_PREVIOUS`).
The app's version is a whole number of its own (`AppInfo.wire`), not its store build; the app
from before versions said none, so saying none is `APP_SILENT`, version 1 for good: told to update
once `APP_PREVIOUS` passes it.
A version it cannot read is served, and so is a newer one. `ROBOT_CURRENT` is the firmware's
`SANDY_FW_VERSION` (`tests/contracts/test_versions.py` holds them equal): a flash that bumps
it moves `ROBOT_CURRENT` to it and `ROBOT_PREVIOUS` to the one it replaced.

**An older one is told to update**, each with what its code already has:

- **The app**: any `/api/*` call but the ones no app makes (`compat.NOT_THE_APP`: the OTA, the
  publish script, RevenueCat, the links in his emails, health, the monitor's report) is answered 426
  `{"error": "update_app", "message"}` in the app's language (`compat.install`, a
  `before_request`). The app turns to its update screen (`UpdateRequiredView`, stage
  `updateRequired`, «حدّثت، جرّب كمان مرة» asks again); an app from before shows the
  `message` as it shows any refusal. On the call, its hello is answered
  `{"type": "error", "msg": "update_app"}` (no alarm: an ordinary end). An app from before
  says only that the call is unavailable there. The outbox keeps his unsent changes on a 426.
- **The robot**: when its `info` says a version older than served (`compat.told_robot_to_update`,
  off the ingest worker since each command waits for its ack), the server puts
  `screen` `text:` «نسختي صارت قديمة، رح أتحدّث هلّق…» on its face in its owner's language and
  sends `ota` (check now), only when an update waits for it (`firmware_store.manifest_for`), so
  the line never promises one that does not come: not one it already went back on (its event
  `update` `rolled_back` or `buried` names the version tried), and once per update in
  `compat.TELL_EVERY_S` (six hours, its own check's period), since each reconnect is an `info` and
  an `ota` on each would skip its own wait after a failed download. Nothing else is refused: its calls go on, and the manifest and the
  image never ask a version, so it can always fetch its update. A robot nobody paired takes
  neither command, and checks for its update on its own every six hours.

**The contract tests** (`tests/contracts/test_shapes.py`, the shapes in `shapes.py`): for the
current and the previous app, the calls each makes (sign-in, features, a list and its rows,
robots, chats, a chat turn, the chat stream, the call's hello) with what each says of its
version, and the fields it reads back with their types and where in the app it reads them;
for the current and the previous robot, its signed hello, its `info` kept on its row, a beat
answered, a command's frame, and its update (manifest, image). All run against the real
`create_app`, the real handshake and the real control link, with her model replaced. A field
gone or of another type fails as «`GET /api/items`: `items[].done` is missing, bool expected;
app 2, app 1 read it in ListItem, …/BlockModels.swift». A version that changes a shape adds its
calls beside the other's; the older ones go when that version leaves the window.

### 2.10 Auth

`api/auth_handlers.py`. JWT, HS256. A token lasts 7 days. A signed-in
token carries its account's generation (`gen`, `sandy_users.token_gen`, 0 until it moves;
moving it is how tokens are revoked). A signed-in token is honoured, by `require_auth` and the
`/voice` JWT hello alike (`auth_handlers.account_allows`), only while its account exists on that
generation, read with the account's own row on every request (`users_store.account_row`, one read
for the whole request), so an account deleted or signed out is refused at once on every worker. An
account that cannot be read, its consent too, is neither let in nor signed out: 503
`database_unreachable` (`api/intake`), `server_error` on a call or a robot's link.
Deleting an account moves it first (`account_delete.revoke_sessions`, before the robots are
released or a row goes; a store that cannot move it answers 503 `unavailable` and nothing is
touched), so a delete that stops halfway leaves no live token: the user signs in again to finish it.
«Sign out my other devices» (`POST /api/account/sign-out-others`) moves it the same way and answers
the device asking with a new token. A changed or forgotten password moves
it in the same write that keeps the new password (`sign_ins.set_password`). Once a day old it comes back renewed in the
`X-Sandy-Token` header of any `require_auth` response (`renewed_token`), on the same
generation only: a revoked token, a deleted account or an expired token is never renewed,
so a session in use does not end, and one left a week unused does. The app keeps the new
token when it is still the one it sent. Email sign-in counts failed attempts only,
in a 15-minute window, three ways (`auth_handlers.EMAIL_LOGIN_LIMITS`): 5 per email and
address, 20 per address, 20 per email alone, so a stranger's guesses never keep the owner
out and a new address per guess does not guess without end. Asking for a code and pairing keep
`check_rate_limit` (every attempt). Both fall back to an in-process sliding window when
Mongo is down. Every sign-in answers through
`auth_handlers.signed_in`: the token, `onboarding_done` and `consent_needed`.

**An address is proved before it opens anything** (`features/email_codes.py`, since 25 Dec 2026). A
new account by email and a forgotten password are the same two steps: `POST /api/auth/email/code`
`{email, why}` mails a one-time code through the sender mailbox (`notify/mail.post`), and
`POST /api/auth/email/confirm` `{email, code, password}` signs in on that password. The password
comes with the code, never before it, so whoever asks for a code on someone's address leaves
nothing behind for that person to confirm. A code is eight digits, kept in `sandy_auth` as a hash
keyed by `JWT_SECRET`, one an address, for 15 minutes; right once, dead after five wrong tries;
none is mailed within a minute of the last, ten a day to one address (429 past it, whoever asks and
whether it has an account or not). The answer to asking is the same for any address, the lookup and
the mail are in the background so its time says nothing either, and a sign-in with no account
hashes a password all the same. `POST /api/account/password` `{current, password}` changes it from
a signed-in phone (a wrong current one is 403, five tries a quarter hour); an account without a
password is given none there. Both end every other session, drop the other phones' push tokens and
tell the address. A password never carries the owner's tier.

**One account per person** (`features/sign_ins.py`). An account opens with its first way in
(`provider`, `provider_sub`) and with those joined later (`logins.google|apple|email`, at most one
each, each unique). `verified_email`, unique too, is the address its owner proved: Google or Apple
said it is verified in an audience-checked token, or the code was typed. A new way in joins the
account that holds the address it has just proved; an address the provider does not vouch for
joins nothing and is not kept. An account from before 25 Dec 2026 holds no address until its owner
opens it his own way once (a Google or Apple sign-in, a password by code), so until then another
way in on its address is answered 409 `account_elsewhere` with the sentence that says which: whoever
opened a password account may have typed someone else's address. When that person proves it, the
sessions, the push tokens and the results' inbox left by whoever held it go. A second Google or
Apple identity on a held address is refused: the address was given to someone else. Accounts that
were already apart stay apart; `scripts/split_accounts.py` counts them and writes nothing.

**Consent before anything reaches the AI services** (App Store 5.1.2(i), since 21 Dec 2026).
`sandy_users.ai_consent {version, at}` is his yes on the app's consent screen
(`Features/Onboarding/ConsentView.swift`), written by `users_store.set_ai_consent` only, through
`POST /api/consent`. `users_store.needs_ai_consent` is true until the kept version reaches
`AI_CONSENT_VERSION`; move that when the screen names a new service or a new kind of data, and
everyone is asked again. A reset keeps it; deleting the account removes it. The app routes from
the server's word: sign-in, `GET /api/onboarding` and the launch's background check all say
`consent_needed`, and a missing answer is taken as needed, never as a yes.
The server holds the line for every surface: `require_auth` answers 403 `consent_needed` to an
account that has not agreed on every route but `auth_handlers.CONSENT_FREE` (the consent screen's
own and what the app does around it: features, push, the subscription, leaving or erasing the
account), and the app's call (`/voice` JWT hello) is refused with the same code; both ask
`auth_handlers.consent_missing`. So Siri's «اسأل ساندي», the share sheet and an old build reach no
model before the yes, and say the refusal's own `message` (`lang` `consent_needed`). The app goes
back to the consent screen on that answer, from a request or a call (`onConsentNeeded`), and its
outbox keeps what waits (`APIErrorKind.consentNeeded`). A row that cannot be read lets
the request through, as the generation check does. The robot needs no gate of its own: it is
paired from the app (a gated route), and every account that reaches pairing has agreed; an
account paired before 21 Dec 2026 keeps its robot until its owner answers the screen.

`JWT_SECRET` has no default:
an empty secret would let anyone forge a token, so it refuses rather than degrade.

**The account's row is read once a request** (`utils/request_cache`, since 9 Dec 2026, when a
chat turn read `sandy_users` four or five times: the language twice in `require_auth`, the
persona and the profile in the prompt, the suggestion's notification switch, a tool's budget).
`require_auth` opens the scope; `users_store.get_user` reads through it, and `get_persona`,
`get_budget`, `skills_auto` and `notify_prefs.get` read the row it kept. Every write to
`sandy_users` goes through `users_store.collection()` (`notify_prefs`, `stop_all` and
`account_delete` too), whose writes forget what the request kept, before and after, so a read
after a write in the same request sees it. The turn's threads run in a copy of the request's
context and share the scope (the stream's worker thread too, as /api/agent's); a background job
drops it (`thread_pool.submit_background`), since it may run long after. Outside a request (the
call, the schedulers) every read goes to the database. The token's generation and the time zone
keep their own one-minute caches.

### 2.11 External services

The chat model is `openai_client.chat_fn()`: Azure OpenAI (`AZURE_OPENAI_CHAT_DEPLOYMENT`)
when the Azure trio is set, else OpenAI direct; the brain falls back to OpenAI
direct (`OPENAI_MODEL`) when the primary call fails. Every other model call
(the conversation title, the STM summary, the daily agenda line, image analysis
and photo tagging, the web-search summary, the time parser) uses the same client.
Speech-to-text on the voice path is Gemini Live's own input transcription. TTS
(`/api/voice/tts`) is Gemini only: a piece Google refused for its rate limit (429) is asked once
more after `gemini_tts.RETRY_WAIT_S`, both tries inside `gemini_tts.TOTAL_S`, and no text reply
waits for it. Images are Azure FLUX with an Azure OpenAI image
fallback, taken only when FLUX failed, not when it timed out (`azure_flux.FluxTimedOut`: it may still be
drawing and billing, and a second sixty seconds is past the worker's limit). Embeddings are Azure (`AZURE_OPENAI_EMBEDDING_DEPLOYMENT`) or OpenAI
direct. Research is Exa; a page a plain request cannot read is Steel's (§2.4b); the services he connects are asked by `mcp_client` (§2.4h). Push is APNs over HTTP/2 (`h2`
is in `requirements.txt` for exactly this): one more try at once when the line to Apple broke, the
same `apns-collapse-id` both times so it shows once, and a provider token Apple refused is signed
again. A one-time row whose push failed for a passing reason (`apns.may_pass`) goes again a minute
later, `schedule_runner.MAX_PUSH_TRIES` (4) in all, and her robot rings the first time only.

Circuit breakers (`utils/circuit_breaker.py`) wrap `openai_client`, `exa_client`,
`gemini_tts` and `features/weather`. Not wrapped: `azure_flux`, `azure_image`,
`services/apns`, `embeddings`.
A breaker counts only outages (`circuit_breaker.counts_as_outage`: no connection, a timeout,
a 5xx or a 429). A 4xx is the provider answering that one request was wrong (a content
filter, a prompt too long) and counts as the service being up.

**The breaker has no `timeout=` option (removed 6 Dec 2026).** Deadlines belong on
the SDK call, where they cost no threads: `OPENAI_CHAT_TIMEOUT_S`,
`embeddings.EMBED_TIMEOUT_S`, `model.complete(deadline=)` for a route's budget, `budget=` on
`background.call` for all its providers together (the primary gets `model.PRIMARY_SHARE` of it), and
`model.turn_budget(loop.TURN_S)` around a chat turn: its model steps share ninety seconds, tools
are never cut, and past it no step starts.
Half-open lets one probe out at a time; every other caller is refused until it answers, or for
`PROBE_LOST_S` when nobody ever reads it. A streamed answer is settled when it ends
(`CircuitBreaker.open` + `watched`): a stream that stalls half way counts against the circuit, his
«stop» does not.
Every model call (chat and `background.call`: titles, the STM summary, categories,
vision, the time parser) goes through the same fallback chain (`model.answer`).

**Heroku's router gives a request 30 s to send its first byte.** Plain JSON routes keep
their work under `config.ROUTE_BUDGET_S` (25 s): `/api/image` and `/api/image/edit` share
it between FLUX and its fallback, take their unit before the provider runs (so parallel
requests cannot all pass the limit) and give it back when nothing was billed; a FLUX that
timed out still drawing (`FluxTimedOut`, raised through `vision`) keeps it; `/api/summary`
bounds its model chain; `/api/agent` without streaming answers 504 `still_processing`
past it and finishes the turn into the retry ledger; a user has at most two of those turns
running per worker (an older app's Siri and share sheet retry without a `client_msg_id`), the next is
refused 429 `busy` before it is metered. `/api/agent/stream` sends `done` before the writes the
next turn reads, and both chat routes start a turn by waiting for those writes of the turn
before it (§2.3, item 6). Mongo gives up on an unreachable
cluster in 5 s, shared by all the waits of a request from when the last server went
(`mongodb_store._Watch`: the driver ignores `serverSelectionTimeoutMS` beside `timeoutMS`), and the boot ping tries three times. One call to it,
its wait for a free connection and its retries included, ends in 20 s (`mongodb_store.CALL_MS`,
the driver's `timeoutMS`), a transaction in 25 s (`_base.TRANSACTION_S`), a boot index in 120 s.

**A plain HTTP call to an outside service ends in its whole time** (`utils/http_read.call`, since
24 Dec 2026): wttr.in, Frankfurter, Exa, FLUX and its fallback's image link, Steel's API, the radio directory, a
page read and its screenshot, and a station's playlist (`http_read.read`). `requests`' own timeout is
for each piece, so a service sending a byte now and then held the thread for hours; here the wait and
every piece share one deadline, past it `requests.Timeout`, a line cut half way
`requests.ConnectionError`. `tests/test_weak_network_server.py` holds each one to a trickle, a stall,
a cut line and a line that fails once, on this computer (`tests/weak_net.py`), and a paid picture is
asked for once. A page and a station are opened with `http_read.open_at`, at the addresses
`web_page._public` handed back, the name asked for once a hop (`tests/test_checked_address.py`). Every OpenAI client (chat, its fallback, OpenAI direct, Responses, embeddings,
images, the batch) is built with `http_client=http_read.sdk_http()`: an answer that is not streamed
ends within the call's own timeout, one more piece at most; a streamed one keeps the timeout for each
piece, since a stream is a trickle by its nature (a stall still ends it). The same test fails on a
client built without it. The Gemini client (her voice, listening mode's transcriber) is built with
`http_read.whole_time_http()`, the same for google-genai (`tests/test_tts_retry.py`); so is APNs'
(`apns.TOTAL_S` for a push and its one more try). An email ends in `mail.TOTAL_S` from the line
opened to the server's last answer (`mail._within`: each wait gets the time left, an answer read a
line at a time). Opening the voice model, the walk through its names and the listing of models
together, ends in `live_dial._CONNECT_S` (`tests/test_outside_calls_total_time.py`).

A missing key disables only its own feature; the app still boots.

**Parameter quirks are learned once per deployment.**
`openai_client._create_chat_adapting` retries a call without a parameter the model
refused (`reasoning_effort`, `temperature`) or with `max_tokens` renamed, and
`_ADAPTED` remembers the answer per model name for the life of the process, so a
refused parameter costs one round trip, not one per message.

**Where a chat turn's time goes** is one log line: `[turn] …ms total`, then the
tools it ran, from `brain/loop.py` (`(fast)` when the fast path answered). Grep it
before theorising.

**Where a chat request's time goes, step by step** (since 20 Dec 2026, when a greeting took
about ten seconds, its model call about three, and some four seconds were timed by nothing):
`utils/turn_timing` gives each request of `/api/agent` and `/api/agent/stream` one timer, from
the request's arrival (`g.arrived`, set first in `before_request`), carried by the context to the
worker thread and every thread it fans out to, and the worker logs it once, last, after the
ledger: `[timing] route=stream|agent turn=<trace id> total= first_step= first_text= done= |
<step>=<ms>[xN] … other=<ms>`, every figure in milliseconds. The marks are since arrival
(`first_step` the first step line, `first_text` the first piece of the reply as it goes out
after `language_guard.streamed`, `done` the whole reply); a step is its time summed over the
request, `xN` when it ran N times, in the order each first ran. The steps: `auth` (arrival to
the route, the token check and the account read), `claim`, `meter`, `profile`, `wait_saves`,
`load` (the held question and the history), `before_turn`, `pending` (his answer to a held
question), `fast_path`, `brief`, `prompt` (with its parts `prompt.reads`, `prompt.state`,
`prompt.memory` the memory lookup's wait, `prompt.people`), `tools_spec`, `model` (each model
step, the stream inside it), `stop_check` (the app's stop, asked before every step and tool;
no round trip since 20 Dec 2026, `stops.Watch`),
`tools` (with `tool.<name>` each), `suggestion`, `honesty`, `lang_guard` (a rewrite is a model
call too), `after_reads`, `parts`, `image_save`, then after `done`: `saving_mark`, `persist`
(what the next turn reads), `trace`, `ledger`. A name with a dot is part of the step before the
dot. `other` is `done` less every top-level step that ended before it: what nothing timed. A
turn outside these routes (the call, a job, a test calling `run_turn`) has no timer and logs no
line. Read it with `heroku logs -a sandy-robot -n 1500 | grep "\[timing\]"`.

### 2.12 `app/blocks/`, the data layer

Every user feature is a row in one of three collections, reached through
`scoped()` (§2.6) on `user_id`: no tenant → empty result, nothing written.
`init_blocks(db)` creates the indexes on the raw handle (tenant-first).

| Module | Collection | Holds |
|---|---|---|
| `blocks/entries.py` | `sandy_entries` | LOG: what happened or what Sandy learned: `{kind, text, data, at, source, embedding}` |
| `blocks/items.py` | `sandy_items` | LISTS: anything ticked off: `{list, text, done, due, priority, data, created_at, done_at, source}` (`source`, since 14 Dec 2026, where it came in, `events.current_source()`: chat, voice, robot, app, system; the app's «where it came from»; a row from before has none) |
| `blocks/schedules.py` | `sandy_schedules` | SCHEDULES: anything that fires: `{kind, text, fire_at, recurrence (RRULE), series_start, payload, status, source}` (`source` as an item's, since 14 Dec 2026) |
| `blocks/tasks.py` | `sandy_schedules` (kind `task`), `sandy_task_state` | a task: work she does on her own at its time (its state's copies of his words, the reads, the difference and what it told, kept sealed, `_SEALED`, opened by `state`), every N minutes (`FREQ=MINUTELY;INTERVAL=N`), `status: paused` never due; its payload the user's own words, a `probe` (one read tool), `notify_when`, its tools (`ALLOWED` is `READ_TOOLS`: a task only reads and tells, never a reminder, a write or a device; «remind me two days before» is its own message through its channels, since the review of phase one), language, urgency, `changes` (what change it tells, since 4 Nov 2026: `new` for news and feeds, only rows never
seen, never one that dropped off or came back, `task_diff.only_new` against `seen_keys` in its state, hashed keys,
`SEEN_MAX` 500 and `SEEN_DAYS` 30 at most, `task_diff.remember`; `all`, the default, for lists, prices and states;
proposed by the model, guessed from his words when left out, `tools_tasks.said_changes`; his words asking for
additions only («بلّغيني إذا انضاف إشي», with nothing of taken away or changed, `tools_tasks.asks_added_only`)
make it `new` whatever the call said (9 Dec 2026); named in the start line, a list or table's `new` as «only what's
added» (`task_changes_added`), and its way left out of that line, and of its line in `task_list`, when it says the period again (an hourly
check is told at most hourly anyway, `tools_tasks._how_after`); or `report`, how things are sent every time it runs, changed or not («كل يوم ابعتيلي الطقس», `tools_tasks.asks_report`, `task_runner._report`); changed by `task_update`) and `delivery` (how its results are emailed, his words only: `instant` on every change, `daily` a summary at his `at`, `every` at most once each N `hours`; none said is at most once an hour, `tasks.DEFAULT_DELIVERY`, read by `tasks.how`; when the model leaves the field out, the way his own words in the task ask for is read by code, `tools_tasks.said_delivery` («فوراً», «right away», «ملخص … الساعة تسعة بالليل», «at most once every 3 hours»), never guessed; shown in the yes before it is saved and changed by talk through `task_update`), nothing that names a field of work. A task of whole days repeats on his clock (`FREQ=DAILY`) at one hour (`tasks.hour_of`: `at`, his daily summary's hour, or the hour in his words, `tools_tasks.said_hour`; every day starts at the next one), and what it finds is emailed then; a change of how often or of the hour moves its next run (`tasks.edit`). A check that could read nothing (no such list, project, kind or device, a bad address) is refused (`tools_tasks.checked`), and so is a second task with the same check, period and hour (`_twin`). Made only by its tool after a yes: `schedule` and `POST /api/schedules` refuse the kind. What it last saw is its state row, removed with it |
| `notify/__init__.py` | `sandy_task_results` | what a task found, delivered once: `deliver` keeps it under its user, its `body` and `state` sealed (`opened` for the app, the chat and the email) (what the app shows and «صباح الخير» tells, `unseen` / `mark_seen`) and hands it to each of `CHANNELS`; a channel that fails never loses it, and none of it speaks |
| `notify/mail.py` | `sandy_users.notify_email`, the result row's `email` (`held` / `sent`) | the email channel (its look: every name in «…» isolated, `<bdi>` in the HTML and the Unicode isolates in the plain copy, every line its own block with the language's direction, `_lines_html`; the time as people say it, `lang.day_and_time`, «٣١ تشرين الأول، ٦:٤٥ المسا», «31 Oct, 6:45 PM»; counts in Arabic digits in Arabic, `lang.number`; a list all done is «٢١ تم، وما في شي لسا», `state_all_done`; several rows with the same change one line, `task_diff._grouped`): the address he gives in the app gets a link (`ask_to_confirm`, a second inside five minutes not sent, at most `LINKS_A_DAY` (5) a day per account, counted on `sandy_users.notify_links` so forgetting the address, or a reset (`USER_ROW_KEPT`), does not lift it), and nothing is emailed until its page's button is pressed (opening it only reads, `link_owner`; `confirm`, once, within a day; results from before are never sent); then each task's results go its way (`tasks.how`; held with `held_at`, a daily summary when the oldest held came before its last hour on his clock; a task that runs at that hour emails at once, and one he paused, or everything stopped, holds, `tasks.quiet`), what is not due yet held for the next, sent with the next result or by the minute runner, which hands every account with the `tasks` switch and something held to `notify.flush` (`notify.users_with_held`); at most `ACCOUNT_CAP` (20) emails an hour per account, the last of them gathering every result then due; the subject says what is new, the newest result's first line, and how many more («ساندي: انضاف «ليمون» لـ«shopping» وكمان 1», `_subject`); the body is each result's change, its time on his clock and how things are now in a line (`_block`; the result row keeps `state`, `task_diff.describe`, from `notify.deliver(…, state=)`), in his language, each line marked right to left in Arabic (`_rtl`); quotes are «» in the subject and the body (`_guillemets`); each email is plain text and HTML; a watched page's items (`notify.deliver(…, items=, notes=, site=)`, `{op, title,
url}` from `task_diff.page_items`, sealed on the row) are told by the code, never in the model's words
(`task_diff.page_body`; the model's review only says whether they are worth telling; since 8 Dec 2026 never one run-on line: a short opening line naming the site, how often it is checked and whether only the new is told, `watch_head_new` / `watch_head_all`, then one «• title» a line, under a short line for its kind of change only when there are several, `page_op_*`, each title cut at a word past `TITLE_MAX` 70, `task_diff.short`, then «and N more» and the source line; the email keeps that opening line, its body's first, and that layout, `_head`, `_groups`; the chat is given each result with its lines kept and told to keep them, `context.results_block`, `RESULT_LINES` 20; a task that starts says so in lines too, `task_started`: what it watches, how often and new only or any change (`task_tells_*`), how things are now with its names one a line, `task_diff.describe(…, lines=True)`, then how he will be told; a fill's progress line names its field short), and the email builds each one
as `<a href dir="auto"><bdi>title</bdi></a>` from them, every word escaped, only a web address a link, at most
`MAX_ITEMS` (15) then «و… كمان» linking the task; a model's Markdown never reaches the email (`_unmarked`), since 4 Nov 2026 with a simple HTML copy beside it (`_html`: Sandy's blue, a card per result, `dir`/`lang` his, every word escaped; `_post(…, html)`, multipart/alternative); each result carries two signed links for its task and account (`task_link_token`, HMAC with `JWT_SECRET`; none without it): «افتح المهمة», `/api/notify/task/open`, a page that opens `sandy://tasks/<id>` (the app's Tasks screen, `DeepLink.scheduledTasks`), and «وقّف التنبيهات», `/api/notify/task/stop`, a page whose button pauses the task (opening it pauses nothing); a failed send stays held and is tried again after a minute, then twice as long each time up to an hour (`email_tries`, `email_next_at`, `_put_off`); an email the server refuses never stops the next task's, any other fault puts all that was due off; after a day it is `failed` and the result says so in the app; a task's emails are wholly in the language it was asked in (the result row's `lang`, the task's `payload.lang`; changed by talk, `task_update` `language`, or from the screen, `PATCH` `lang`), a gathered email of tasks in two languages in his saved one (`_email`; since 30 Oct: his emails came in Arabic though his app is English, the task having been asked in Arabic). The weekly summary goes through the same channel (`mail.weekly`, the same page and cards, `_page`/`_card`; §2.4d). How it leaves is settings only (`SANDY_SMTP_HOST`, `_PORT` 587 STARTTLS or 465 TLS, `_USER`, `_PASSWORD`, `SANDY_EMAIL_FROM`, `SANDY_PUBLIC_URL`): Gmail with an app password now, a sending service on a domain later; without them nothing is asked or sent |
| `blocks/events.py` | `sandy_events`, `sandy_event_seq` | the log of what happened to his data: one event per change of an item, an entry or a schedule (`op` added, removed, done, reopened, edited; `before` and `after`, the changed fields of an edit, sealed words as kept; `from_list`, the list an item moved away from, so a task on that list sees it go and says where, `list_moved`; `source`; his own `seq`), written in the same transaction as the change by `_base.write`, its `source` set where the change came in (`events.using_source`: «chat» in `loop.run_turn`, «voice» and «robot» by the call's channel through `_dispatch_tool(…, channel)` and `voice.dispatch(…, source)`, «app» for every HTTP request, `server.create_app`'s request hooks, «system» for anything else), the one way a block row changes (production's Atlas is a replica set; the tests' mongomock has no transactions, so `tests/test_events_transaction.py` runs on a real single-node replica set from `SANDY_TEST_MONGO_URI`, in CI a `mongo:7.0` container, and an event that fails leaves the change undone); an undo writes through it too (`journal=False`, so it is not undone again), and `tests/test_events.py` pins that nothing else changes those rows but the bookkeeping it names (arming, firing, a delivered message to himself, a scene's reverts, erasure); ninety days (`KEEP_DAYS`, TTL on `expire_at`), erased with the account and a reset |
| `blocks/kinds.py` | none | The kinds table: every log kind, list and schedule kind with labels, SF Symbol, the words a user says for it (`aliases`) and typed `data` fields. `validate()` refuses an unknown kind or an undeclared/mistyped field. A `project:` row matches any `project:<name>` list. |

Each module is add / get / update / delete / list with filters (kind or list,
date range, done/status, text). `entries.embed_text` is the one door to an
embedding (`integrations/embeddings.py`), so no key → `null`.

**Adding a feature is adding a row to `kinds.KINDS`.** The brain's tool enums, the
REST validation and the app's screens (`/api/kinds`) all follow it.

The old pre-blocks stores were copied in once and dropped on 9 Dec 2026 (§8); rows
copied in still carry a `migrated_from: {collection, id}` field, which nothing reads.

**The schedule runner** (`services/schedule_runner.py`) is the one job that fires
anything, on the leader-elected scheduler (§2.1), once a minute, and due reminders alone every
`REMINDER_TICK_S` (5) seconds as well (`run_due_reminders`, since 16 Dec 2026: the minute tick counts
from the worker's boot, so a reminder rang on the robot up to a minute after its time). A due row
(`status` pending, `fire_at` ≤ now, no live claim) is claimed by a compare-and-set on its
own `(status, fire_at, claimed_until)`: the claim marks it being fired (`claimed_until`, five
minutes ahead, and `fire_tries`) while it stays `pending`, so every screen, the brain and the
summaries read it as pending with no change. Only the worker whose update matched fires it, so
nothing fires twice across workers or dynos. Then it is settled: a one-off moves to `sent`, a
recurring one to its next RRULE time (anchored in local time, so "every day at 8" survives DST),
and the claim goes. A worker killed in between leaves the claim to lapse and a later tick fires
it; a row claimed three times without settling (`MAX_FIRE_TRIES`) is marked `failed` with a log
line. `fired_at` and `last_error` are set on the row. A repeating row keeps where its
series began (`series_start`, the wall time on the user's clock with no zone, set on add
and on a new time or repeat, kept by a skipped occurrence; a row saved before it existed
gets it at its next ring), and the next time is counted from there, so «three days» ends
after three and «every day at 8» is eight on the user's clock across a DST change. A rule of elapsed time (`FREQ=MINUTELY`/`HOURLY`, a task's) is counted on from the row's own `fire_at` on the universal clock instead (`_ELAPSED`): minutes added to a wall time inside the hour a clock goes back land on its first pass, so on 29 Oct 2026, Cairo's, a task every hour came due again at once. A held yes expires on the universal clock for the same reason (`pending.create`; it died the moment it was made in that hour).

| Kind | Firing |
|---|---|
| `reminder` | The phone rings it locally from `GET /api/schedules` and tells the server which it scheduled (`POST /api/schedules/armed`, the row's `armed` push tokens; a new time or repeat empties it). The set is what is really pending on the phone after it schedules (`NotificationManager.rearm`: reminders, tasks and habits together, nearest first under `itemBudget` (50) requests of the system's sixty-four, an alarm counting three; what did not fit is not in the set, so the server pushes it), a repeat whose first time is later than its own trigger would first match («every day from next Monday») scheduled as that one ring and sent in `once`, sent a second after a burst of changes and again once the push token is registered; signing out sends an empty one before the token goes (`NotificationManager.leave`); «later» on the phone, from a banner or a screen, goes through the outbox to the snooze route with the copy's id made on the phone (`SchedulesStore.snoozed`), and a repeat keeps its own repeating notification; and a server push of `kind` `reminder` opens the reminders. The server pushes over APNs, when `services/apns.py` is configured, only to the user's phones that did not arm it; when the row is more than 15 minutes late (the server was away) it says when it was due (`reminder_late`); the push carries the phone's reminder category (`SANDY_REMINDER`) and keys (`reminder_id`, `reminder_recurrence`, `alarm`, `alarm_focus`), so «later» and «done» work on it. `failed` only when a phone was left to push to and none took it. The user's robot rings it too when it is on (`_ring_robot`: the `alert` melody on its `buzzer`, not in a focus session unless the alarm breaks it, and the text on its `screen` (no symbol: her font has none), through `send_to_topic`; the line is kept as the screen's `state` and taken down `FACE_HOLD_S` (30) seconds later by a one-off job on the runner's scheduler (`_face_done`), only while that state is still the reminder, since a `text:` line has no expiry on the board (a card, `face_cards.send`, and a picture, `screen_sender.send_image` through `device_store.set_screen_state`, are recorded as that state too, so the dismiss never takes one of them down); only the screen in quiet hours, nothing with reminders off or when 15 minutes late). A board with the `screen_note` capability (firmware 0.13.11) gets `note:{"text","time","hold","id"}` instead (`_face_note`: the time it was set for on his clock in `lang.clock`'s words, `hold` `FACE_HOLD_S`, the row's id): her small face on top, the reminder in a bubble under it, gone by itself after its hold; the server's tidy-up dismiss comes `NOTE_GRACE_S` (5) seconds after that, only if the note is still that screen's state, and done (`PATCH` to `cancelled`), snooze or delete on the phone takes it down at once (`blocks_api._off_her_face`, `take_off_face`, matched on the note's `id`); a repeat's done on the phone's banner keeps the series and sends `POST /api/schedules/<id>/seen` (`APIClient.seenSchedule`, sent at once, not through the outbox, so a late resend cannot take down the next ring), which takes this ring's note down the same way. |
| `scene` | A scene's timed revert, or a timed device command the user asked for (`payload.asked`): `scene_store.apply_scene` cancels the tenant's pending revert rows (not the asked ones) and writes one per `for_min` action; the runner sends it through `scene_store._actuate` (room words read as in §2.7), and a miss retries a minute later up to `MAX_TIMER_TRIES`, then `failed`, and a push tells him it was not done (`timer_missed`). |
| `daily_nudge`, `summary_nudge` | push text only; `failed` when no device took it (no APNs, no token, every send refused). |
| `weekly_summary` | his week by email and push (`_weekly`, `features/weekly_summary.py`, §2.4d); ok when one took it or there was nothing to tell, else `failed` on `last_error` and on to next week. |
| `task` | `brain/task_runner.run` (§2.13), found by the same due query as every other kind (`RUNNABLE`; it was missing until the review of phase one, so no task ran on its own); its failures are its own and the row moves to its next time; it never rings. |
| `message_to_future_self` | not fired here: the next chat reply delivers it (§2.3). |

**The phone hears of every change** (`services/schedule_sync.py`, `SYNC_BY_KIND`: a task's row changed anywhere, or a result it found, is `{"sync": "tasks"}`, which the app turns into `sandyTasksChanged` for the Tasks screen): a reminder added, changed or
deleted through `blocks/schedules.py` (the robot, the app's call, Sandy in chat, the routes), put
back or taken away by an undo, sends the user's phones a silent background push
(`apns.send_background`, `{"sync": "schedules"}`, changes two seconds apart go as one), so a
reminder made away from the phone is scheduled there (the app's `remote-notification` background mode; `AppDelegate` reloads the reminders through `SchedulesStore.reloadReminders`, which schedules them and arms them). The app also reloads them each time it comes back to the front, and the end of its own call posts `sandyBlocksChanged`. Idle without push keys. Apple may hold a
silent push and never wakes an app the user swiped away; the visible fallback for that is below.

A recurring row that fails stays armed for its next time with `last_error`.

His tasks run in a job of their own (`schedule_runner.run_due_tasks`, `TASK_ONLY`), one tick at a
time: a task may take minutes, and the reminders, focus rings and scenes do not wait for it.
Within a tick the accounts go side by side (`services/crew.py`: six workers for the reminders, four for
the minute, two for the tasks, two for the focus phases), and it goes on after a few seconds while a slow account finishes, so
one whose push, robot or task is slow keeps no other's waiting. An account has one round of a crew at
a time. A row's claim counts from the moment it is taken. What no one waits for (held mail, the night's
scan, the sweeps, her idle moves) is a job of its own (`run_upkeep`).

The daily nudge push itself still runs on its own scheduler
(`services/nudge_scheduler.py`: every quarter hour, to each user whose own clock is in the
eight o'clock hour, once per user and local day by a Mongo lock, quiet hours read inside
their context so on their clock);
`/api/daily-nudge` builds the day's nudge from the blocks (open tasks, overdue,
pending reminders) and the last STM turn ("was up late"). Its question of the day, every other
day, is the first he has neither answered nor skipped: the X on it (`POST /api/daily-nudge/skip`,
or `notifications` `skip_question` by talk) keeps it away that day on every device
(`onboarding.nudge_skipped`, by its local day) and puts it behind the others; the `question` switch
off (`notify_prefs`) gives him the line about his day every day instead.

**His tables, the fourth block** (`blocks/tables.py`, their fields and values in `table_fields.py`, phase three, 6 Dec 2026, behind the
`tables` switch; the table, its fields and rows there, reading in `table_query.py`, versions and a
step back in `table_versions.py`): `sandy_tables` (one row a table: `name`, `name_key` unique among his live
tables, `fields` `[{id, name, type, options?, unit?, max?, required?}]`, `key_field`, `pinned`
(the field fixed at the app grid's side, or "" for the row's number; set by his word, «ثبّتي عمود
التاريخ», through `table_create` / `table_change` `pinned`, `ROW_NUMBER` «#» back to the number; with
none, the key field when its name is plainly a name or a title, `_NAMING`, `tables._pinned`, also
read so for a table made before it; a pinned field dropped leaves the number; on the routes and in
a page's table piece's data, 9 Dec 2026), `next_field`, `version`, `history` (the last `SCHEMA_HISTORY` 20 versions of name and fields),
`rev`, `rows`, `lang`, `deleted_at`/`expire_at`) and `sandy_table_rows` (`table`, `values`
`{field id: value}`, `text`/`text_key`: the key field's value, written by the store). Five types
(text, number, date, choice, rating); every value goes through `clean_value` (Arabic digits,
the field's unit, dates read by the code alone, `when.parse_day`, a choice by exact or contained
match and a near one only named, stars), refusals are `TableError(code, slots)`, said through
`lang` `table_<code>` and carrying a `kind` (bad_type, limit, not_found, exists, guess, busy).
A field's id (`f1`…) never moves and is never given again (a change of the name or fields
is written only over the `version` it was read at, else `busy` and nothing written, so two at
once never hand out one id): a rename touches no row, a dropped
field's values stay on the rows. Every write is `_base.write`, and `tables.written` runs inside
its transaction (`_base.write` calls it for these two collections): the table's `rev` one up,
its `rows` counted, a soft-deleted table's rows marked to expire with it (and back with it on
an undo), and a silent push `{"sync": "tables"}` (`schedule_sync`). `_base.undo` takes both
collections. Events of a row carry `table` (`events.add`), and the table's own bookkeeping
(`rev`, `rows`, keys, `history`, `updated_at`) is in `events._INNER`. Reads are one function,
`select` (the table read whole, `TABLE_ROWS_MAX` at most, filtered, sorted, cut or summed in
Python, the same on mongomock and Atlas), its spec checked by `clean_query` (fields as their
ids): what the tool, the routes, a task's check and phase four's pages all ask. `restore` steps
back from the newest change in the log (`events`, 90 days; the table's making is no version),
through the one write, one step further each time (`restored` pointer), until something new
changes; a step is one request (an event's `turn`), whole. `references(table, field)` names the tasks whose check reads it; `export_csv` is UTF-8
with a BOM, and a text cell a spreadsheet would run (`=`, `+`, `-`, `@`, tab, CR first) goes out
behind a `'` (`_cell`; a number stays a number, a minus and all). Limits in `config.py` (`TABLES_MAX` 30, `TABLE_FIELDS_MAX` 25, `TABLE_ROWS_MAX`
5000, `TABLE_ROWS_TOTAL_MAX` 20000, `TABLE_ROWS_PER_CALL` 50…), checked before any write; a
table waiting its seven days is not counted. A step back (`restore`) or an undo (`_base.undo` → `undo_room`) that would
bring back a dropped table with its rows, or rows taken away, past a limit is refused the same
way before it writes (`_room`: `limit_tables`, `limit_rows`, `limit_total`), and one that
brings a table back, or names it again, under a name a newer live table took is refused as
`exists` (409 on the routes), not busy; the chat's undo says
it, `/api/undo` answers 409, a regenerated reply's writes then stay. Values are not sealed, like a list's (owner,
6 Dec 2026).

**His pages, on his tables** (`blocks/boards.py`, phase four, 9 Dec 2026, behind the `boards`
switch; the page's row and its versions there, its description checked in `board_spec.py`, worked out
when opened in `board_view.py`, its buttons pressed in `board_press.py`): a page is a description (`spec`: `schema` 1, `title`, `icon` from `BOARD_ICONS`,
`pieces` `[{id p1…, type heading|text|stat|table|list|chart|rating|button, …}]`) checked whole by
`clean_spec` (an unknown key or type at any level refused, a blank one known elsewhere dropped,
every text cut to its limit, a table and its fields found by name and kept by id, conditions
through `table_query.clean_query`, a button's tool only from `BUTTON_TOOLS` and its args checked against
that tool's own schema, `{row}` only on a row button; `BoardError` codes said as `board_<code>`).
Where-values stay as he said them, so «week» is read again each time. Sources are a table, a
task's results (`notify.of_task`) or his spending (`period`, `by` category | day). Three
collections: `sandy_boards` (`title`, `name_key` unique among his live pages, `spec`, `current`,
`next_version`, `next_piece`, `sources`, `rev`, `lang`, `deleted_at`/`expire_at`),
`sandy_board_versions` (`_id` `<board>:<n>`, the spec, `reason` new | edit | screen | restore,
`restored_from`; `BOARD_VERSIONS_MAX` kept) and `sandy_board_presses` (one row a press by the
phone's id, its state running | held | yes | no | let_go | done | refused, the held call and
outcome; TTL). Writes are `_base.write` (`boards.written` keeps the versions' expiry with a
soft-deleted page, the push `{"sync": "boards"}`), and an undo never gives a version number
twice (`undo_before` keeps `next_version`/`next_piece`, bumps `rev`). `resolve` reads each table
once (`_Reads`, `table_query.select(rows=)`), a piece that cannot be filled gets its sentence in his
language (`table_gone`, `piece_gone`, `task_gone`, `tables_off`…), never the whole page failing;
`stamp` hashes the page's `rev`, the language, the tables switch, each table's `rev`, each task's
last result and the spending's last event (with the day). `press` runs the button's call through
`tools.execute` as the app (`TurnCtx(source="app")`, a trace with source `board`,
`changes.recording`), once per press id; a tool that asks keeps the press `held` and `answer` runs
the very call asked about once (claimed atomically), a yes past `HOLD_S` 300 lets it go. Limits in
`config.py` (`BOARDS_MAX` 20, `BOARD_PIECES_MAX` 20, `BOARD_BUTTONS_MAX` 8, `BOARD_SOURCES_MAX` 5,
`BOARD_SPEC_BYTES` 16 KB…).

### 2.13 `app/brain/`, file by file

| Module | Holds |
|---|---|
| `loop.py` | `run_turn`: held action → fast path → context → model/tool loop → future-self delivery → STM save |
| `loop_steps.py`, `loop_held.py` | a turn's model and tool steps (at most `MAX_STEPS`); what an answer does with a held question |
| `model.py` | the model call (Azure via `chat_fn`, then OpenAI direct), streaming, the stream hooks |
| `tools.py` | the tool table (JSON schemas from `kinds.KINDS`), `declarations()` for Gemini Live, `execute()` |
| `surfaces.py` | since 20 Dec 2026, one line for each route the server has: the tools that do it from talk (`TOOL`), read without a tool (`STATE`), or why it stays in the app (`APP_ONLY`: the phone's hardware, a typed secret, no undo, a safety line on his own screen, or not his action). `tests/test_every_app_action_has_a_surface.py` fails on a route with no line, a line with no route, and a named tool that is missing or not offered in the chat, on the app's call and on the robot's; `scripts/feature_surfaces.py` writes the readable table |
| `tools_blocks.py` | `remember` and `log_update` (each with the `day` it was on, `when.past_day`, or read from his line for that one thing of it, `when.day_of_thing`: an expense is at that day's rate), `undo`, `list_add`, `list_update`, the deletes |
| `tools_recall.py` | `recall`, `summarize`, the row shapes the model sees, what a task watches of the log |
| `tools_schedules.py` | `schedule` (a reminder, a message to his future self, a device on a timer), `schedule_update` |
| `tools_world.py` | `device_control`, `device_state`, `scene_apply`, `scene_save`, `scene_delete`, `room_restore`, `web_search`, `weather`, `image` |
| `tools_photos.py` | his album (`features/photo_album`): `photos_find` (by words, album, group, or his newest; a group his words name brings its photos), `photo_look` (one photo by id, read by the vision model for her question), `photo_keep` (photos he sent in the chat, or the picture she drew, copied into the album, once each), `photo_group_save` / `photo_group_delete` (a group with his story, chat or album photos, made or changed at once), `photo_change` (since 20 Dec 2026: the viewer's `rename`, `move` to another album or none, and `delete`, which waits for his yes and removes the row and its file through `photo_album.delete_photo`). A chat photo's id is in his turn's text and in memory (`loop._user_content`, `_remembered_line`), so a later turn can keep it while the attachment lives (30 days). Offered to every account while the album store is up. Since 15 Dec 2026: before, the album was the app's alone and the log kind `photo` (removed) was read by `recall` but written by nothing, so a photo he added never reached her |
| `tools_receipts.py` | `receipt_save` (since 25 Dec 2026, in the `photos` group, so a photo in the message sends it): a receipt he sent as a photo in the chat, one expense on its own day, named by its shop. `features/receipts` reads it in one paid look (`background.call("receipt")`, counted in the turn's trace, `READ_SIDE` 1024 px, `READ_S` 40 s) and the code decides: the model copies every amount at the foot with its label, and the total is the one those bear out (`total_of`: the cash handed over is told by its label and its change, and what does not fit is asked about), three printed numbers are a day by the code (`day`: day first, month first in dollars, only a day of the last year), nothing is summed. What is unclear (`needs`: total, currency, date, one at a time) is asked in our own phrase (`lang_receipts`), and his answer comes back as an argument with the same photo; the reading and what he said are kept on the attachment (`receipt`: `{v, of, reading, said}`, thirty days with it), so no photo is paid for twice. A number, a day or a currency is his only when his line says it, or when it answers what was asked (`said.asked`, `_his_words`): anything else the model adds is dropped. The expense keeps `lines`, `tax`, `discount`, `currency` and `receipt`, the marks that tell it again (`receipts.marks`: the photo's bytes; its total and day with its hour, number or shop): the same receipt, and a bill that shows as unpaid, wait for his yes; a refund is not recorded; a photo that is no receipt is hers to talk about. Every line is asked for (`lines`, 60 at most): a name that cannot be read is empty and its price kept, what is sold by weight or volume has its `unit` (`g`, `kg`, `ml`, `l`) and never reads as a count, and `lines_rest` is what of the total the lines do not show; a small photo is enlarged first (`photo_album.sized`). Its money follows the rules of `currency.py` below, at the rate of the day it was bought; what it came to in his own words is taken over a rate. One that prints no currency is counted in his own, and she says so; one printed but unreadable is asked about. Undone like any expense. Its lines are given back by `recall` for three rows at most, never in a period's rows or sums |
| `prompt_rules.py`, `prompt_lines.py` | the rules the prompt gives her, one text each; how one row of his is written for the model |
| `context_state.py`, `context_memory.py` | «وضعه هلأ»: what is on his plate now; what of his memory is close to a message |
| `context.py` | the system prompt, steady parts first so the provider can cache the prefix: persona, rules, the channel line (chat: written, emoji welcome; voice: heard, no emoji), profile, facts, open state, related entries, the clock, what his tasks found that he has not seen («صباح الخير»: `untold_results`, at most `RESULTS_TOLD`, as data and as a must, after the clock since its greeting rule was read past it; in the chat only, never a call, only with the `tasks` switch; `loop._answer` marks them seen once a reply went out, not after a failed or stopped one), and last the reply language (this message's, Arabic or English, decided in code) |
| `past_turns.py` | the conversation as the chat's model is given it; what was said before he last changed her dialect comes as one record, not as her own turns |
| `persona.py` | `build_effective_persona`: tone (custom instructions or `SANDY_PERSONALITY`), dialect preset, then the language, no-promises and anti-injection rules, then `SANDY_IDENTITY_LOCK` last. `dialect_line`: his dialect as the last word on it, at the end of every prompt that writes Arabic for him (the chat's changing part, the call's text after the recent turns, a summary, the morning line, the week, a photo); `spoken_arabic` names it in the prompts written in English (tasks, jobs, listening, the browser). A new writer takes one of the two |
| `stm.py` | short-term memory and the cross-channel read |
| `confirm.py`, `pending.py` | held actions: the question, the yes/no resolver, the pick-by-number, the lifecycle and the store |
| `voice.py` | the voice session's tools: `declarations()` (+ `confirm`, read from his heard words only), `dispatch()`, the C10 marks |
| `fast_path.py` | the model-free device command (C8b) |
| `honesty.py`, `language_guard.py` | what a reply may claim (C10), and that it is in its message's language |
| `lang_connections.py` | what is said of his outside services, merged into `lang.PHRASES` |
| `lang.py`, `lang_*.py`, `reply_length.py` | every sentence the server says itself, in both languages (the hub's own in `lang_hub.py`, what is outside her in `lang_world.py`); how long her replies are |
| `quick_answer.py` | when a tool's own sentence is the whole answer, with no second model call (§2.3) |
| `tool_order.py` | which calls of one step may run together, and which wait for one before them |
| `tool_groups.py` | which of the offered tools a chat step is sent (§2.3) |
| `parts.py`, `step_lines.py` | the pieces shown under a chat reply (`chat_parts`, §2.9); what she is doing now, in one line (`live_status`, §2.4e) |
| `stops.py` | a reply stopped midway from the app |
| `features/conversation_titles.py` | a conversation's title: its first line at once, then a short one from the model in the background |
| `features/threads.py` | a deleted conversation takes her memory of it, its summaries and its held question; a turn that ends after its conversation or account was deleted writes nothing (`threads.there`) |
| `currency.py` | an expense's currency, by talk, by call or from a receipt: taken only when his line names it (`named`: its code, its sign, what people call it, a slip of the spelling too) or answers the question; an amount his line says in a currency the call left out is not saved until it is told which (`unclear`), nor is one that is no amount; with none chosen nothing is saved and he is asked (`needs: his_currency`), and the first he names is his own from then on, said once with the word about travelling; `told` is how the money is said, in both currencies when there are two. The money itself is `features/money.py`: an expense's `amount` is always in his own currency, and one paid in another keeps `paid`, `paid_currency` and the `rate` of its day; with no rate the `amount` stays out (and out of every sum) until `settle` finds one, never guessed. Changing his currency works every value out again from what he paid; an expense from before a currency was asked for has none and stays as it is. `features/rates.py` reads the rates (Frankfurter, central banks' published ones, free, no key: two codes and a day are all that leaves) |
| `budget.py` | the month's spending against his limit, told once an expense is saved (`remember`, `receipt_save`), and a period's sums in his currency (`spent`) |
| `categorize.py` | an expense's category from its words when nobody picked one |
| `job_runner.py` | one background job's run (§2.4e) |
| the other `tools_*.py` | one module a feature, each tool in §2.4's table or its feature's section |
| `matching.py` | the row-name normaliser and the exact → whole words contained → guess (part of a word, fuzzy) ladder |
| `when.py` | `when` / `due` / `since` / `until` / `period` parsing |
| `future.py` | due messages to your future self |
| `summary.py` | `/api/summary`: the `summarize` rows written up in one call |
| `ctx.py` | `TurnCtx`: what a tool knows about its turn |
| `responses.py` | the chat on Azure's Responses API, behind `responses_api`; chat completions when it fails |
| `router.py` | which model takes each chat step: the light deployment for small talk (`small_talk.py`), the big model for everything else |
| `essentials.py` | the chat's step and a call's tools once the month's allowance is used: the light model, the few tools that matter, and the note that says so |
| `arabizi.py` | Arabic written in English letters, known and answered in Arabic |
| `said_with.py` | the pictures and files a message came with, and what is remembered of them |
| `sources.py` | the sources under an answer: only pages that were read |
| `lang_small.py` | more of `lang.py`'s sentences, and things counted in Arabic |
| `hard_talk.py` | a message that plainly says he does not want to live, and what its reply always says |
| `refusals.py` | a turn a content filter lets no model read: asked again without the conversation before it, else answered in words of ours |
| `task_diff.py` | what changed between two reads of a task's check, computed by code, the same for any source: rows by id (else link, device, name, title; a search result's snippet is no change), paragraphs, numbers before and after (a row count is the rows' own news); `template` tells a simple list's change with no model («انضاف «رمان» لـ«قائمة التسوق»», ««بطيخ» صار تم»), the list by the name he sees in his language (`list_name`: the kinds' label, a project by its own name, never «shopping»); `faithful` holds back a message the model wrote that names a row that did not change (one the code wrote tells only the difference, and a list or a site may be called as one of its rows is). Since 30 Oct: the model once named what only entered a thirty-row window («انضاف ليمون» when «رمان» was added) |
| `task_runner.py` | a due task's run: the probe (one read tool; a web search's raw results, `research.web_results`, never a model summary) and its fingerprint first (the check reads whole, `TurnCtx.whole`, never the chat's thirty rows; on his yes it reads once at once, `task_runner.start`, keeps that as where it starts, `last_seen`, and for a check on the log where the log is, `cursor`, taken before the read and kept even when the read fails, with no email, and her reply says it started and how things are now, `task_diff.describe` («21 لسا و11 تم: موز، ليمون…», `task_started`; `task_started_blind` when the check could not read, and then its first run at its time only keeps where it starts), its next run a whole interval later; then, for a check on his own data (`_FROM_LOG`: `recall`, `summarize`), what happened is read from the log since its `cursor`, its sealed words opened on the server (`events.opened`), and only the events of what it watches (`tools_blocks.log_scope`: a summary's focus and period, a recall's kind or list and words; a check that watches nothing in particular never reads the log and compares two reads, `_scope`; `task_diff.from_events`, each row with its words, `events.label`), only its numbers from the read; a task with no cursor made before `LOG_FROM` (1 Nov 2026) moves to the log quietly (its first run on it only sets the cursor); one made since reads from where the log was as it was made (`made_seq`, the log's own count kept by `tasks.add`, since 4 Nov 2026: a time cannot order two writes of one millisecond, and CI failed on either side of it; `events.seq_at` by its time only for a task saved before); a task whose last run (`ran_at`) is older than the log keeps (`events.KEEP_DAYS`, a long pause) starts afresh from now and says so (`task_restarted`), never telling a log with a hole in it; once a day (`AUDIT_EVERY`) it is checked against a full read: a row changed since the last one with no event in the log is an error on the run's trace row, compared only as he changes it (`_his`: a schedule's time and state, which move as it rings and repeats, a message to himself opened on delivery, and a schedule leaving the pending ones are never compared; times as the instant they are, so a new time zone is no change) (`_audit`, `trace_store.note_error`; a background row is written for an error too); for anything else (a search, a page, a price) `task_diff.compute` against `last_seen`, kept for each task after every run; the model is handed only the computed change, `task_diff.shown`, and a message it writes is checked by `task_diff.faithful` before it goes) (of what the data says: `task_diff.MOVES_BY_ITSELF`, a device's last seen or a period's end, left out, and lists in one order; of a web search, each result's title and link alone, `_WEB_KEPT`, the snippet shown to the model but never compared), the run ending there when nothing changed (no model call, no message); then the model with the task's own tools (`tasks.step_tools`, `MAX_STEPS`), told today and his clock and zone (`_clock`, in both prompts), answering what is worth telling or `NOTHING`, one review (`task_review`), and `notify.deliver` (the minute runner, not the task's run, hands the channels what they hold); `FAILURES_TO_STOP` (3) in a row pause it and say so (a service or site that is down for now, `_PASSING`, only once down for `PASSES_IN`, an hour), a tool that answers it could not read is such a failure, never news; a task stopped, paused or deleted as it runs tells nothing, `_still_his`; one whose skill is off or gone says it ran without it, what it saw is kept only after its news is, and a resume (`tasks.resume`, by talk or the app) counts them from zero again; only with the `tasks` switch; never a sound (the runner fires `task` before any ring) |
| `batch.py` | Azure's batch jobs at about half the price: off unless `SANDY_BATCH_DEPLOYMENT` names a Global Batch deployment, for SCHEDULED work only; a task that is not urgent submits its model step and a later run collects it before the review, both through `background` (`call(as_batch=True)`, `collect`; `tests/test_background_callers.py` refuses a call to this module from anywhere else); a job that failed, or a submit that did, goes the ordinary way in the same run and is no failure of the task |
| `background.py` | `call`: every model call outside a reply's own loop, the one place a limit or cost cap goes; the deployment per kind of work from `SANDY_BACKGROUND_MODELS` (the chat's own by default, but the big one, `SANDY_RESPONSES_DEPLOYMENT`, for a receipt: the chat's own made up the names of its lines); every call names its `priority`: DIRECT (a time read, a web summary, an image's answer: in the caller's thread, never behind the shared pool, never a batch), BACKGROUND (summary, title, tags, category, daily nudge), SCHEDULED (a task's steps, the only kind `may_batch`); a batch is submitted by `call(as_batch=True)` while `batching` allows it and read by `collect`, its tokens in the run's trace; each call is marked with its kind of work (`trace_store.doing`) |
| `takeback.py` | a call that would take back what the same turn did (3d), refused to the model |
| `tools_browser.py` | the browser's tools behind its switch: `page_read`, `page_fill`, `page_browse`, the emergency stop (§2.4b), and `browser_logins` (since 20 Dec 2026: the Sites screen's `list`, `sign_out` and `forget_host` from talk, the safe direction only; a level is raised and a sign-in kept only from his own session on the screen, `browser_sites.set_level` refusing any tool) |
| `browser_guard.py`, `browser_gate.py`, `browser_llm.py` | what stops the browser on a page; the network gate of a fill; the model call browser-use's steps are answered with (§2.4b) |
| `browser_gate_urls.py`, `browser_gate_js.py` | what the gate reads in an address; what runs in every page before its own scripts |
| `form_map.py`, `fill_values.py` | a form read once and filled at once; what a fill may write, only his own words (§2.4b) |

The speaker gate (`SANDY_REQUIRE_SPEAKER_AUTH`, §3.2) guards the brain's
destructive voice calls (`speaker._is_sensitive_call`).
The gate is read once per session, on a pool thread beside the instruction build
(`speaker_gate(user, channel)` in `_live_session`'s gather), and handed to the audio loop
(`verify`) and the reply loop (`gate_on`); nothing on either loop reads the voiceprint again.

### 2.14 Monitoring: what already reports (24 Dec 2026)

What tells anyone the server is unwell, read from the source before anything was added. There is
no second system: the monitor below is built on these.

| Source | What it says | Where |
|---|---|---|
| Sentry | every `logger.warning` and above becomes an event (`LoggingIntegration`, `event_level=WARNING`); nothing calls `capture_*` itself. Off without `SENTRY_DSN`. `before_send` strips frame variables, request bodies, cookies, query strings, secret-looking headers, breadcrumb text past its `[tag]`, and `logentry.params` and `formatted`. Not sent: a socket's normal end under gunicorn (flask-sock's StopIteration), the browser library's own lines, and a content filter's refusal, whose text says what a person wrote about. A check that did its work (`honesty`, the call's language, a fill's gate) logs at INFO | `integrations/error_tracking.py` |
| `/health` | public, no auth: a Mongo ping and, on the worker that leads the schedulers, the age of each tick against `schedule_runner.STALE_AFTER_S` (reminders 120 s, schedules 15 min, tasks 60 min). 503 when either fails. Models, voice, the browser and push are not in it | `api/server.py` `health` |
| The logs | one format (`bootstrap.configure_logging`), and a record factory (`install_redaction`) that takes out what `utils/redact` knows by its shape: a secret an address carries, an email, a bearer or signed token, a push token, a phone number with its country. Sentry's `before_send` runs the same over an exception's text and a line's format. Heroku keeps them; nothing reads them for the owner | `bootstrap.py`, `utils/redact.py` |
| Circuit breakers | the chat model and its fallback, Responses, Gemini TTS, Exa, weather: CLOSED, OPEN, HALF_OPEN in memory, a warning on the way to OPEN | `utils/circuit_breaker.py` |
| The robot's events | per account, thirty days: `boot`, `crash`, `status` (a part going wrong and back), `wifi`, `call`, `radio`, `update`, and the server's own `offline` and `online` as the control link closes and opens. A board that dies with no close is only `last_seen` going old (`node_store._is_online`, 45 s) | `features/robot_events.py`, `features/node_store.py` |
| `/api/diagnose` | one account's robots, their links and `last_seen` | `api/devices_api.py` |
| The nightly backup | a GitHub Actions run; a failed one emails the repository owner (GitHub's default). Nothing reaches the server | `.github/workflows/db-backup.yml` |
| Background jobs | `sandy_jobs` rows end `failed`; the schedule runner's ticks are only their times | `features/jobs.py`, `services/schedule_runner.py` |
| Push | APNs, idle until its four settings are there (§2.11); no alert kind, nothing sent once | `services/apns.py` |

**The monitor** (`features/monitor.py`, collection `sandy_monitor`) reads those and watches six,
`WATCHED`; nothing else alerts:

| Watched | Failing when |
|---|---|
| `model` | the chat model's own breaker (`openai`) is not CLOSED (`circuit_breaker.states`, every breaker by name): a HALF_OPEN probe is not solved yet, and an OPEN one with no chat since stays failing until the next chat goes through |
| `voice` | `FAILS_IN_ROW` (3) calls in a row could not open the voice model (`monitor.note`, from `voice_ws/session`; one that opens clears it) |
| `browser` | three sessions in a row Steel would not give for being down: no answer or a 5xx (`steel_client.create_session`, `SteelError.status_code`); its own limit of sessions (a 4xx) and no key are not failures |
| `jobs` | `schedule_runner.health` says a tick is stale, on the worker that runs them |
| `backup` | the night's mark is older than `BACKUP_STALE` (26 h). The backup workflow writes it after its restore check passed (`scripts/db_backup.sh mark`, the script's one write to the live database, `{_id: "backup", kind: "mark", at}`); never marked is not failing |
| `robot` | a paired robot not heard for `ROBOT_GONE` (10 min), heard within the last day (`robots_gone`, on the `last_seen` index of `sandy_nodes`) |

The database is watched apart: a server that cannot reach it can neither read whom to tell nor
keep an alert's row. `/health` answers 503 (a failed ping), so the check from outside emails the
owner; the tick pings first, and while the ping fails it keeps only the time it first failed, in
memory (`_database_answers`, `_db_down_since`), and reads nothing else. When the ping answers
again the owners get one push, «the database was down», with how long. The rest (every breaker, the
robots' crashes in a day, whether push and Sentry are on) is in the one report,
`GET /api/owner/monitor` (owner only, 404 for anyone else; read by hand, so it never asks an app's
version, `compat.NOT_THE_APP`): states and counts, never an account,
a robot's id or anyone's words.

**Alerts** (`monitor.tick`, every `TICK_MIN` (2) minutes on the schedule runner's scheduler): one
row an alert in `sandy_monitor` (`_id` `alert:<check>`, or `alert:robot:<node_id>`; `{kind:
"alert", what, to, open, since, told, solved_at}`, and `user_id` on a robot's, so deleting the
account erases it), opened by a compare-and-set (`_open`: an upsert on `open != True`, a
duplicate key is "already open") and closed the same way (`_close`), so a problem is one row
until it is solved, which for voice, the browser and the model takes one that worked since the
server started. `told` is set once a phone took the push; an open row no phone took yet (the
switch off, no APNs, no token) is tried again every tick, and «solved» goes only to a row that
was told. A robot unpaired or paired to another account while it was gone is closed with
nothing said. The server's checks go to `SANDY_OWNER_ACCOUNTS` only; a robot's to the
account it is paired with only, and it is solved when the robot is heard within
`node_store.PRESENT_WITHIN` or is nobody's. The push is `apns.send` with `{"kind": "alert",
"what"}` and a fixed sentence from `monitor.SAY` in the account's language (both languages, the
same slots, `tests/test_monitor_alerts.py`); «solved» carries how many minutes it lasted. Behind
the `monitor_alerts` switch, off by default. A new alert waits for the end of the account's
quiet hours (`notify_prefs.push_rule`; `told` stays false, so the next tick after them tells it
if it is still open: a robot off all night is told in the morning, one back by then never);
«solved» in them comes silently. Without APNs the row still opens and closes and the report says it; the app opens an
alert push on Today, like any kind it does not know.

**From outside** (`.github/workflows/uptime.yml`, `scripts/uptime_check.py`, stdlib only): every
15 minutes GitHub asks `/health` up to three times, 20 s apart; healthy is 200 with `"ok": true`.
One email to `SANDY_ALERT_EMAIL` when it goes down, nothing while it stays down, one when it is
back with how long. What was told is a state file kept in the newest Actions cache
(`uptime-state-<run id>`). The mail settings are the server's own names (`SANDY_SMTP_*`,
`SANDY_EMAIL_FROM`), as repository secrets. A down email that could not go fails the run, so
GitHub's own failed-run email is the fallback. Nothing sent or printed carries the address, the
answer or a password. `tests/test_uptime_check.py`.

**Nothing private** reaches a log line, an alert or the report: what has a shape is taken out as
each line is made (`utils/redact`); a person's words are held back by the gate's
`server: nothing private in a log line` (`scripts/gate/logs.py`), which fails a logger given a
value named as private and is proven by a planted leak in `tests/test_gate.py`; the alerts and
the report are fixed sentences, states and counts (`tests/test_monitor*.py`).

**Turning push on.** Production logs `APNs not configured, push delivery idle: missing <names>`
(`apns.missing`, the names only) until all four are set: `APNS_KEY_P8` (the .p8 file's text, a
literal `\n` for each newline is fine, or a path), `APNS_KEY_ID`, `APNS_TEAM_ID`,
`APNS_BUNDLE_ID` (`com.sandy.SandyApp`). The app side is the `aps-environment` entitlement,
left out while the app is signed by a free personal team, which cannot issue it (commit
`0adcac7f` still has it, with Apple sign-in). It takes the paid Apple Developer Program. A
build run from Xcode gets a sandbox token, so the server needs `APNS_USE_SANDBOX=1` while the
phone runs such a build; TestFlight and the App Store give production tokens, with it unset. The
wrong host answers `BadDeviceToken`, which the server takes as `gone` and deletes, so the phone
registers again only when the app next starts.

---

## 3. The voice path

The highest-value and most intricate part of the system. `app/api/voice_ws/`.

```
robot mic (I2S)
  → firmware sandy_voice_mic.c, sandy_voice_hear.c, sandy_voice_tx.c
  → wss://…/voice
  → voice_ws/routes.py        the sockets, and this worker's places
      ├─ handshake.py         HMAC handshake, ±30 s anti-replay
      └─ session.py           one call: its start, resumes, limits, clocks and end
          ├─ live_dial.py     opens Gemini Live: the models tried, their settings, a refusal
          ├─ device_reader.py his frames off the socket
          ├─ turn_detector.py VAD: measured (adaptive) RMS floor + silence + minimum utterance
          ├─ speaker.py       CAM++ speaker verification (sherpa-onnx, local)
          ├─ tools.py         the instruction (persona, profile, facts, recent turns)
          │                   and the brain's tools (brain/voice.py), same as chat
          ├─ live_relay.py    each response of Live, read and acted on
          │   ├─ spoken_turn.py  his words and hers of the turn, and their language
          │   ├─ playback.py     her audio out: paced, held, cut, or to his robot
          │   ├─ listen_mode.py  listening mode on the call (listen.py)
          │   └─ tool_rounds.py  the tools she calls, beside the relay
          ├─ carried.py       what one connection to Live hands the next
          └─ memory.py        writes the turn into short-term memory (brain/stm.py)
  → Gemini Live
  → audio back → speaker + amplitude-driven lip-sync
```

**Her face follows what she says** (`voice_ws/face.py`). As her
transcript streams in, `face.mood_of` reads its mood from words (no model call) and on the
robot's call the server sends `{"type":"mood","mood":"<name>"}` whenever it changes; on every call
`end_turn` carries
the mood of the whole reply (`"mood"`, `happy` when nothing stands out) for the face she
keeps a moment after speaking. The names are the firmware's `MOOD_MAP`
(`sandy_face.c::face_mood_by_name`, shared with the control link's `mood` command;
`tests/test_voice_face.py` pins that). The board (0.11.6 on) talks with the latest
`mood` frame's face (happy until one comes), and once playback ends holds the
`end_turn` face for `AFTER_FACE_MS` (2.5 s) before listening again; a barge-in drops
both. Firmware that predates it ignores both frames. The app (since 29 Dec 2026) keeps the
`end_turn` mood for four seconds once the reply has played (`GeminiLiveManager.moodAfter`).

**A scene of real work** (`voice_ws/scenes.py`, 29 Dec 2026): `working` carries
`"scene":"searching"` while a search runs, and `end_turn` carries `"scene":"reminder_added"` or
`"reminder_done"` when a tool of the turn did that and worked. The app's call screen plays it: the
search at once, the other two once her reply has played (`GeminiLiveManager.scene`), so a scene never
delays or covers an answer; her next words end it. The names are the pose table's
(`tests/test_voice_relay.py` pins that). The robot and older apps ignore the field.

**While a tool runs** (a search, a picture), the server sends `{"type":"working"}` to the
device at once and every `_WORKING_EVERY_S` (3 s) until the tool calls return: the app shows a
line, and the robot keeps the call open on each (`VOICE_WORKING_MAX_MS`, 60 s, at most), since
its eight-second idle limit used to close a call before a slow tool's answer.

**Her voice from the robot on the app's call** (`robot_voice`, his «reply on the robot» switch,
§2.4f, 20 Dec 2026). `playback._Playback.robot_route` reads `robot_voice.route` at the call's start,
after each of her turns, and after a tool round that ran `settings`; while it names a robot,
`paced_send` hands her audio to `robot_voice.push` instead of the phone (the robot's socket paces
it) and holds that socket open `_ROBOT_HOLD_S` (60 s) past her last words, let go when the call
ends. The app is told `{"type":"robot_voice","on":true}`, or `{"on":false,"why":…}` when his
switch is on and no robot can speak (her voice then plays on the phone as before); with the switch
off nothing is sent. A cut (the app's barge-in, Gemini's `interrupted`) calls `robot_voice.cut`,
so the robot drops what it holds. While the robot is, by estimate, still speaking
(`robot_voice.speaking`: what it was given, plus its open time and one-second cushion), the app's
microphone reaches Gemini as silence (`_without_her_echo`): the phone's echo cancelling knows
nothing of the robot's speaker, and her own voice heard back would open a turn and cut her off. So
he cannot talk over her on such a call; he speaks once she is done. The robot's own call is
untouched.

**Not every voice is a turn** (`voice_ws/noise.py`, the robot's call, in any language): a voice
under `NEAR_FACTOR` (40%) of his own level in this call (the median of his last turns) is far
talk or the TV and opens no turn, so nothing reaches Gemini and the quiet clock runs on. A turn
that was quiet (under 60%) or very short (under 400 ms of voice) is `suspect`: her reply is held
until its transcript shows it is not a recogniser's stock phrase for noise («¿Qué?», «Gracias»,
«شكرا على المشاهدة»); when that phrase is the whole turn the reply is never played, the turn is
not kept and the quiet clock is put back. Gemini Live gives no confidence or no-speech
probability for its transcript, so none is used.

**She speaks Arabic or English, nothing else** (`voice_ws/speech_lang.py`, Dec 2026). The
native-audio models choose a reply's language from what they heard, and a weak or noisy voice
was heard as Spanish or Chinese and answered in it. Three layers, no model call among them:
`speech_config.language_code` is the user's language (`ar-XA`/`en-US`, from `lang.for_user`);
Google documents that the native-audio models (every candidate in `_config.py`) choose their
own language and do not take it, so it only binds a model that honours it, and a model that
refuses it (a 1007 naming "language") is dialled again without it and remembered
(`_config.remember_refusal`, as for thinking, on the pinned model's `sandy_runtime` row, so a restart
does not dial the refused setting again). `speech_lang.RULE`, in both languages, heads
the call's instruction (`tools._system_instruction_body`, cache rev 5): only Arabic or English,
his language, Arabic by default, and when unclear Arabic and a request to repeat. While she
speaks, `speech_lang.cut_now` reads her streaming transcript: once its first `CUT_MIN_WORDS` (4)
words read as a third language, the rest of that reply's audio is dropped, the device is sent
`interrupted` (`playback._Playback.cut_reply`, the same cut as the robot's barge-in), the reply is not
kept, and at the turn's end `speech_lang.redo` asks her (`turn_complete=True`) to answer his
words again in his language; that second answer is never cut itself. Nothing waits on the check,
so a reply in Arabic or English plays as fast as before, and the audio runs up to
`_OUT_AHEAD_MAX_S` ahead, so most of a wrong reply is still in the device's buffer when it is
dropped (15 Dec 2026). Each reply's end logs how far ahead of the device's playback its audio
went, on the server's own clock of that playback (`_pace_line`, 23 Dec 2026): `reply sent ahead of
playback: least Xs, most Ys, ran dry N times, P pieces`, the least counted from its second piece;
with the board's own numbers in the call's end event (§4 `sandy_events.c`) it tells a late server
from a slow link. Measured only; the cushion is not tuned from it yet. At each turn's
end `speech_lang.is_foreign` reads her transcript (a third script, accented Latin, or common
Spanish/French/German words, over 30% of the words): a reply in a third language is logged and
the next turn gets `speech_lang.steer` as a context note (`send_client_content`,
`turn_complete=False`, so no reply of its own). His words are kept as heard; a turn heard as a
third language does not move the call's language (`spoken_in` keeps the last one).

**A long call keeps its talk** (`live_dial._compression`, 24 Dec 2026). Context compression is on
(an audio session dies at fifteen minutes without it), and Gemini's sliding window never drops the
instruction or the tools' declarations. So both limits start from that fixed part, counted from
the call's own instruction and tools (`_CHARS_PER_TOKEN`, 2.5, on the low side): a cut comes at
fixed + `_TALK_MAX_TOKENS` (16,000) and keeps fixed + `_TALK_KEPT_TOKENS` (8,000, about five
minutes of both voices). With fixed numbers (25,000 and 8,000) under a fixed part of 25,600 every
turn dropped all the ones before, and she asked again what he had just answered. Each session open
logs `context: about N tokens fixed, cut at T, K kept`; `scripts/voice_probe.py` with several
`--say` prints the context each turn reports.

**A call ends by itself on the server too** (`session._call_watchdog`), for the robot and the
app alike: `call_idle` after `SANDY_CALL_IDLE_S` (90 s) with neither a turn she understood (`understood_at`:
words in its transcript, not dropped by `noise`, so a TV in the room does not hold it) nor her voice, and `call_time_limit` at `SANDY_CALL_MAX_MIN`
(20 min). The deadline is set once per call, so a GoAway reconnect neither resets nor extends it;
the reason goes to the device as `{"type":"error","msg":…}` (the app ends its side with it and shows a
sentence, `GeminiLiveManager.errorLine`, a plain one for a code it does not know; `why: "restart"` has its
own, and `auth_fail` leads to the sign-in screen as a 401 does; the board logs it and stays unlocked).
**Voice has a daily allowance in minutes** (`metering.voice_seconds_left`): `SANDY_CALL_MINUTES_FREE`
(10) or, for a subscriber or an account named in `SANDY_OWNER_ACCOUNTS` (user ids; the account,
never the way it signed in), `SANDY_CALL_MINUTES_SUBSCRIBER` (60), counted in seconds on
the day's usage row (`usage_store.add_voice_seconds`). A call checks it at the start (none left →
`call_minutes_exceeded`), ends when it runs out, and adds its length when it ends; a robot's call
counts on its owner's account. A board nobody paired gets no call at all: `_live_session` answers
`{"type":"error","msg":"not_paired"}` before Gemini opens, and the board says so itself (status
`NOT_PAIRED`, part `IDENTITY`, a tone and a confused face), asking again on the next wake word. `/api/voice/tts` spends the same
minutes (the WAV's length) and answers 429 `call_minutes_exceeded` when they are gone.

### 3.1 The handshake contract

Firmware sends, on connect:

```json
{"type":"hello","device_id":"<id>","ts":<unix_ms>,"hmac":"<hex>"[,"kv":2][,"caps":["listen"]]}
hmac = HMAC-SHA256(key, device_id + str(ts))   # key = the board's own key when kv=2, else its first key (§4.8), else SANDY_WS_HMAC_KEY
```

Server replies `{"type":"auth_ok"}` (to a device it may add,
in the pairing window, a `device_key`) or `{"type":"error","msg":"<code>"}`. Error codes and what each
actually means:

| Frame | Meaning |
|---|---|
| `auth_ok` | accepted, start streaming |
| `auth_fail` | the HMAC did not match, or the JWT is not a signed-in account |
| `replay` | `ts` was outside ±30 s: the **board's clock** is wrong, not the key |
| `bad_handshake` | malformed hello |
| `auth_not_configured` | the server has no `SANDY_WS_HMAC_KEY` at all |
| `key_unknown` | signed with `kv` 2, but the server holds no key for that board (unpaired or revoked); the board drops its key and falls back to its first one |
| `not_paired` | after `auth_ok`: no account has paired this board, so no call opens (nothing is billed); the board shows `NOT_PAIRED` and asks again on the next wake word, no backoff |
| `server_error` | the server's fault, not the board's: a key record it cannot decrypt (`device_keys.KeyUnreadable`, a wrong or changed `SANDY_LTM_KEY`), any other failure on its side during the handshake (a database read), or no Gemini key. `bad_handshake` is kept for a hello that does not parse. The board keeps its key, is not locked out, and ends the call at once (status `NO_SERVER`) |

The `ts` must be wall-clock, so the firmware opens no session until SNTP has set the clock
(`sandy_clock.c`, started by `app_main`'s loop once Wi-Fi is up, safe mode too, where a signed erase is checked against it: the router first, then three public servers; never blocking). A wake word
before that gets a local cue and status `NO_CLOCK` (part `CLOCK`), shown on its own after a
minute unset. `replay` resyncs the clock and ends the call, with no ten-minute lockout:
that backoff is for the key refusals only.
Control messages are assembled whole (`s_rx_text`, 2 KB PSRAM) across frames and events
before they are read; a continuation (`0x0`) belongs to the frame type before it, so a split
text message is never played as audio.
A board whose network blocks the time servers takes the time from the Date header of
the server's own HTTPS answers instead (`clock_http_event`, since 6 Dec 2026).

Two ways in: a browser/app JWT (`{"type":"hello","token":…}`, any signed-in account;
another role is refused), then the device HMAC. With no `SANDY_WS_HMAC_KEY` a board's hello
gets `auth_not_configured`; there is no open mode and no plain-text secret any more.
Each signed hello is let in once (`sandy_voice_hellos`, a TTL index, so it holds across a restart
too): the same hello again is `replay`. A board prepared with a first key of its own is never let in
on the shared one, paired or not (`device_keys.factory_key`, §4.8). A paired board still on its first key is
let in only inside its enrolment window (`device_keys.enrolment_open`); otherwise it
gets `rekey_needed`, before any key is sent. Its owner re-opens the window
by typing the board's pairing code again in the app (`pair_node`'s «already ours» branch →
`open_enrolment`, a board with no confirmed key only: one whose memory was wiped while its key
stayed confirmed gets `rekey_needed` too, and takes the second way), or through
`POST /api/devices/<node_id>/rekey` → `device_keys.reopen_enrolment`, which also revokes a
confirmed key; the robot screen calls it (`RobotKeySection`, since 9 Dec 2026). Either way the board must say hello
inside the window. Socket messages
are capped at 64 KB, and the device buffer holds 8 s of audio by bytes. The log names
the caller from the last `X-Forwarded-For` entry.

Inside a call (since 6 Dec 2026): opening Gemini is bounded at 15 s and each send at
10 s; she does not think before speaking, said per model at each dial (`live_dial._thinking_for`,
8 Dec 2026): the 2.5 native-audio line gets `thinking_budget=0`, the 3.x line (`gemini-3.8-live`
refuses a budget with 1007) `thinking_level=MINIMAL`, any other name none, and a model that
refuses its thinking setting is dialled again without one (remembered on the pinned model's row, `_config.remember_refusal`); quota or a refused key stops the model walk (`live_quota`, `server_error`) and the
model listing runs off the audio loop, never offering a model made for transcription, translation or
robotics (`_NOT_A_CALL_RE`, since 23 Dec 2026). Tools run beside the relay, together when a turn
asks for several, each bounded by `SANDY_VOICE_TOOL_TIMEOUT_S` (25 s; a timeout answers
the model «unknown, don't claim it»), and calls Gemini cancels are never answered; one that
ran all the same is told to her as a note with no reply of its own (`voice_ran_unheard`: do not
run it again). While a round is out (`tools_out`) she counts as answering and only the full
barge bar (`_BARGE_MIN_MS`, 1.2 s of voice) opens his turn, since opening it makes Gemini take
the call back. While she is audibly speaking on the app's call (`live_state["app"]`) and his level
is known (`noise.near_level`), a short word is enough: `_APP_BARGE_MS` (250 ms of voice), and a
gap of up to `_HELD_GAP_MS` (250 ms) between his words keeps what was held instead of starting
the count again, which also stopped dropping the first syllable of a short answer (24 Dec 2026:
twenty seconds of talking over her story cut nothing). Her own voice through the phone's echo
canceller stays under `noise.NEAR_FACTOR` of his level and noise is not pitched, so neither cuts
her; the robot's call keeps the 1.2 s bar and its own `barge_in`; and her audio from before his turn closed no longer cancels the warm-up after it
(`_she_is_really_answering`; since 13 Dec 2026: on 10 Dec a scrap right after a task request
opened a turn on the bare 200 ms onset bar, the tool was taken back and she said «أنا معاك وعم
بسمعك» and nothing happened). A
board's `barge_in` sends `interrupted` and drops the rest of her reply at once. Her
audio runs at most 10 s ahead of playback, and audio that is not 24 kHz PCM is skipped.
A GoAway finishes the turn first, and never while a tool round is out (up to its
tool timeout), so the resumed session gets its answer. A drop with a resume handle reconnects (3 tries,
backoff, a reconnect dial that fails counting as one; a resume its model refuses for the handle, a 1007
or 1008 close or words about the session or handle, opens a fresh session at once, since 23 Dec 2026,
as a board's stale kept handle does; a quota, key or timeout refusal ends the call as before), and what the call carries over (`carried._Carried`)
goes on: his words not yet answered, what was done and switched for them, and the tool rounds still
running, whose answers are told to the session taken up (`voice_ran_before_drop`), which is from before
them. The device hears of it: `interrupted` when it cut her, `working` until she is back (a quiet
reconnect under 2 s says nothing), then `end_turn`. A switch whose outcome is not known (no answer from
the robot, a timeout, some of several: `unsure` in the tool's result) is not sent again for the same
request; one offline or refused is. A board back within 60 s takes up its session
(`voice_ws/resume.py`, since 13 Dec 2026: `sandy_voice_resume`, one row per account and
device holding only the handle, the model that made it and `until`, a TTL index, taken once and only by its
own account, a handle over 2048 characters or with no model not kept; since 23 Dec 2026 a resume, the
board's or a drop's, dials only that model (`_open_live_session(only=)`), never the model walk or the
listing, since a handle opens on no other model; kept as the call goes on, beside its claim's heartbeat, since a device whose
Wi-Fi went is back before its old socket is seen closed, and dropped when the call ends as calls do; read and written off the call's loop within `_RESUME_STORE_S` 2 s, a slow or
failing database a fresh session, never a held call). One call per account
(`voice_ws/calls.py`, a 30 s lease renewed every 10 s): the same board calling
again replaces its call (`call_replaced`; the old call reads the claim every second,
`calls.REPLACED_S`, since 23 Dec 2026: Gemini refuses the new call's resume with
1008 «already connected» while the old one holds the session, and the new call dials it again
each second for up to `_TAKEOVER_S` 8 s), another device gets `call_busy`; a call whose
claim never landed or lapsed takes it back on its next heartbeat unless another call holds
it by then. The worker
takes `SANDY_VOICE_MAX_CALLS` (6) calls (a slot is taken after the handshake, so a socket
still saying hello holds none), then `server_busy`, so calls never take every
thread (§2.1).

`_authenticate` clears the session identity and channel before it reads anything:
the server thread is reused between connections and the identity is a context
variable on it, so a board nobody paired yet used to speak as the last caller.

`caps` (0.13.0 on, at most eight names, `handshake._caps_var`) says what the board can do beyond a
plain call; `listen` lets it into listening mode (§3.3). A board without it is never put there.

`"mode":"radio"` in a board's hello (HMAC path only, `handshake._mode_var`) makes the socket the
radio's (§2.4f): after `auth_ok` it gets PCM and `radio`/`radio_end` frames, never a Gemini call,
a call slot or a lease. A hello without it is the old call, unchanged.

You can probe all of this from a browser without hardware, see §10.

### 3.3 Listening mode (phase eight, 8 Dec 2026)

On his request inside a call (robot or app), she goes silent and writes down what is said; nothing
of it reaches Gemini Live. Behind the `listen` switch (`SANDY_FLAGS`); the robot also needs `caps`
`listen`, the app channel needs the Live path (not `_APP_TURNS_BY_GEMINI` off). Off, Live has no
`listen_*` tools, the chat has none, and no `mode` frame is ever sent.

- **In and out.** Live calls `listen_start` (`brain/voice.LISTEN_START`, owner's voice on the robot,
  `speaker._is_sensitive_call`; refused at `listen_daily_cap`), run only when his own words of the
  turn ask for it (`listen.asks_to_listen`: «اسمع…», «ساكتة», «بلا ما تردي», "listen", "take notes";
  for `continue` after the two-hour question any yes; his transcript waited for `_WORDS_WAIT_S`
  1.5 s), else `voice_listen_not_asked` (since 13 Dec 2026: on 10 Dec the live model called it
  for a task he asked for, and again by itself after each «done» tap, so the call kept going
  silent and starting over); she says one word (and the consent
  line the first time, `users_store.mark_listen_consent`), and at that reply's `turn_complete` the
  call is listening (`voice_ws/listen.Listening`, phases arming → listening → asking_more → asked)
  and the device gets `{"type":"mode","mode":"listen"}`. It ends on an exit sentence written down
  alone (`listen.is_exit`: «خلصت», «خلصنا يا ساندي», «انتهينا», «بس هيك», «I'm done», «Sandy, we're done», "I'm finished", "that's it"; said twice or with «خلاص», «طيب», «تمام», «يلا», «شكراً», "okay", "thanks" around it, «خلصت خلصت», «طيب خلصت», "okay, I'm done", but never «خلاص» alone; «خلصت الشغل
  امبارح» is not one; read from the batch's last line with words, `listen.last_said`). A turn of his
  that opened for Live just before listening began (he spoke over her one word) goes to the
  transcriber too when it closes (`turn_detector._close_turn`), so «خلصت» said then is not lost. It also ends on the device's `{"type":"listen_end","by":"wake"|"button"}`, on Live's
  `listen_stop`, or at `SANDY_LISTEN_MAX_MIN` (120; she asks whether to go on, `voice_listen_more`).
  Then the last batches are waited for (`DRAIN_S` 20), the session is ended in the store, the
  device gets `{"type":"mode","mode":"talk"}`, and Live gets one text turn (`voice_listen_ask` /
  `_ask_empty` / `_more`) asking whether to summarise, save and add tasks. What is left of these
  steps waits on `Listening.leaving`, so a connection to Gemini lost meanwhile is taken up by the next.
- **Transcription.** Each turn our detector closes becomes a sentence of PCM; batches of
  `CHUNK_S` (30 s) or after `FLUSH_GAP_S` (2 s) of quiet go to `integrations/gemini_stt.transcribe`
  (`SANDY_LISTEN_STT_MODEL`, default `gemini-3.5-flash-lite` at its least thinking; 2.5-flash-lite is refused to new keys, one WAV part per sentence, a JSON list
  back, one line each; a list of another length is kept as it came, never the batch lost), `PARALLEL` 2 at a time, two tries, then a `listen_segment_lost` line. The far
  filter is lower while listening (`noise.LISTEN_NEAR_FACTOR` 0.2, the board `VOICE_LISTEN_NEAR_PCT`).
- **Clocks.** While listening the call's own checks wait (`_call_watchdog`); leaving moves
  `call_deadline` on by the time listened and sets `understood_at`. `SANDY_LISTEN_IDLE_MIN` (10) with
  nothing heard: `{"type":"listen_cue"}`, `CUE_S` 2, the note saved by itself, the call ends with
  `listen_idle`. Listened seconds are not voice minutes: `usage_store.add_listen_seconds`
  (`listen_s`), allowance `SANDY_LISTEN_MINUTES_DAILY` (240, `metering.listen_seconds_left`).
- **Kept.** `features/listen_store` (`sandy_listen`, §8): sealed batches, one row a session. Lines the
  database refuses wait on the call and are written with the next batch or at the end, and one that fails
  there too never keeps the robot listening. A call
  that ends while a session is open, ended or being asked about saves it by itself
  (`listen.wrap_up` → `listen_store.finish`); the schedule tick saves one a dead worker left
  (`finish_stale`, 15 min). Saving is `tools_listen.save_session`: one `note` entry
  (`doc_id` `listen-<id>`, sealed text: title, when, summary, points, suggested tasks; no
  embedding), the summary one `background.call("listen_summary")` with the words as data.
- **After.** Chat and call share `listen_save` (`summary` false: the words alone), `listen_discard`
  (words emptied, the row gone at once; a saved one with its note, on his yes, and deleting the
  note takes the words too) and `listen_tasks_add` (`which`: numbers from one; waits for
  his yes through `confirm`, added once each), and since 20 Dec 2026 `listen_sessions` (his ended
  and saved sessions as the app's page lists them, or one with its kept summary, points and
  tasks; never the words heard). In the chat, `prompt_rules.LISTEN_RULE` says listening works in a call
  only.

### 3.2 Speaker verification

`features/speaker_id.py` + `voice_ws/speaker.py`. CAM++ via sherpa-onnx, running
locally: no account, no torch. On for robot sessions once the owner's voice is known
(`speaker._speaker_gate_enabled`: a voiceprint exists, or `SANDY_REQUIRE_SPEAKER_AUTH=1`),
never on the app's call (the phone is signed in, and its mic is not the print's). Each
closed turn is checked and the persona injected: the owner gets her whole self, anyone
else a kind, neutral Sandy with nothing private. What is judged is that turn's own audio without the quiet that ended it, kept as `_RecentAudio.turn`; a sensitive call is
judged on the turn that had closed when Gemini asked for it, not on whoever talks by then. The
print is made of its last five seconds. Two people inside one turn (no pause of `_VAD_SILENCE_MS`
between them) sound as a whole like whoever talked more, so a turn that matches is also held to
the print second by second (`speaker_id.another_voice`, `SANDY_SPEAKER_PART`, 0.28, pauses cut
out): every second for a sensitive call, only the last one for the persona note. One that is not
his makes the answer None and he is asked to say it again alone. Two near-twin voices still pass.
It also guards the sensitive calls (`speaker._is_sensitive_call`):
`list_delete`, `log_delete`, `schedule_cancel`, an edit with `all_matching`,
`schedule` of a `message_to_future_self`, the tables' and pages' deletes and step backs
(`board_delete`, `board_restore`, §2.4), and `confirm` (which only runs a held
delete or bulk change). With no voiceprint enrolled it allows: it does not lock
the owner out before enrolment. A voiceprint on record that cannot be read (`SANDY_BIO_KEY` missing or changed) or a
lookup that failed is not «none» (`speaker_id.has_profile`): the gate stays on. A lookup that
failed makes verification say no. A print that cannot be read (`speaker_id.profile_state` is
`"unreadable"`) makes `_verify_owner` answer None, «cannot check», as below, and she is told why
(`_speaker_directive(None, relearn=True)`, `voice_gate_relearn` at a sensitive call): he has to
teach her his voice again from the app, because such a print never reads again by itself. While the
key itself is missing or not a valid Fernet key (`speaker_id.can_save`), learning is refused at its
start and she does not ask for it: nothing could be kept. A new key is enough to mend it: it opens
voiceprints alone, and the print learned next replaces the old one.
`GET /api/voice/enroll` answers `enrolled: false, needs_relearn: true` for it, so the app offers
«علّميها صوتي» instead of showing her as knowing him (since 20 Dec 2026). When the speaker model is not loaded (a
failed download is retried after 30 s, doubling to 30 min, `speaker_id._get_extractor`) `_verify_owner` answers None, «cannot check»: no sensitive call runs and nothing private is
said, but the owner is not called a stranger. The voiceprint is learned from the robot's own mic: the
app (Robot › «صوتي») calls `POST /api/voice/enroll`, and the next five robot turns of three
seconds or more are its clips (each held against the mean of the others: one under
`SANDY_ENROLL_AGREE`, 0.3, is someone else, the TV or her own voice and is left out, and with fewer
than three alike nothing is saved and he hears `enroll_mixed`, since 20 Dec 2026, `speaker_id._agreeing`;
`sandy_voice_enroll`, deleted once the print is built; a
fifteen-minute window, after which a TTL index on `until` removes them even if the robot
never speaks again; account deletion and reset remove them too); she says so in her reply. It is stored only encrypted
(`SANDY_BIO_KEY`). The older `/voice/enroll` socket (the laptop script) still records one.
The model (about 30 MB a worker) is warmed at boot only when verification is on
(`speaker_id._warm_if_on`: `SANDY_REQUIRE_SPEAKER_AUTH=1`, or any voiceprint on record);
otherwise it loads on first use (since 13 Dec 2026, to save memory while it is paused).

---

## 4. The firmware: robot brain

`firmware/brain-core/`, ESP-IDF, ESP32-S3. The difficulty lives in the voice link
(`sandy_voice*.c`, about 3000 lines in ten files).

| File | Does |
|---|---|
| `sandy_main.c` | boot order; each init wrapped in `TRY_INIT` so one failure never boot-loops the board |
| `sandy_voice.c` | the voice link: the I2S pins, the session manager (`voice_task`) and the calls the rest of the robot makes. Its parts are the nine files under it; what they share with each other is declared in `sandy_voice_priv.h`. **CPU:** 240 MHz (at 160 the mic lost 14% of its samples); core 1 carries the amp, the mics and the feed, core 0 Wi-Fi, TLS, the socket task (pinned there), the uplink, the front-end reader and the face. |
| `sandy_voice_mic.c` | the mics and the esp-sr audio front end (input "MMR": both mics and the speaker reference; echo cancelling, two-mic separation, voice detection and the wake word in one pipeline). `mic_task` reads both mics (a 200 Hz high-pass, `VOICE_MIC_HPF_HZ`: the Wi-Fi's transmit bursts reach the left mic as a rumble under 300 Hz that the detector took for speech), pairs each sample with the reference and queues them; `feed_task` hands them to the front end (its `feed()` does the echo cancelling, about two thirds of a core). While an image is written to flash (`voice_hold_for_update`: the LAN upload and `sandy_ota.c`) the feed pauses, or the starved tasks tripped the watchdog. |
| `sandy_voice_hear.c` | `proc_task` reads the front end and opens the call on the wake word: only speech goes up (plus the detector's cached onset), and only at `VOICE_NEAR_PCT` of the caller's loudness (set by the wake word, then following his speech), kept between `VOICE_NEAR_MIN` (600) and `VOICE_NEAR_MAX` (850) by `near_bar()`: a loud close wake word once set it at 1258 and his normal voice went unheard all call. She is stopped by a voice only over her audible playing, after she has played `VOICE_BARGE_AFTER_MS` in the call (the cancelling has not learned the room before), for `VOICE_BARGE_MS` unbroken at `VOICE_BARGE_PCT` of the caller's own loudness; then the board silences her at once and sends `{"type":"barge_in"}`, which the server trusts for `_BARGE_TRUST_S` instead of its own bar. |
| `sandy_voice_ref.c` | the echo reference: every sample handed to the amp, which never stops (`spk_task` writes silence between replies), kept in a ring by its number on the amp's clock; `mic_task` pairs each mic sample with the one played as it was heard (`ref_measure`, from both I2S clocks, re-measured as each call opens) plus `VOICE_REF_LEAD_MS`. It used to take whatever was queued, which slid up to 300 ms behind the echo at every pause in a reply |
| `sandy_voice_spk.c` | `spk_task`: her voice, her spoken status lines (§4.2) and the radio. The playback cushion carries over between calls (starts at 300 ms). |
| `sandy_voice_tx.c` | the uplink buffer, and `ws_tx_task`, which alone writes his audio to the socket |
| `sandy_voice_ws.c` | the call's (or the radio's) socket: opened, closed, its events, and where her audio lands |
| `sandy_voice_frames.c` | the server's control frames: `on_ws_text`, and `on_server_error` for the error codes |
| `sandy_voice_radio.c` | the radio's socket, its buffer and its volume under her voice |
| `sandy_voice_key.c` | this board's own voice key, and the hello it signs |
| `sandy_face.c` | her mood (25 of them, by name in `MOOD_MAP`), when she dozes off, and the calls the rest of the robot makes. Its parts are the seven files under it; what they share with each other, and her sizes and colours, are in `sandy_face_priv.h` |
| `sandy_face_look.c` | what each mood does to her eyes, brows and mouth, and the blink, drift, breathing and lip sync. Since 13 Dec 2026 it is the film's Sandy, from a drawing whose head was scaled 2.6 times to the 240×240 screen (the app drew the same until 29 Dec 2026; its new Sandy, `SandyFigure`, is not on the robot yet): dark sockets with a cyan ring and glow, a cyan iris that stays put (moods still tint it), a dark pupil that looks around under two fixed glints, thin pale brows, a thin cyan mouth, a dark pill with a cyan rim while she speaks, and the head's cyan outline on the screen's edge; `tests/test_firmware_face_look.py` holds it to that drawing's numbers. |
| `sandy_face_focus.c` | Since 16 Dec 2026 (0.13.13) her real face stays on the screen all through a focus session: the countdown is a thin ring on the screen's edge, drawn behind her face, and the time is small under her mouth, both orange in a focus and green on a break, the ring's track her dark cyan; every 20 to 40 seconds she glances at the ring's moving end; over her resting face her look follows the time (focused, a bit tired in the last fifth of a focus, happy on a break, existing looks), and she never dozes off in a session; under the time a dot for each round he planned, hollow cyan, filled green as each is finished (`rounds`, `rounds_done`; none from a server that sends neither); and what he typed in the app as what he is focusing on, one line above her brows in the 16 px Arabic font, right to left, wrapped whole since 0.13.18 (`label`, `face_set_focus_label`) (`tests/test_firmware_focus_screen.py`). |
| `sandy_face_lines.c` | the status banner and the busy pill. Since 16 Dec 2026 (0.13.14) what she is busy with (`busy`, §4.5) shows in a dark pill with her cyan rim above her brows, one line at a time, the next every 4 s, under a focus label when one shows (`face_set_busy`, `tests/test_firmware_busy_line.py`). |
| `sandy_face_life.c` | which small move plays, and when. Since 16 Dec 2026 (0.13.15) she plays small moves between tasks by herself, a frame every 40 ms (`idle`, §4.5: 24 of her own, looking around, a wink, a yawn, a stretch, thinking, a startle, shyness, a side-eye, humming, a sigh, peekaboo, a sneeze, a shiver, hiccups, nodding off, crossed eyes, chasing a fly, blowing a bubble, a giggle, a dance, a staring contest, dizzy eyes, wonder and a nod; and a peek at a line, a look to the door, a welcome hop, a bounce, confetti, a crescent and a star on her cheek), and a move's line shows in the busy pill while no busy line needs it (`face_idle_beat`, `life_timer_cb`, `tests/test_firmware_idle_life.py`). Since 16 Dec 2026 (0.13.16) she hums all through the radio: a hum lasts its beat's `ms`, the minute's next one only lengthens it, she blinks inside it, only her pupils sway, and `still` ends it (`tests/test_firmware_radio_hum.py`). Since 16 Dec 2026 (0.13.18) a beat can be a scene of moves, a move lasts its `ms`, `blanket` and `sleep` are new, a `talk` move plays over a call, and no text is cut with dots (`tests/test_firmware_idle_scenes.py`, `tests/test_firmware_text_whole.py`) |
| `sandy_face_moves.c` | what each small move does to her face and its props, frame by frame (`life_frame`) |
| `sandy_face_build.c` | the face's LVGL objects in their drawing order, and the timers that move them |
| `sandy_face_lcd.c` | the ST7789 panel, its backlight, LVGL's buffers in internal memory, and the task that draws |
| `sandy_face_switch.c` | **her two looks and the switch between them** (`new_look`, off until he turns it on, kept in NVS as `sandy/new_look`). The only file that knows of both: it opens the new look and rests the old one's four timers (`old_look_timer`: blink, drift, breathing, lip sync), says which of the new look's moods is hers now (listening, thinking and speaking in a call, asleep after 8 s of sleepy), and puts his reminder on her wall. Off, nothing of the new look runs and no memory is held for it. After two crash restarts in a row (`health_crashes`) she starts in the old look and the switch is off, before a third would be safe mode. The old look goes one day by taking out this file, `sandy_face_look.c`, `sandy_face_moves.c` and the objects of `sandy_face_build.c`; nothing in `sandy_home*` names them |
| `sandy_home.c` | the new look on the display: the Sandy who lives inside the screen, a being of light in a dark room (design of 29 Dec 2026). One LVGL object over the whole screen, asked for a new picture every 60 ms (120 ms asleep) of only what changed, less often when painting takes long, so at least a third of core 0 is left, and none while a card covers her. Its state (about 50 KB) is in PSRAM only while she is shown. Once a minute the log says how many pictures and how many ms each took (`home: N pictures in 60 s`) |
| `sandy_home_rig.c` | how she moves: her moods, moves and scenes as numbers, eased from one to the next. The numbers are the app's own table (`ios/SandyApp/Resources/sandy_poses.json`), turned into C by the build (`tools/home_poses.py`), so a pose is changed there and nowhere else |
| `sandy_home_paint.c` `_body.c` `_shapes.c` `_face.c` `_signs.c` `_held.c` | how she is painted, four rows at a time, straight to the screen's 16 bits: her body and glow, her eyes, the signs beside her head, what she holds. Pure C with no LVGL and no ESP-IDF, built with `-O2`, compiled and run by `tests/test_new_look_drawing.py`; what they share is in `sandy_home_priv.h`. `home/room.bin` is the still picture of the room behind her (57,600 bytes and its 256 colours), made by `tools/home_room.py` |
| `sandy_status.c` | **the health surface**, see §4.2 |
| `sandy_say_rules.c` `sandy_clips.c` | when she says a status line, and the clip pack's reader, ADPCM decoder and 16 to 24 kHz step; pure C, compiled on the host by the tests (§4.2) |
| `sandy_rx_rules.c` | what is done with the sound the server sends: which reply is open, how long an old one stays muted after a barge-in, the half sample carried between frames, and what a new or lost socket does to the call's mode; pure C, compiled on the host by the tests |
| `sandy_ota_rules.c` | an update's trial, step by step (`ota_trial`), the strikes against a release (`ota_strike`, `ota_buried`) and `version_cmp`; pure C, run by the tests |
| `tools/build_feature_matrix.sh` | builds the brain once per enabled `ENABLE_*` flag with that one off; every one must build. A module whose feature is off keeps no-op versions of what other parts call (`sandy_screen.c`, `sandy_led.c`) |
| `sandy_health.c` | the task watchdog (`CONFIG_ESP_TASK_WDT_PANIC`, 10 s): the session manager, `voice_mic`, `voice_feed`, `voice_proc`, `voice_spk`, `voice_tx`, `lvgl`, `link` and `app_main` call `health_watch()` and feed it from their loops (the names the watchdog caught are kept in RTC memory and logged once at the next boot, after the network log is up); waits that are long on purpose (socket open and close, a command being run) sit between `health_unwatch()` and `health_watch()`. **Boot-loop guard:** `health_boot()` runs first in `app_main` and counts crash restarts (panic, watchdog) in RTC memory; `HEALTH_SAFE_AFTER_CRASHES` (3) with no `HEALTH_STABLE_MS` (10 min) run between them boots **safe mode**: Wi-Fi, setup page, remote flash, OTA and the control link only, no voice, face or body, and she takes only `wifi`, `ota` and `factory_reset`. Status `SAFE_MODE`. A power cut or any normal restart (an update) clears the count. A brownout (the supply sagged) is neutral, the owner's decision: it neither counts nor clears; it is counted on its own in the settings store (`brownouts` ever, `brown_row` in a row, ended by a clean start or a stable run, not by a crash), and `HEALTH_POWER_WEAK_AFTER` (2) in a row is status `POWER_LOW` (part `POWER`, «POWER LOW» on her face), cleared by the stable run. **Memory monitor:** internal RAM under `HEALTH_HEAP_DANGER` free or `HEALTH_BLOCK_DANGER` largest block for a minute, or a `LOW_MEMORY` status standing 30 s, outside a call, ends in `health_restart()`, deferred settings saved first, and counted toward safe mode so a board always short ends there instead of looping. Every other restart saves them first too (an installed update, a rollback, the setup page), except the factory reset, which has just erased them. **Heartbeat:** `health_json()` adds `boot` (last reset reason), `boots` (restarts ever, NVS), `brownouts` (ever, NVS), `power_weak` (`POWER_LOW` stands; the app's robot card says so), `heap_min` (least internal RAM since boot), `heap_big`, `safe`, `nvs_wiped` (the settings store was erased at this boot to recover:
Wi-Fi and the board's keys went with it), `nvs_used`/`nvs_total` (entries in the 20 KB store), `faults` (each part not OK, `{}` when none, so the server's merge clears old ones) and `stacks` (each task's least headroom in bytes); `node_store._TELEMETRY_KEYS` keeps them, the two maps capped at 24 short members. **Stacks:** `CONFIG_COMPILER_STACK_CHECK_MODE_NORM` (compiler canaries) on top of FreeRTOS's end-of-stack canary; the monitor logs once any task under `HEALTH_STACK_EDGE` (512 bytes) of headroom |
| `sandy_events.c` | what happened on her, for the server (0.13.17, §4.5 `event`): a ring of 32 events in PSRAM (since 0.13.25 its rows are copied outside its spinlock: a writer takes a slot under the lock, fills it, then marks it written; only the counters and marks, in internal RAM, are touched with interrupts off, `tests/test_firmware_no_psram_with_interrupts_off.py`), each a kind, a why word and a short detail with her uptime and the epoch once the clock is set. `events_boot()` runs right after `health_boot()`: `boot` with the reset reason as the server's word, why she restarted herself (`events_note_restart()` before every restart she chooses: `health_restart`, an installed update, the dev flash, a new Wi-Fi, the factory reset; RTC memory) and the tasks the watchdog caught, then after a panic or watchdog reset `crash` from `esp_core_dump_get_summary` (task, PC, backtrace; the dump stays in flash for `idf.py coredump-info`), or `crash` `no_dump` with the reason none is readable (`ESP_ERR_NOT_FOUND`: nothing written, `ESP_ERR_INVALID_CRC`: cut half way, `ESP_ERR_INVALID_SIZE`). Until 0.13.25 the reader was gated on `CONFIG_ESP_COREDUMP_DATA_FORMAT_ELF`, which ESP-IDF 6 no longer has, so it was never built: 0.13.17 to 0.13.24 sent no `crash` at all. Added by: `status_set` on every change (`status`, the status id, the part), the wake word (`wake`: `heard`, `over_radio`, then `radio_words` or `radio_song`), `session_end(why)` (since 0.13.25 its detail is the call's playback, `gaps G lost B wait W cushion C rssi R`, then `; ` and the socket's last error: G times her audio stopped and started again inside a reply, B bytes of hers that did not fit the buffer, W the longest ms between two pieces of one reply, C the most ms of cushion the call reached, R the signal as it ends; `call_play_report`; details are 160 characters, the server's `_DETAIL_MAX`, and the server logs the whole line) and the call's open, failed open and not opened (`call`), `radio_close(why)`, `radio_open` and the retry giving up (`radio`), the Wi-Fi drop and comeback and the server's (`wifi`). The link's task sends `LINK_EVENTS_EACH` (4) every `LINK_EVENTS_MS` (5 s); one that cannot be sent waits for the next link. A full ring drops new ones. `tests/test_firmware_robot_events.py` |
| `sandy_link.c` | the control link (§4.5): one task, `link`, with an internal stack, that alone owns the socket and its TLS session. Hello, `info`, a beat every `LINK_BEAT_MS` (15 s), events, IR codes, acks; the backoff; the least free heap logged each time it opens. `tests/test_firmware_link.py` compiles it for the computer and runs it against the server's real `control_ws` |
| `sandy_commands.c` | what each command channel does (`commands_run`), the gates of safe mode and of a robot nobody paired, and the parts and capabilities she declares |
| `sandy_wifi.c` | association; power save is explicitly **off** (`WIFI_PS_NONE`) for real-time audio, transmit power set to the full 20 dBm |
| `sandy_led.c` `sandy_servo.c` `sandy_buzzer.c` `sandy_motors.c` `sandy_touch.c` `sandy_mic.c` `sandy_spktest.c` `sandy_ota.c` `sandy_nvs.c` `sandy_remote.c` | peripherals, OTA, remote log |
| `sandy_range.c` `sandy_range_rules.c` | the optional distance sensor (GPIO 13 and 15, wiring and the 5 V kind's divider in `WIRING.md`). Looked for at boot: no answer, and the board declares nothing, starts no task and gives the pins back; an answer adds the output `near`, whose on/off switch is off until he turns it on, kept in NVS and said in the heartbeat as `near_on`. Somebody within 70 cm, three looks in a row, wakes her with the `welcome` move, once a visit (gone thirty seconds before it counts again), never over a call, the radio or an update; no sound, no microphone. The rules are pure C, run by the tests |
| `sandy_audio_ctl.c` | mic gain/mute, volume; persisted in NVS (noise is the front end's job now) |
| `sandy_echo_probe.c` | only in a dev build made with `-DSANDY_ECHO_PROBE=1` as well (`ENABLE_ECHO_PROBE`; anyone on the LAN can use it, so never the daily build): on the dev web server, `/echo/arm` records ten seconds of what the front end is fed (both mics and the reference, as it sees them) and what it gives back, from the moment she starts talking, plus each fetched chunk's barge-in inputs; `/echo/status`, `/echo/feed`, `/echo/out`, `/echo/frames` hand it over. `scripts/echo_probe.py <ip>` arms it (`--voice`: from the next near speech, to hear what the uplink makes of the caller; `/echo/wake` opens a call with no wake word), writes four WAVs and reports the echo removed, where the echo sits against the reference, clipping and the barge-ins (§10) |
| `sandy_screen.c` | owner text/picture on the display, Arabic fonts 24/32; the server's cards (`screen_show_card`, the 64 px digits font, §4.5) and notes (`screen_show_note`, §4.5); every screen on her dark head and outline with her small face (`sandy_mini_face.c`): over a line or a note's bubble, peeking up over a picture or a number; Arabic-Indic digits drawn as 0-9 (`sandy_screen_text.c`, LVGL 8.3 draws them backwards) |
| `sandy_screen_bidi.c` | the order numbers are drawn in beside Arabic (29 Dec 2026): LVGL 8.3 turned 7:45 into 45:7, 29/12 into 12/29 and 50% into %50. The linker sends LVGL's layout of each line through it (`--wrap=_lv_bidi_process_paragraph`), so every text on the screen gets it: a time, a date, a range, a percentage, a price or a phone number is laid out as one number (`tests/test_firmware_times_beside_arabic.py`, over LVGL's own file) |
| `sandy_ir.c` | IR learn + replay (§4.5) |
| `sandy_provision.c` | first-run SoftAP setup (§4.5) |

### 4.1 The session lifecycle

The paid cloud link is open **only** between a wake word and the silence after it.

1. Wake word detected locally (`Hi Andy`) → buzzer cue, `MOOD_CURIOUS`, `s_wake_req`. She
   listens from boot, before Wi-Fi: a wake word with no network gets a sad tone, a worried
   face and `NO_WIFI` on the spot; `app_main` starts the clock once Wi-Fi is up (`clock_poll`).
2. `ws_open()` → hello → `auth_ok` → `MOOD_FOCUSED`, streaming. The local MultiNet command
   words are gone (9 Dec 2026): they only opened a call, which the wake word does, and their
   ~70 KB of internal RAM was what TLS needed. The 4 MB model partition was sized for them
   and stays as it is, since changing the partition table needs a wired flash.
3. Silence for `VOICE_SESSION_IDLE_MS` (15 s, was 8 s until 12 Dec 2026) → close, back to idle. A `working` frame (a tool running on the server) counts as activity for up to
   `VOICE_WORKING_MAX_MS`.
4. Link lost mid-call → `VOICE_RECONNECT_GRACE_MS` (15 s) of grace before hanging
   up, so a blip does not end a sentence.
5. Two caps the room cannot stretch: `VOICE_SESSION_MAX_MS` (20 min) for any call, and
   `VOICE_NO_REPLY_MS` (90 s) of talk with no audio from her: someone else's
   conversation, not one with her.
6. Listening mode (0.13.0, §3.3): `{"type":"mode","mode":"listen"}` sets the call's mode
   (`s_rx.mode`) to `CALL_LISTEN`, the `MOOD_LISTENING` face (slow blink, gaze ahead) and the white light; the
   session manager's listening branch, before the talk caps, closes only at
   `VOICE_LISTEN_MAX_MS` (135 min), `VOICE_LISTEN_IDLE_MS` (11 min) of no voice or
   `VOICE_LISTEN_DEAD_MS` (60 s) of nothing from the server (its ping is every 20 s), all wider
   than the server's. The wake word then (she is silent) plays `MELODY_YES` and sends
   `listen_end` by `wake`; `listen_cue` plays `MELODY_NOTIFY`. `mode` `talk` moves
   `s_session_open_ms` on by the time listened, so the 20 min cap counts talk only.
   `session_end` always puts the mode back to talk.

**The radio** (phase six, `SANDY_RADIO` = `ENABLE_RADIO && ENABLE_VOICE`; §2.4f). Wanted by `voice_radio_open` (the `radio` channel's
`open`) or a call's `{"type":"radio","want":true|false}`; the session manager's `radio_tick`,
first in each tick, opens its own socket (`s_radio_active`, `"mode":"radio"` in the hello, no
auto-reconnect) when nothing else is on, holding `NET_OWNER_RADIO`. No face, no light, no mic on
it. Its PCM goes to `s_radio_stream` (512 KB PSRAM, `RADIO_PREBUF_BYTES` cushion), never to
`s_spk_stream`, and `spk_task` plays it where silence was and under her voice (`radio_chunk`: its
`gain`, ducked to `RADIO_DUCK_PCT` 15 from the wake word to the call's end), never moving
`s_playing`, `s_played_ms` or `s_out_level`, and into the echo reference like every sample. The
wake word over a radio that plays (its socket up, past its hold below) does not close it
(0.13.17, 16 Dec 2026): the singer's voice from her own speaker woke her at the start of songs,
and each time the radio closed for an empty call and came back from a fresh connect. It goes
silent, still open, for `RADIO_WAKE_CONFIRM_MS` (4 s) with her curious face (`s_radio_confirm_at`);
`RADIO_CONFIRM_SPEECH_MS` (300 ms) of his speech at `VOICE_NEAR_MIN` or louder, counted from
`RADIO_CONFIRM_SETTLE_MS` (600 ms, the tone out and the radio down), asks for the call, which
keeps what he said (the preroll) and turns the neck then; none, and the radio comes back up where
it was, the preroll dropped and her face idle (`tests/test_firmware_radio_wake_confirm.py`). A call
then closes the socket (the buffer plays on, low) and opens its old way, except
while the socket connects and for `RADIO_WAKE_AFTER_MS` (2 s) after its `auth_ok`
(`s_radio_wake_from_ms`, "wake word ignored: the radio is still connecting"): that handshake
woke her 0.1 to 0.6 s after `auth_ok` in a quiet room and closed the radio for an empty call.
Only the hold came back (13 Dec 2026), not the task priority and lwIP changes that were
reverted with it in `03b645d`; a call
opened over the radio (`s_call_over_radio`) that goes quiet ends after `RADIO_CALL_IDLE_MS` (10 s,
the owner's choice) instead of `VOICE_SESSION_IDLE_MS`, and the radio opens again. `radio_end`:
`restart` reopens after 3 s, `sleep` fades over `RADIO_SLEEP_FADE_MS`, anything else stops and
drops the buffer; a drop retries after 3, 10, 30 s, then stops; `RADIO_MAX_MS` (4 h 15) since he
last asked or talked ends it on the board too.

Every session gets a fresh `esp_websocket_client_init` and ends with a full
`destroy`; reusing the handle once wedged the link until reboot.

**On the wake word, one load at a time (14 Dec 2026, 0.13.6 to 0.13.8).** The tone, the call's TLS
handshake and the neck started together and the board froze there (reset reason 5). Now the tone
plays (`VOICE_WAKE_TONE_MS`, the wake stays pending so his words go to the preroll, 4 s), then the
call opens, then the neck turns (`neck_turn_tick`, at most `VOICE_TURN_LATEST_MS` later). PSRAM
error correction is on (`CONFIG_SPIRAM_ECC_ENABLE`, 512 KB). The LAN upload's server has an 8 KB
stack: it checks the signature there, and at 4 KB it overran another task (core dump, 14 Dec).
TLS encrypts on the CPU (`CONFIG_MBEDTLS_HARDWARE_AES=n`, on trial: records left corrupted with
the network fine). The front end's output is always the microphone's channel
(`fixed_output_channel`): from the second wake on it picked one that came out flat (0.13.8).

**One TLS session, two tasks (13 Dec 2026, 0.13.5).** `CONFIG_ESP_WS_CLIENT_SEPARATE_TX_LOCK`
stays on: the client task holds its own lock for a whole frame read plus our `WEBSOCKET_EVENT_DATA`
handler, and at priority 7 on core 0 it takes that lock back before `voice_tx` (6) ever runs while
her reply streams in, so one lock made the mic wait ~3 s. But with the separate lock the client
reads and `voice_tx` writes the same mbedTLS session at once, which mbedTLS does not allow:
`-0x7180`/`-0x7780` here, H26 "bad TLS record" at Heroku, LINK LOST on a good signal. So the voice
socket is built by `sandy_ws_tls.c` (`ws_tls_transport_new`, passed as `ext_transport`): the
library's own TLS + WebSocket chain, with the TLS transport's connect, read, write and close each
taking one turn lock. A read waits for data before the lock, and a waiting write goes before the
next read. It reaches the transport's function table through tcp_transport's private header
(`main/CMakeLists.txt`), so a new ESP-IDF means reading `esp_transport_internal.h` again. The
transports are freed in `ws_close` after the client (`ws_transports_free`).

**A write waits its turn as long as a read can hold it (20 Dec 2026, 0.13.20).** LINK LOST came
mostly as her reply began, when the server sends up to `_OUT_AHEAD_MAX_S` (10 s) of her audio at
once. One TLS read of it holds the turn for as long as one record takes to arrive, seconds on a
slow moment of the Wi-Fi; the uplink's write waited only its own 4 s for the turn, gave up having
sent nothing, and esp_websocket_client takes any failed write for a dead link and drops it. Now a
write waits `TURN_WAIT_MAX_MS` (12 s, past the socket's 10 s `network_timeout_ms`) for its turn,
`TX_SEND_TIMEOUT_MS` is the link's 10 s, and `TX_STUCK_MS` (30 s) comes after both. Each drop of
a live call's link leaves a `call`/`link_dropped` event (`link_drop_event`, once per drop via
`s_drop_due`) with `ws_tls_report`'s numbers: the longest a read held the turn and a write waited,
the last call that failed (`turn_wait`, `write_timeout`, `write_err`, `read_err`, `read_fin`)
with its time and code, then RSSI, ms since her audio last came, and free internal KB.

**Nothing in PSRAM or flash with interrupts off (23 Dec 2026, 0.13.25).** 0.13.24 restarted
with `interrupt_watchdog` 16 s into a call, and the October note above `s_ref_ring` says a PSRAM
read inside a spinlock, while the other core wrote flash, did this once before. Not proven for
this restart (no dump was read, §4 `sandy_events.c`); the pattern was taken out everywhere: the
event ring's rows, `status_set`'s flash table, and every PSRAM stream buffer, whose control
block (with the spinlock FreeRTOS takes on each send and receive) was in PSRAM as well. They
are made by `psram_stream_new` (`sandy_psram.h`): the bytes in PSRAM, the control block a
static in internal RAM. `xStreamBufferReset` is not used (it fills the buffer with interrupts
off); the preroll is read empty (`preroll_drop`). `tests/test_firmware_no_psram_with_interrupts_off.py`
refuses a PSRAM pointer, a flash table, a string or any call but a copy inside a critical
section, any FreeRTOS object made `WithCaps`, and any reset. A task with a PSRAM stack (`ir_rx`) takes
no queue item into it (a queue copies with interrupts off: its frame is a static), and the dev log server
(`logsrv`), whose socket calls wait on lwIP's queues, has an internal stack. An interrupt handler touches
no PSRAM and no flash table.

### 4.2 Failure reporting, `sandy_status.c`

Added 14 Aug 2026 because **she had no way to report anything**. No Wi-Fi, an
unreachable server, a refused handshake and an out-of-memory open all looked
identical from the outside: a frozen face and silence, diagnosable only with a
serial cable.

One table maps each condition to a face, an LED state, a Latin banner drawn across
the bottom of the display, and the Arabic sentence she will speak once clips are
flashed: `OK`, `BOOTING`, `NO_WIFI`, `NO_SERVER`, `LINK_DROPPED`, `NET_SLOW`,
`LINK_STALL`, `AUTH_FAILED`, `LOW_MEMORY`, `WIFI_BAD_PASS` (a refusal, or a handshake
timeout only when the router is heard at `WIFI_BAD_PASS_MIN_RSSI` or better), `VOICE_OFF` (I2S, the audio
buffers or the front end did not start), `NECK_OFF`, `SCREEN_OFF` (heartbeat and LED only),
`NOT_PAIRED` (part `IDENTITY`: the server opens no call until an account pairs the board; cleared
by the next `auth_ok`), `POWER_LOW` (part `POWER`: brownouts in a row, §4 `sandy_health.c`), `NOT_SET_UP` (part `IDENTITY`: no pairing code or server address, so no call is even
tried; it used to try an empty address and say «no internet»), `SETTINGS_OFF` (the settings store
would not open: she runs on defaults instead of halting; no `ESP_ERROR_CHECK` is left in
an enabled file).

Rules:
- **Subsystems must not set the face directly for error conditions.** Call
  `status_set(part, status)`. Direct face writes are how a half-finished state stayed on screen.
- **Each part owns its status** (`SANDY_PART_SYSTEM`, `_NET`, `_LINK`, `_VOICE`, `_SETTINGS`,
  `_NECK`, `_SCREEN`, `_CLOCK`, `_UPDATE`, `_IDENTITY`, `_POWER`): a part
  recovering clears only its own fault, and she shows the most serious one (`rank` in
  the table). One shared status let a reconnect wipe a memory fault. Wi-Fi clears its
  own part on getting an address; the link on `auth_ok`. The heartbeat lists every part
  not OK (`status_faults_json`).
- `status_set()` compares ranks from `s_rank`, a copy of the table's ranks in internal RAM, under its spinlock: `TABLE` is in flash and is never read with interrupts off (0.13.25).
- `status_set()` is idempotent: re-reporting the same condition does not
  re-announce, so retry loops don't make her repeat herself.
- The banner is still Latin (Montserrat 14), but Arabic fonts are in the build
  (DejaVu 16 with shaping, `fonts/sandy_font_ar_24.c` / `_32.c`, used by
  `sandy_screen.c`). An Arabic banner now only needs a font set on `s_banner`.
- **Small moves between tasks** (0.13.15, 16 Dec 2026): the `idle` channel names a move (`sneeze`, `fly`, `welcome`...) and she plays it by herself in `life_timer_cb`, a frame every 40 ms (30 moves: 24 of her own, from a sneeze, hiccups and a fly to a bubble, a dance and nodding off, and six for glances, his way home and occasions), with blink, drift and breathing waiting; never over a call (but `welcome`), the app's mood or a focus session; a line with it shows in the busy pill while no busy line needs it; the heartbeat says `idle_life` (`sandy_face_life.c::face_idle_beat`, `sandy_commands.c::_handle_idle`, `tests/test_firmware_idle_life.py`).
- **Moving between beats** (0.13.19, 20 Dec 2026): a beat's `fill`, `gap` and `for` let her play moves by herself between the server's beats, one at random after a short rest, never the same twice running, until `for` runs out (at most 3 minutes); `still` ends it; the heartbeat adds `idle_fill` (`face_idle_fill`, `life_fill_next`, `tests/test_firmware_idle_fill.py`).
- **Scenes, talk moves and whole text** (0.13.18, 16 Dec 2026): a beat's `move` can be a scene (`a+b:ms+c`), a sustained move lasts its `ms` and a short one repeats, `blanket` and `sleep` are new, a `talk` beat plays over a call, and she dozes again 3 minutes after a move woke her; the heartbeat adds `idle_scenes` (`face_idle_beat`, `life_next`, `tests/test_firmware_idle_scenes.py`). No text on her screen is cut with dots any more: the busy pill and the focus label wrap, and the owner's panel steps down to a smaller font before it would cut (`sandy_screen.c::font_fitting`, `tests/test_firmware_text_whole.py`); `robot_busy.LINE_MAX` is 48.
- **Humming all through the radio** (0.13.16, 16 Dec 2026): a `hum` beat lasts its `ms` (the server sends 75 s every minute while a station plays alone on her pill), a new hum while she hums only lengthens it, she blinks inside it, only her pupils sway, and `still` ends the move under way (`sandy_face_life.c::life_timer_cb`, `face_idle_beat`, `tests/test_firmware_radio_hum.py`).
- **What she is busy with, above her brows** (0.13.14, 16 Dec 2026): the `busy` channel's lines (the radio on her, the browser working, background jobs) one at a time in a dark pill with her cyan rim at the top of her face, the next every `BUSY_TURN_MS` (4 s), gone on an empty list; a focus label owns that line while it shows, and a card, a note or a picture covers it; the heartbeat says `screen_busy` (`sandy_face_lines.c::busy_timer_cb`, `face_set_busy`, `sandy_commands.c::_handle_busy`, `tests/test_firmware_busy_line.py`).
- **Her face stays on in focus** (0.13.13, 16 Dec 2026): a thin ring on the screen's edge around her face, the time under her mouth, a dot per planned round filled green when done, what he is focusing on above her brows, her look following the time and a glance at the ring now and then (`sandy_face_focus.c`).
- **«Update now» installs on a weak signal** (0.13.12, 16 Dec 2026): the
  `ota` channel's value `force` skips the `OTA_MIN_RSSI` wait for that check (§4.7).
- **Her new look, behind a switch** (29 Dec 2026): `new_look` on shows the Sandy who lives inside the screen in place of the face of LVGL objects, off (as it comes) the face she always had, the same to the pixel. It is turned as any device of hers is, from the app, the chat, a call or the robot, takes effect at once and outlives a restart; with no memory for it the old face stays and the heartbeat says so. The focus ring, the busy pill, the banner, cards, notes, pictures and codes work over both; her small face beside a text has the new look's eyes and light when it is on (`mini_face_dress`). With it come a wall with his next reminder and scenes of real work (§4.5, `idle`) (`sandy_face_switch.c`, `sandy_home*.c`, `tests/test_firmware_new_look.py`, `tests/test_new_look_drawing.py`, `tests/test_new_look_server.py`).
- **Reminders under her small face** (0.13.11, 16 Dec 2026): the `note:` command, numbers drawn in order, her small face and cyan on cards, pictures, QR and text, her eyes in the focus ring (`sandy_screen.c`, `sandy_mini_face.c`).
- **She says the shown status out loud** (0.13.10, 15 Dec 2026), from clips inside the app
  image, so they reach a robot with a normal signed update and no partition change. `show()`
  calls `voice_say_status()`, which only notes the time; `spk_task` says the line where it
  would otherwise play silence (`say_chunk`), by the rules in `sandy_say_rules.c`: the status
  shown at that moment, once it has stood `STATUS_SAY_SETTLE_MS` (2 s, so a flapping link says
  nothing), at most once per status in `STATUS_SAY_GAP_MS` (5 min), never `OK`, `BOOTING` or
  `VOICE_OFF`, never while a call is open or the wake word has asked for one, while her reply
  plays or waits, or while the radio is on or still playing out its buffer. A call or the radio
  that starts mid-line cuts the line, and it counts as said. The volume he set applies
  (`spk_apply`) and the echo reference sees it like any sample. The clips are 16 kHz IMA ADPCM
  in one pack (`sandy_clips.h` has the format), named by each status's heartbeat id, decoded
  in place from flash and stepped up to 24 kHz (`sandy_clips.c`). `main/CMakeLists.txt` embeds
  `main/clips/status_clips.bin` when it exists; a build without it says nothing and logs
  "status clips: none in this build". `scripts/make_status_clips.py` makes the pack from the
  table's sentences, with the backend's Gemini TTS (her voice, `GEMINI_TTS_VOICE`; needs
  `GEMINI_API_KEY`), from a folder of WAVs, or from one long WAV with every line said in
  order (`--from-recording`: cut at pauses of at least `--gap` seconds, refused unless it
  gives exactly one piece per line, each about as long as its sentence), and `--check` names
  any spoken status with no clip. The pack in git holds the 21 spoken
  statuses, about 800 KB of the app's 4 MB slot.
  `tests/test_firmware_status_clips.py` compiles the decoder and the rules with the host's C
  compiler and plays a pack the script wrote.

### 4.3 The uplink: why it is buffered

Fixed 14 Aug 2026, commit `caaefb9`. Diagnosed from a serial capture, and the
previous two hypotheses (heap exhaustion, then a missing server key) were both
wrong; check the log before theorising here.

What the log showed: auth succeeded, streaming began, and ~1.1 s later a single
socket write timed out: `transport_poll_write(0)`, `errno=0`, no TLS error. Pure
backpressure. `esp_websocket_client` treats that as a dead transport, tears the
connection down and waits 5 s to reconnect. Her listening window is 8 s. So one
slow second ended the call. The link in question stalls constantly: the capture
is a continuous `DELBA reason:39` storm from the access point.

The cause was structural: the mic loop wrote straight to the socket with one
second of patience, which is the most a real-time capture loop can ever afford.

Now: `mic_send()` writes into a 128 KB PSRAM stream buffer (~4 s of 16 kHz 16-bit
mono) and returns immediately, dropping the newest audio if full. `ws_tx_task`
(priority 6, below the audio pair at 8/9) drains it with 4 s of patience, which it
can afford because nothing real-time waits on it. A backlog past half the buffer
for more than 3 s raises `SANDY_ST_NET_SLOW` when RSSI is below −75 dBm, otherwise
`SANDY_ST_LINK_STALL`. Anything queued past 32 KB (~1 s) is dropped oldest-first so
she answers the present, and an uplink squelch sends only audio above a measured
room floor. The buffer is read empty under the socket lock on close and open (`tx_stream_drain`) so the tail of
one call never opens the next.

### 4.3b Server frames, barge-in and the end of a reply (6 Dec 2026)

Control frames are read by `type` (`json_str_field`); `{"type":"error","msg":code}` goes
through `on_server_error`. A code that ends a call hangs up at once (`s_server_ended`) and
`end_cue` plays its tone and face after `session_end`; no code redials, the next wake
word tries again. Statuses: `call_minutes_exceeded` → `NO_MINUTES`; `server_error`,
`live_error`, `live_model_unavailable`, `server_busy`, `live_quota`, `live_timeout` →
`SERVER_BUSY`; `call_busy` → `CALL_BUSY`; `rekey_needed` → `REKEY` («RE-SECURE IN APP»,
a 60 s back-off, so a wake word after he re-keys lands inside the 15 min enrolment
window; an auth refusal keeps 10 min); `call_replaced` and `call_idle` end quietly.
The heartbeat's faults can now carry `no_minutes`, `server_busy`, `call_busy`,
`rekey_needed`; `GET /api/nodes` passes them in `telemetry.faults` (`node_store._TELEMETRY_KEYS`)
and the robot screen shows these four as a line each while she is online (`RobotFault`,
`RobotKeySection`, since 9 Dec 2026; `rekey_needed` points at «re-secure her»); `listen_idle` ends quietly
(listening's ten quiet minutes, the note kept). After a barge-in her old
reply stays muted until `interrupted` or `end_turn` (`SPK_SQUELCH_MAX_MS`, 5 s at most); in
the tail of a reply the server already ended there is nothing to mute, so the next one plays.
A new socket starts these rules afresh (`rx_new_socket`): what the old one left open, muted or
half read is gone, and a call that came back while she was listening ends, since the server
starts the new one in talk. The radio's socket never touches the call's status. All of it is
in `sandy_rx_rules.c`. While a reply is open (first audio until `end_turn`/`interrupted`) a dry
buffer is a network gap for up to `SPK_TURN_GAP_MAX_MS` (3 s), otherwise the reply ends
after `SPK_DRY_END_MS` (300 ms). Speech held over her reply is dropped once she stops.
The echo reference is cut 24→16 kHz through a 40-tap 7 kHz low-pass (its delay folded into
`ref_measure`); mic DMA is 160 frames × 8, overruns counted (`mic_ovf` in the diag line).
Shared timestamps are `_Atomic int64_t`; the banner is copied under the face mutex (32
chars); `sys_evt` is a watched stack at 4096. On iOS `GeminiLiveManager.errorLine` gives
each of these codes a sentence. A line that drops on the phone does not end the call: the server
must answer within `answerLimit` (10 s), then every ping (`pingEvery` 5 s, two missed is a drop), and
at once when the network changes (`NWPathMonitor`, `pongLimit` 3 s); a dropped call is dialled again
on the same screen, `redialWaits` (three times), and the server takes the talk up from the kept
session. Six answered pings give it all its tries again; a call the server never answered is not
dialled again. A frame of an older socket, or after he hung up, is dropped.

### 4.4 The frozen-face bug, for the record

The wake word set `MOOD_CURIOUS` immediately, and the **only** code that cleared it
lived in the session-close branch, which requires a session that opened. So a
failed `ws_open()` left her staring, awake-looking and deaf, until a power cycle.
That branch now names the reason (`NO_WIFI` / `LOW_MEMORY` / `NO_SERVER`) and
returns to idle. If you add another early-return path, clear the face on it.

### 4.5 The control link, the current contract

A small websocket each robot keeps open the whole time, apart from its call and radio socket
(`/voice`). Commands, their acks, the heartbeat, events, caught IR codes, pairing and the
update ask all travel on it. Server: `api/control_ws.py` (the socket) and
`integrations/robot_link.py` (the links and the only way to send). Everything is JSON text,
one object a frame, at most 64 KB in; the board reassembles up to 32 KB.

**Opening.** `wss://<host>/robot`, then the same signed hello as `/voice` (§3.1). The answer is
the same `auth_ok` (with `device_key` inside the enrolment window) or `error`, and `limited:
true` for a board nobody paired. An account's token is refused here. The link is bound to the
id the hello proved, never to anything a later frame says. `LINKS_MAX` (8) links, each holding
one of the worker's 48 threads; past that `error server_busy`.

| Frame | From | Meaning |
|---|---|---|
| `{"type":"cmd","id":N,"ch":"volume","v":"40"}` | server | one command; `v` is always text, and the id is never reused on a link |
| `{"type":"ack","id":N,"ok":true}` | board | it took the command (`ok: false`: it will not run it) |
| `{"type":"info", ...}` | board | once, right after `auth_ok`: outputs, capabilities, version, `boots`, network and address, and what a beat carries |
| `{"type":"beat", ...}` | board | every 15 s: only what changes (levels, signal, heap). Answered with `{"type":"beat"}`, so each side knows the other is there |
| `{"type":"event","e":{...}}` | board | what happened on it (below), kept 30 days |
| `{"type":"ir","code":"..."}` | board | a remote's code it caught |
| `{"type":"renew"}` | server | who owns it, or its key, changed: close and open again at once |
| `{"type":"restart"}` | server | the server is going down: close and open again in a few seconds |

Channels (`ch`), one level, no `/`:

```
mood · servo · gesture · buzzer · base · led · screen · screen_size
mic_l · mic_r                 mute (value "on" = unmuted)
mic_l_gain · mic_r_gain       digital gain, 0..300
volume · speaker_test
ir                            "learn", or a code to replay
near                          "on"/"off": wake when somebody comes near (a board with the sensor)
new_look                      "on"/"off": which of her two looks the screen shows, kept over a restart
-- service channels (`robot_link.SERVICE_CHANNELS`), sent by the server's own features --
focus · busy · idle           her face (below)
screen_img                    a picture in pieces
radio                         "open": open the radio socket (§2.4f)
ota                           empty: check for updates now; "force": install on a weak signal too
wifi · factory_reset          signed (below)
pair_code                     the six digits, on a limited link
```

**A command is done when the board says so.** `RobotLinks` gives each an id, waits
`ACK_WAIT_S` (5 s) and returns `Sent(ok, why)`: `offline` (no link, nothing sent),
`no_answer` (sent, no ack in time or the link ended: it may or may not have run) or `refused`
(the board said no, or the address is not the caller's). Sandy, the app and a call each say
which. An ack that comes late matches no waiting id and is dropped. Nothing is queued for a
robot that is not there, and nothing is kept to be sent later but a release's erase.

**Who is there.** `online` and `last_seen` are on the node in the database. The opening `info`
sets it, every beat moves `last_seen`, and a closed link writes `online: false` at once. A link
silent for `DEAD_S` (45 s, three beats) is closed by the server, and a node not heard for
`PRESENT_WITHIN` (the same 45 s) reads offline whatever the row says, so a server killed
mid-air leaves nobody online for long. The 15 s beat is also what keeps Heroku's router from
closing an idle socket at 55 s. When a board opens a second link the first is ended, and its
late goodbye does not mark the board offline.

**One dyno, one worker.** The links are in the memory of the process that accepted them. With
two, a command would land on the wrong one half the time and say `offline`. Growing past one
needs a shared channel between them first (`Procfile`, `gunicorn.conf.py`).

**A deploy.** On SIGTERM (`utils/stopping.py`) every link gets `restart` and is closed within
a second or two, without marking the robots offline. The board opens again after a few random
seconds; a server that is not up yet is retried with a doubling wait, 2 s to 60 s, a quarter
either way at random.

**A board nobody paired** is let in on its first key (§4.8) with a **limited** link: the
server sends it `pair_code` and `factory_reset` and nothing else
(`robot_link.LIMITED_CHANNELS`), the board runs nothing else, and what it says is only a
sighting (`node_sightings`): no event, code or part is kept. Pairing sends `renew`, and the
next hello brings the whole link and the board's own key. A release sends the erase, then
`renew`; a re-key sends `renew` too.

**Storing never holds a link.** One worker thread (`control_ws._INGEST`) writes what boards
say, in order, with at most 200 waiting; past that a frame is dropped and counted. The counts
are in `/api/diagnose` (`robot_links`), with no robot's name in them.
Tests: `tests/test_control_link.py`.

`event` (since 16 Dec 2026, board → server) carries, in `e`,
`{"k": kind, "why": word, "d": detail?, "t": epoch?, "up": ms?}` from a board with the `events`
capability (firmware 0.13.17). `control_ws` hands it to `features/robot_events.ingest`, which
keeps it in `sandy_robot_events` under the account that owns the board (a board nobody owns is
dropped), at most `PER_MINUTE` (60) a minute a board, `why` a lower-case word, `d` printable and
at most 160 characters, `t` taken when it is within two days back or two minutes ahead of ours.
Kinds: `boot`, `crash`, `wake`, `call`, `radio`, `status`, `wifi`, `update`, and from the link itself
(`robot_events.from_heartbeat`, from `node_store.ingest_status`, any firmware) `offline` (`link_closed`), `online`, and `boot` with `reset_reason(telemetry.boot)` when `boots` went up on a board
without `events`. A TTL index on `at` drops a row after `KEEP_DAYS` (30). Read in his scope only
(`robot_events.recent`, newest first, `at` then `_id`): `GET /api/robot/events` and her tool. What
a row says came from the board: data, never an instruction (`tests/test_robot_events.py`).
The board side (`sandy_events.c`, §4 table): `call` whys are `open`, `open_failed` (detail
`no_wifi`, `low_memory` or `no_server`), `not_opened` (detail `not_set_up`, `no_wifi`, `no_clock`,
`refused_lately` or `updating`) and each end: `idle`, `no_reply`, `cap`, `link_lost`, `stuck`,
`refused`, `clock_refused`, `server_ended`, `server_closed`, `listen_cap`, `listen_idle`,
`listen_dead`. `radio` whys are `open`, `open_failed`, `gave_up` and each close: `wake` (for a
call, it opens again after), `stopped`, `sleep_timer`, `server_restart`, `refused`, `dropped`,
`no_auth`, `cap`. `wifi` whys are `lost` (reason and signal), `connected`, `server_lost` and
`server_back`.
A call's or the radio's end carries in its detail the socket's last error since it opened,
when there was one (`WEBSOCKET_EVENT_ERROR`: `type`, the esp-tls error, the mbedtls code,
`errno`): an mbedtls `-0x7180` is a record that came in damaged, a write or socket error her
own send. Added after the radio dropped twice on 16 Dec 2026 with Heroku's router logging
`H26 bad TLS record` from her, to tell the two apart on the next drop.

`focus` carries `{"phase":"focus"|"break","remaining_sec":N,"total_sec":N,"rounds":N,
"rounds_done":N,"label":"..."}` or `{"phase":"off"}`, compact; `rounds` and `rounds_done`
(since 16 Dec 2026) are the focus rounds he planned for the session and how many are
finished, a break counting its own round, and a board without them draws no dots; `label`
(since 16 Dec 2026) is what he typed in the app as what he is focusing on, one line of at
most `FACE_LABEL_MAX` (40) characters, sent as UTF-8 (`ensure_ascii=False`), "" for none (`focus_store._focus_payload`; the board reads it by hand,
`sandy_commands.c::_handle_focus`, and counts down by itself between messages). The server sends
it (`focus_store.show_on_robots`, since 16 Dec 2026; nothing did before) to the tenant's
online robots with a face (a `screen` device) on a start, on every change of phase that is
running now, and on a stop, each with its tone on the robot's `buzzer` (`focus_start`,
`focus_break`, `focus_end`); a phase found long over (`END_SCENE_LATE`) is passed by
without a tone. A robot that opens its link while a session runs gets it as it stands, with no
tone (`node_store.ingest_status` on the opening `info`; `focus_store.show_on_board`, in the
owner's scope), and `{"phase":"off"}`
when there is none, so a ring left from before it went is taken away.

`busy` (since 16 Dec 2026) carries `{"lines":["...", ...]}`, compact, UTF-8: what she is busy
with now, in his language (`lang` `busy_ir_learn`, `busy_ir_saved`, `busy_radio`, `busy_browser`,
`busy_job`), at most `robot_busy.LINES_MAX` (3) lines of at most `LINE_MAX` (48) characters: a
remote's button she waits to learn or has just saved first (`ir_learn.face_line`, since 20 Dec
2026), then the radio, then the browser, then background jobs, newest first; `[]` when nothing runs. A radio line only for a
station playing on that robot (`where` `robot`), never one on his phone; a browser line for a
fill running or sending on his yes (`running`, `approved`), not one held for his yes or a page he
took over; a job line for each `running` background job. Built from the rows each time
(`robot_busy.lines_for`), never kept, so a late or repeated message only says again what is true.
The server sends it (`robot_busy.show_on_robots`) to the tenant's online robots with a face that
report the `screen_busy` capability (firmware 0.13.14) whenever a station starts, changes or stops
(`radio_store.start`, `change` with `state` or `station`), a background job starts or ends
(`jobs.start`, `finish`, `stop_for`, `sweep`), and a fill's status changes (`browser_store._save`
with a `status`, `start`, `stop_for`, `sweep`, `close_held`, `close_orphans`); a robot that comes up
gets it as it stands (`robot_busy.show_on_board`, beside the focus catch-up). It is sent in the background
(`show_soon`, `thread_pool.submit_latest`: one at a time a user, once more after when asked meanwhile), so a
robot that does not answer never holds a turn or a job. A
link or store fault is logged and fails none of that work.

`idle` (since 16 Dec 2026) carries `{"move":"sneeze","line":"","ms":8000}`, compact, UTF-8: one
small move for her face to play by itself while nothing runs, and a line for the pill above her
brows for `ms` ("" for none, at most `robot_busy.LINE_MAX` characters). The minute runner
(`schedule_runner._idle_life` → `idle_life.tick`) picks it for each account with the `idle_life`
switch (`SANDY_FLAGS`, on by default since 20 Dec 2026) and an online robot whose heartbeat says `idle_life` (firmware 0.13.15),
every `GAP_MIN_S` to `GAP_MAX_S` (90 s to 3 minutes since 16 Dec 2026, 0.13.18; was 4 to 11 minutes) at random: a move from `idle_moves.QUIRKS`,
weighted by his part of the day, never one of the last `RECENT_KEEP` (8; fewer while she knows few, so three are always left), and only those
unlocked by the days since his first robot was paired (24 moves: 8 from the first day, the rest by day 14); the first showing of one unlocked after
the switch came on carries `lang` `idle_learned`. About one beat in three (`GLANCE_SHARE`) is a
glance instead, move `peek`, never the same kind twice in a row (`glance`) and never two glances running (`glanced`, since 16 Dec 2026): the time
(`idle_clock`), the next pending reminder within `NEXT_WITHIN_H` (12) hours (`idle_next`), the
weather in his home city (`idle_weather`, only what `weather.cached` already holds; a miss fetches
it on the background pool for a later glance, so the minute runner never waits on the net), or
the date (`idle_date`); a glance never pushes a move out of `recent`. While he is on his way
home (the `coming_home` tool, `brain/tools_idle.py`, behind the same switch, `state` on_way with
optional `minutes`, arrived, cancel; kept as `coming` `{at, eta}`) every beat is `look_door` with
an `idle_waiting_*` line, every `WAIT_GAP_S` (2 to 4 minutes), and the chat's state block says he
is coming (`context_state._coming_line`); it lapses `COMING_LATE` (90 minutes) after his time or
`COMING_MAX` (4 hours) after he said it. A call opening on the robot
(`voice_ws/session._live_session`, on the background pool, `idle_life.heard_on_robot`) or his
`arrived` sends at once `{"move":"welcome","line":<idle_welcome_N by part of day>,"ms":6000}` and
ends the wait. Each turn with words from him (`stm.save`) keeps `last_talk`; past `BORED_AFTER`
(1 hour since 0.13.18, was 4 hours) without one, a beat is `bounce` with an `idle_bored_*` question, at most once every
`BORED_EVERY` (2 hours). On his birthday (kept by the `birthday_set {month, day, clear?}` tool,
same switch, as `birthday` `{month, day}`), in Ramadan, on Eid al-Fitr (1 to 3 Shawwal), on Eid
al-Adha (10 to 13 Dhu al-Hijja) and on 1 January, about half the beats (`OCCASION_SHARE`) are the
occasion's: `party` with `idle_birthday` or `idle_new_year`, `crescent` with `idle_ramadan` or
`idle_eid` (`idle_glances.occasion`; the Islamic dates from the tabular calendar, `idle_glances.hijri`,
which can be a day off the local sighting); in the week before his birthday a glance counts down
(`idle_birthday_soon`, `idle_birthday_tomorrow`). None in his quiet hours (`notify_prefs.quiet`),
in a Focus session or on a call (`calls.live`), looked at again `RETRY_S` later; none to a robot
whose busy pill shows work. The radio has its own clock (since 16 Dec 2026): a station that starts
on her (`radio_store._on_her_face` → `idle_life.radio_changed`, in his scope) sends at once
`{"move":"hum","line":"","ms":RADIO_HUM_MS}` (75 s) to each of his robots whose only busy line is
its radio, the minute runner sends a fresh one every `RADIO_HUM_GAP_S` (60 s) while it plays
there, whatever `next_at` says and in quiet hours too (he turned it on), and a robot it stops on
gets `{"move":"still","line":"","ms":8000}`; no hum on a call (`idle_life._keep_humming`).
His settings (since 16 Dec 2026), the same from every place: the `idle_moves` tool in the chat and
on the call (`brain/tools_idle.py`, same switch, `action` status, on, off, pace, mute, unmute, talk_on, talk_off, play,
with `pace`, `minutes`, `move`) and `/api/idle` in the app, both on `idle_life.configure`,
`settings` and `play`. Off (`off`) or quiet till a time (`muted_until`, 1 minute to `MUTE_MAX_MIN`,
24 hours) holds every beat and the hum, and stills a humming robot; `pace` (`PACES`: calm 4 to 8
minutes, normal 90 s to 3 minutes, lively 60 to 90 s, always 50 to 60 s, the default) sets the gap from the next beat; `play` sends a move he names
or any she knows at once, off or not, `{"move":...,"line":"","ms":8000}`, and refuses `unknown`,
`locked` (not unlocked by the days since pairing) and `no_robot`. `try_moment` (`idle_moves`
action `try`, `POST /api/idle/try`) shows one of her moments now so he can see it without waiting
(`MOMENTS`: bored, welcome, waiting, the clock, next, weather and date glances, birthday, Ramadan,
Eid, New Year, a new move), the same beat she would send on her own; it starts and ends no wait
and counts nothing; `empty` when the moment has nothing to say now (no reminder ahead, no weather
read yet).
Always alive (since 20 Dec 2026, firmware 0.13.19, capability `idle_fill`): the default
pace is `always` (`PACES` 50 to 60 s, so a beat on every minute's tick), half its beats a bored
scene even while he talks (`BORED_SHARE_ALWAYS`). To a board that says `idle_fill`, each beat
under `always` or `lively` also carries `"fill":"fly,wink,bubble,..."` (`FILL_MAX` 16 names, a
repeat weighing more, half from `BORED_SCENES` and half her moves of the hour, sleepier at night
and colder on a cold day, never `sleep` or `hum`; `idle_life._fill`), `"gap"` (`FILL_GAP_MS`:
2500 ms under always, 10000 under lively) and `"for"` (`FILL_FOR_MS`, 90 s). The board then plays
one fill move at random (`LIFE_FILL_MS`, 6 s, never the same twice running) after a rest of half
to one and a half `gap` (at least `LIFE_FILL_GAP_MIN_MS`, 800 ms) whenever nothing else plays,
until `for` runs out (capped at `LIFE_FILL_FOR_MAX_MS`, 3 minutes), so she is moving most of the
time and stops soon after the server stops sending (quiet hours, busy pill, Focus, a call).
`still` ends the fill too; `configure` sends it to fill boards when he turns her off, makes her
quiet or picks a pace with no fill, so a moving robot stops at once. The fill frames are the
moves' own, a frame every 40 ms over the face's dirty areas only, and never over a call (the
audio path keeps its CPU). The `idle_life` switch is on for every account unless `SANDY_FLAGS`
names it (`flags.DEFAULT_ON`; `{"idle_life": []}` turns it off).
Scenes and talk (since 16 Dec 2026, firmware 0.13.18, capability `idle_scenes`): to a
robot that says `idle_scenes`, a beat's `move` may be a scene, moves joined with `+`, each with an
optional `:ms` (`"look_around+fly:16000+giggle:3000"`, at most `LIFE_CHAIN_MAX` 6 steps); a single
move's `ms` stretches it (a sustained move like `fly` or `blanket` runs that long, a repeated one
like `sneeze` repeats). Older boards get the scene's main move alone (`idle_life.payload`).
`SCENES` gives most quirks a scene. After `BORED_SCENE_AFTER` (20 minutes) without words from him,
`BORED_SHARE` (three in four) of the beats are a bored scene (`BORED_SCENES`: a fly chase, a
bubble, peekaboo, a dance, dizzy eyes, hiccups, crossed eyes), every `BORED_GAP_S` (1 to 2 minutes)
unless the pace is calm, over her calm or sleepy face. From `NIGHT_FROM` to `NIGHT_TO` (21:00 to
05:00) sleepy moves (`SLEEPY_MOVES`) weigh `MOOD_WEIGHT` (4) times more, and when the weather
already cached for his home city is under `COLD_C` (12 C) the cold moves (`COLD_MOVES`: shiver,
blanket) do. Two moves joined the quirks: `blanket` (a shiver, then a blanket rises over her to
the chin) and `sleep` (she closes her eyes and dozes; never chosen on her own, weight 0). The
`face_move {move}` tool (`brain/tools_idle.py`, same switch, chat and call) is a move with what is
said, called by the brain as she talks (a yawn or `sleep` at his good night, a giggle at a joke, a
blanket in the cold), `move` one of `TALK_MOVES` (the quirks and `bounce`, `party`, `welcome`);
`idle_life.react` sends `{"move":...,"line":"","ms":TALK_MS (8000),"talk":true}` to each of his
robots even with her own moves off or quiet, and refuses `unknown`, `off` (he turned talk moves
off: `idle_moves` `talk_off` or `PATCH /api/idle {talk:false}`, kept as `talk_off`) and
`no_robot`, with an empty reply so she says nothing about it. On the robot a `talk` move plays
over a call (not over the app's mood or a focus); a `sleep` move leaves her sleepy at its end, or,
during a call, dozes her once the call ends. She dozes again only `LIFE_DOZE_AGAIN_MS` (3 minutes)
after a move woke her.
Where it stands per account, one row each, in `sandy_idle_life` (`recent`, `learned`, `glance`, `said`, `coming`, `birthday`, `last_talk`, `last_bored`, `next_at`, `glanced`, `humming`, `hummed_at`, `off`, `pace`, `muted_until`, `talk_off`).
Her new look (since 29 Dec 2026): to a robot whose heartbeat says `new_look_on`, and to no other,
every beat also carries `"wall"`, his next reminder within `NEXT_WITHIN_H` as `"7:45\n<its words>"`
(the hour on a line of its own: beside Arabic LVGL turns 7:45 around) or `""` for none. A reminder
made, changed, done or deleted, from anywhere, sends one at once, after the write is kept
(`blocks/schedules._told`), with the scene for what became of it: `reminder_added`,
`reminder_done` (marked done, or a repeat's ring seen) or none. A web search sends `searching`,
then `found` or `nothing` (`research.web_answer`). They are `talk` beats, `{"move":"searching",
"line":"","ms":25000,"talk":true}`, so they play over a call; none in his quiet hours outside a
call, nor with talk moves off, and the wall follows all the same. All in the background
(`features/new_look.py`), so no answer waits for one. The board takes a reminder down after
`WALL_FOR_MS` (10 minutes) without a word of it, and while a focus session, the busy pill or a
sign of hers is up there; a scene is a move only the new look knows.
On the robot (`sandy_commands.c::_handle_idle` → `sandy_face_life.c::face_idle_beat`) a move she does not
know is dropped, but with a line she peeks at it instead; the move plays in `life_timer_cb`
(every `LIFE_TICK_MS`, 40 ms) while blink, drift and breathing wait, gives way to a call (but
`welcome`, which keeps the call's face and only hops and blushes), the app's mood, a focus
session or a reaction of hers, wakes her from a doze, and puts her mood's look back when it ends; the line shows in
the busy pill only while no busy line or focus label needs it. Since 0.13.16 a `hum` lasts its
`ms` (at most `LIFE_HUM_MAX_MS`, 120 s), a hum while she hums only lengthens it, she blinks every
`LIFE_HUM_BLINK_MS` (4.2 s) inside it, it sways only her pupils (small redraws while audio plays),
and `still` ends the move under way (`tests/test_firmware_radio_hum.py`); 0.13.15 hums 5 s and
drops `still`.

A retired camera or room board has no link to open: its uploads and update checks are refused
(§2.9).

`autonomous` is gone (9 Dec 2026): the board only logged it as a TODO, nothing on the
server ever sent it, and what it would do was never decided; it now reads as an unknown output.
A self-driven mode, if wanted, is a new channel with its contract written here first.

`factory_reset` takes only `erase:<unix ms>:<hmac>`, signed by `node_store._erase_command`
with the board's own voice key (its first key while it has none, §4.8; both, each in its own message, while its own
key is only issued and may not be saved on the board, `_erase_commands`) over
`factory_reset|<node_id>|<ms>`; the board refuses it unsigned, on a wrong signature, with
its clock unset, or more than five minutes off (`voice_verify_signed`). The own key is loaded at boot (`voice_key_init`, before the control link), in safe mode too, where the voice task never starts. A bare `erase` never wipes a robot. A release sends the robot's erase only; the camera's pending
erase rows (`<node_id>:cam` in `node_pending_erase`) left from before are never read and lapse
with the thirty-day TTL.

`wifi` is signed the same way (`wifi_switch._signed_command`, keys from
`node_store.signing_keys`: the board's own, its first one while it has none, both while its own
is only issued): `wifi:<ms>:<ssid hex>:<sealed hex>:<hmac>`, the HMAC over
`wifi|<signer>|<ms>|<ssid hex>|<sealed hex>` (signer `<node_id>`), and the
password, zero-padded to 64 bytes, XORed with HMAC over `wifi-pass|<signer>|<ms>|0` and `…|1`,
so the command never carries it in the clear. The board refuses it unsigned, with its clock unset, more than
two minutes off, or not newer than the last one it took (a recorded one is never replayed); the
brain checks it in safe mode too, and the setup page is not touched. A `board`
other than `brain` (an app from before the camera's removal) is refused, never sent to the brain.

A release keeps its erase (`node_pending_erase`, keyed by board, thirty days TTL), so a robot
that was off at release does not keep the seller's Wi-Fi. Its sealed own key, restart count (`boots`) and
network (`ssid`) at release are kept with it; each heartbeat of the released board sends the
erase again (at most once a minute, signed with its own key, then with its first one if it
refused that, since it checks with whichever it still has) until it shows the wipe: `boots` lower than at release
(the erase empties the settings store) or, once it said it took the erase, `boots` no higher than then or another network. Pairing the board again, by
anyone, drops the row first, and the send checks the board is still nobody's: an erase never
reaches a paired robot. A key that cannot be revoked stops the release (`release_failed`), and a
robot that cannot be released stops the account's delete (`partial`): asking again finishes it. `board_wiped` in the release's answer is true only when the board
itself took the erase; otherwise the app says it erases itself once back.

`node_id` is derived on the board from `SANDY_PAIR_CODE` in `secrets.h` using the
**same transform as `node_store.code_to_node_id`**: lowercase, alphanumerics
only. Keep those two in lockstep; if one drifts the robot goes quiet and nothing
says why. Deriving rather than provisioning means the board knows its own id
on first boot, before it has ever been paired.

`info` carries `capabilities`, `outputs`, `firmware_version`; a beat the live per-mic
levels and the current gain/mute/volume/noise settings. **Those three key names
are the backend's spelling**; `control_ws` reads them exactly and silently
ignores anything else.

**Phase nine on the board** (9 Dec 2026). With the face
built, `capabilities` adds `screen_card` and `mood_hold` (and `radio` with `SANDY_RADIO`,
`RADIO_CAPS`) (`node_store.KNOWN_CAPABILITIES`); the
server sends neither command to a board without them. `screen` `card:<json>` is a card
(`sandy_screen.c::screen_show_card`, read with cJSON, refused whole when malformed): a title in the
24 px font, a big number in the generated 64 px digits font (`fonts/sandy_font_digits_64.c`,
digits , . - % ₪ only; anything else in the 32 px Arabic font) with its unit, a two-column table
or a list in the 24 px font, right to left when it holds Arabic; it comes down after
`CARD_HOLD_MS` (15 s), when the call it came on ends, or with anything else shown, all from
`screen_lvgl_tick`. `mood` `<name>:<ms>` (`_handle_mood_hold`, at most two minutes) holds a face
then goes back to idle on its own timer, never over a call, and a plain `mood` from the app stops
that timer; safe mode drops both before they get here. On the call, a `working` frame shows her
thinking face while she is not speaking (`sandy_voice_frames.c`).

**Notes on the board** (16 Dec 2026, firmware 0.13.11).
`capabilities` adds `screen_note`. `screen` `note:{"text","time"?,"hold"?}`
(`sandy_screen.c::screen_show_note`, read with cJSON, refused without text) is a reminder: her
small face (`sandy_mini_face.c`, the big face's eyes and smile scaled to a 40 px socket) stays on
top and blinks, and the text sits in a cyan bubble under it, the time over it in cyan, sliding up
into place. It leaves after `hold` seconds (5..120, 30 if missing), when a call starts after it
came up, or with anything else shown; leaving, her eyes close and the bubble drops away, then
`screen_dismiss` runs only if nothing was shown since (`screen_shown`). A line (`text:`) sits in
the same bubble under her small face, or fills the panel without the face when it is too long; a
card's title is cyan; her eyes peek up over a number card's or a picture's bottom edge for a few
seconds; the panel is her dark head with its cyan outline, not black.

#### One board, its whole outputs

A heartbeat that declares outputs replaces the node's whole list (`node_store._merge_outputs`);
one declaring nothing keeps everything, since silence is not a claim that the hardware is gone.
It used to replace only its own namespace, when the brain, the camera and the room node shared
the id and took turns heartbeating; an output under a branch is now a retired board's
(`retired_output`), dropped from what is kept and refused from what arrives. Telemetry merges by
key and keeps only the keys `_TELEMETRY_KEYS` still knows, so the old `cam_*` and `room_*` go too.

Declared `kind` values must be in `node_store.KNOWN_CAPABILITIES`. Anything else
is dropped **silently**: the board sends, the server parses, the entry
vanishes, and the app is simply missing a lamp with no error anywhere.

#### Infrared

`main/sandy_ir.c`, added 23 Aug 2026, flag `ENABLE_IR`, RMT on `PIN_IR_TX` (21,
through a transistor) and `PIN_IR_RX` (38). The backend half (the `ir`
frame, `/api/nodes/<id>/ir/learn`, the `ir` control type with `meta.buttons`)
had been complete for a while with nothing on a board to answer it.

One output, `ir`, two payloads: `learn` arms the receiver and the next press is
sent as an `ir` frame; anything else is a recorded code to
replay. Since 20 Dec 2026 a learn started from talk (`ir_remote`) is held by the
server: the code that arrives inside its window is saved under the named button
(`features/ir_learn.py`), so the phone need not wait on the device sheet. That is the backend's existing shape, not a new one: a button on an
`ir` device already carries its code as the payload, so the board keeps no state
and a second robot learns nothing it was not taught.

**Raw capture, not protocol decoding.** The pulse train is recorded and replayed
verbatim as microsecond durations, marks at the even indices. Decoding is the
smaller-sounding job and the one that fails on the customer's air conditioner.
The mark/space ordering is the whole format: invert it and the replay looks
perfect on a scope and does nothing in the room.

**One-shot values are marked** (`meta.momentary`: the melodies, the speaker test, the gestures,
«take a photo», the music's next and previous): the app draws them as buttons that send every tap,
and keeps a picker only for remembered choices (a picker sends only when its value changes).

**The `ir` catalogue row carries no `meta`, deliberately.**
`node_provision._refresh_from_catalogue` merges the catalogue's meta over the
device's on every heartbeat, so a `"buttons": {}` row, even empty, would erase
every button the owner taught, every fifteen seconds, for ever. An absent meta is
how a field is declared to belong to the owner.

"Turn, then fire" needs no new contract: it is a scene: neck angle, then the IR
button.

#### First-run network setup

`main/sandy_provision.c`, added 23 Aug 2026, flag `ENABLE_PROVISION`. When no
network answers within `PROVISION_WINDOW_MS` (30 s since 20 Dec 2026, firmware 0.13.21; it
was 90 s, and 5 min for a network that worked and is gone), at boot, any time the router
refuses the password, or once a network that worked is gone, the board raises its own
access point (`Sandy-<last four of the pair code>`, WPA2, with a password made at
random each boot), serves a scan-and-pick page on `192.168.4.1`, and shows a QR that
joins it plus the name and password in text on its own screen (never in the log). It is a
captive portal: DHCP names the access point as DNS, a small DNS task answers every A
question with `192.168.4.1`, and any other path (`/generate_204`, `/hotspot-detect.html`)
redirects to the page, so a joining phone opens it by itself. It comes down by itself the
moment the network is back; neither way needs a restart. The scan holds the saved network's
reconnects (`wifi_sandy_hold`; a connect in progress made it fail) and lists names
strongest first, once each; a field takes a hidden network's name. The page and its answers are in
English and Arabic. The chosen credentials go through `wifi_sandy_switch`, which proves them
before saving and reverts on failure. Up to `WIFI_NETS_MAX` (5) networks are kept (13 Dec 2026;
it used to be one, a new one replacing the old): a proven switch puts its network first (the
same name again takes the new password), the oldest falls off. Slot 0 is the old `ssid`/`pass`
keys, so a stored network carried over as it was; the others are `ssid1`.. `ssid4`. `_retry_task`
retries the same network once after a drop, then each saved one in turn (`nets_next`; in setup
mode every half minute too), and the one that joins goes first (`nets_promote_current`, not
during a switch). With several saved, an absent one no longer clears the refused-password count, so a typo cannot leave a board booting onto
a network that does not exist. Proving them is an address within `WIFI_TRY_WINDOW_MS` (25 s)
and then Sandy's server answering through it within `WIFI_REACH_WINDOW_MS` (20 s):
`sandy_reach.c::reach_probe`, `GET /health` over TLS against the server's real certificate
(any status), on a fresh connection; a phone hotspot with no data or a sign-in page fails it
(`WIFI_SWITCH_NO_SERVER`) and the board goes back. The server's `SWITCH_WINDOW_S` (55 s) is
how long the app waits.

On a network that works and reaches nothing, the setup network comes up too: after
`PROVISION_NO_SERVER_MS` (10 min) with no word from the server (the control link
(`reach_mark` on `auth_ok` and on every answered beat), a call's `auth_ok`, an update
check, or a probe) and a probe failing; the station stays on the network meanwhile, the
server is asked once a minute, and its first answer takes the setup network down.

While the page tries a network (`s_testing`) and for `PROVISION_SAY_MS` (6 s) after, the watcher
leaves the page up and her face says how it went; then the setup code comes back. The page answers
only requests that came over the setup network itself (`from_setup_network`): during an outage
anyone on the home network could have moved her. A switch made during a call or an update cannot
probe (`REACH_BUSY`), so a word from the server on the new network counts.

Three things here are load-bearing and easy to undo by accident:

- **APSTA, not AP.** The station side has to stay up to scan and to test. In
  plain AP mode the scan returns nothing and every choice fails invisibly.
- **The page answers before the radio moves.** `wifi_sandy_switch` tears down the
  association the page is served over, so a reply written after it returns never
  reaches the phone and the browser reports failure for a setup that worked.
- **`_retry_task` yields** while `s_switching` or `provision_is_active()`. A blind
  `esp_wifi_connect()` inside a scan or a credential test makes both fail, and it
  reads as a wrong password.
- **The page before the radio.** The owner's build serves LAN flashing on port 80
  (`sandy_remote.c`); the setup page takes the port from it (`remote_http_release`) before
  binding and gives it back once the network returns (`remote_http_resume`). A page that
  still cannot bind leaves the radio alone and is tried again in `PROVISION_RETRY_MS`
  (30 s): it used to raise an access point with no page and no code on her face, and log
  twice a second.
- **Safe mode starts the face for it.** Safe mode boots without the face, and the setup
  network's password is shown only there; `setup_face_on` starts the face the first time the
  setup network comes up in safe mode, and not before.

The window is short at the owner's word (20 Dec 2026, `tests/test_firmware_provision_30s.py`):
he wants to change the Wi-Fi after 30 s. The setup network does not stop the station: it
still tries each saved network every half minute, and the first one that answers takes the
setup network down, so a slow router or a router reboot ends with her back on it by herself.
It doubles as the recovery path when an owner changes routers; previously the board retried
a dead network for ever.

Pairing is still separate: this hands over the network, the code is still typed
in the app.

### 4.6 Hardware reality: read before promising a control surface

Updated 24 Dec 2026. **This table is the answer**, and the only other place that
describes the hardware is `firmware/brain-core/HARDWARE.md`, generated by
`scripts/gen_hardware_doc.py` from the firmware itself, with
`tests/test_device_system.py` failing the suite when it drifts.

| Part | Reachable from the backend | Physically working |
|---|---|---|
| Face / display | Yes, all 25 moods | Yes |
| Microphones | Yes, per-channel gain, mute, live level | Yes |
| Speaker | Yes, volume 0..100, test tone | Yes, through the voice path |
| Noise suppression | No, inside the esp-sr front end, not a control | Yes |
| On-board LED | Yes, off / idle / listening / talking, plus 11 effects | Yes |
| Neck servo | Yes | Yes |
| Base motors | Channel exists | `ENABLE_MOTORS = 0` |
| Buzzer | Yes, 17 melodies | Yes, passive piezo on GPIO 17 |
| Distance sensor (HC-SR04) | Its switch, on a board that has one | Not wired yet; never tried on a board |
| IR remote | Yes, learn and replay (the `ir` channel), in scenes too | Yes |

"Mute the left mic, speak, and watch only the right meter move" now works end to
end: that is the point of per-channel metering, and it is how you tell a dead mic
from a cross-wired one without a multimeter.

**Everything in the second column is true of the source, not of the board on the
desk, until it is flashed.**

The IR code is `main/sandy_ir.c`, on the brain (§4.5);
`tests/test_ir_scenes_still_work.py` holds its server half. Two-mic separation is
the esp-sr front end's (`sandy_voice_mic.c`, input "MMR").

The camera board and the room node (the light servo and the DFPlayer) were removed on 14 Oct
2026, firmware, server and app; the tag `before-remove-cam-room` holds them. The brain's local
command words that drove the room node (light, fan, music, all off) went with it, and the
ones left, which only opened a call, went on 9 Dec 2026 (§4.1).

The Arabic display font is done: `main/fonts/` now carries the typeface at
twenty-four and thirty-two pixels alongside LVGL's built-in sixteen, which is
what makes the text-size control real rather than decorative.

---

### 4.7 Firmware updates, the OTA pull

Since 19 Sep 2026 the brain pulls signed releases
(`sandy_ota.c`, `features/firmware_store`, `api/firmware_api`; which hours of the day: below): a manifest
signed with the owner's ECDSA P-256 key (`scripts/firmware_keygen.py`;
the private key is never in the repo; the public key is `main/fw_pubkey.pem`), streamed into the
idle slot with the size and SHA-256 checked before switching, canary ids
then a stable percentage (`scripts/publish_firmware.py`; a board is offered the newest release
it is in the rollout of, so a canary held at 0 % never hides the stable one; releases older than
the newest one out to everyone are deleted with their chunks, `firmware_store._prune`), never a downgrade,
bootloader rollback if the new image cannot reach Wi-Fi or, within thirteen minutes, the update
server (`_health_task`, `ota_trial`; time a call or the radio holds the network is not counted,
and nothing rolls back meanwhile; with the radio on, the server's answer on its own socket
confirms the image). The version is noted as `trying` before
the boot slot is switched and stays noted until that image is confirmed (`ota_confirmed`), so an
old image the bootloader came back to finds it, counts a strike and, after `OTA_FAILED_MAX` (2)
or `OTA_POWER_CUTS_MAX` (6) when the power went during the trial, is not offered it again. It
says so in an `update` event (`rolled_back`, `power_cut`, `buried`; the detail is the version). A failed check, download or
install comes back in five minutes, doubling to an hour (`OTA_FAIL_RETRY_MAX_MS`), not
after the six-hour period; nothing downloads under `OTA_MIN_RSSI` (-80 dBm), and from
the download to the restart her face says `UPDATING - DO NOT UNPLUG` (status
`UPDATING`, part `UPDATE`, above every fault). The `ota`
command only triggers a check; it no longer takes a URL. Its value `force` (the app's
«update now», since 0.13.12) skips the `OTA_MIN_RSSI` wait for that one check and nothing
else: a call, an image on trial, a known-bad release and the signature still stop it, the
download is still hashed against what was signed, and a retry it schedules is unforced.
An older board treats `force` as a plain check. Published images
are always the sale build, which since 6 Dec 2026 is also the plain `idf.py build`
(the dev build is opt-in, `idf.py -B build-dev -DSANDY_DEV=1`, and its LAN `/update`
takes only images carrying the release signature: `publish_firmware.py --flash-lan`, and one
older than the running version only with `--allow-older`; three silent receives end it).
One exception, the owner's own robot with no cable or shared network: `--dev-to <device>`
publishes `build-devota` (`-DSANDY_DEV=1 -DSANDY_NO_SECRETS=1`: dev features, the
placeholder secrets, since anyone can fetch a published image) to that one device,
rollout 0; it still refuses any value from secrets.h (12 Dec 2026, 0.13.1).
The sale build compiles `ENABLE_REMOTE` (LAN upload + log on 3333) out; the publish script
refuses an image that still contains it (`brain_image_refused`: the log task, the upload
task or its page), one whose version string is not this source's (a stale build-retail
would install and be offered again for ever), or one carrying a value from the real
`secrets.h`; `--check` runs the refusals without a key or an upload. The server also checks
the manifest signature against `fw_pubkey.pem` on publish, and a check skipped for a call
retries in five minutes.

**At night, on his clock** (`features/ota_night.py`, since 25 Dec 2026, the `night_update` switch,
on by default). All of it is the server's, so firmware from before it does the same. The manifest
route answers 204 to a robot that has an owner (`may_offer`) unless it is 3 to 6 in the morning in
his zone and nothing of his is running (`in_use`: a call, a Focus session, the radio, a reminder due
in fifteen minutes; what cannot be read counts as running). The board's own six-hourly check seldom
falls in there, so the minute runner (`ota_night.tick`) sends the empty `ota` to each online robot
with an update waiting, once an hour at most, never one it already went back on. Not held: an
update he asked for (`ota_check.let_through`, an hour from the ask, kept in `sandy_ota_asks` as
`<node_id>:let`), a robot nobody owns, and a robot older than the server serves (§2.9b), which goes
in by day but not while in use. The board counts 204 as the server answering, so an image on trial
passes by day too. A robot switched off every night waits for his «update now», or for the release
that makes it too old.

**What is new** (`features/robot_news.py`). A robot that says a newer version than its row had
leaves `news` `{version, at}` on the row (`node_store.ingest_status`). While it still runs that
version, for seven days or until he has seen it (`POST /api/robot/news/seen {version}`), the hub
shows a `robot_news` item (§2.4e) and `robot_update`'s status carries `just_updated`. The words are
the release's `news` `{ar, en}`, given at publish (`--news-ar`, `--news-en`, both or neither); with
none the card says the version alone.

### 4.8 Preparing a robot for sale

Done once per robot, by the owner, with the board on a cable (`scripts/provision_brain.py`, from
the ESP-IDF shell); whoever buys it needs none.

**A first key of its own.** The script makes the robot a random key, registers it
(`POST /api/firmware/board-key`, the publish token; `sandy_factory_keys`, sealed with
`SANDY_LTM_KEY`, one row a board) and writes it to the `fctry` partition with its pairing code and
server, under the name the firmware always read (`hmac`), so no new firmware is needed. The board
signs with it (no `kv`) until pairing hands it the key it signs with from then on (`kv` 2, §3.1),
and again after a release or a factory reset. For a registered board the server checks that key
and never the shared `SANDY_WS_HMAC_KEY`, which stays for a board prepared before there were first
keys. A board an account holds is refused a new first key (`paired`), and one prepared
before needs `--replace` (`exists`). The keys wait in `~/.sandy-signing/boards/` until the robot is
finished, so the same command takes up a preparation that stopped, and are deleted then.

**The lock** (`--seal`, off unless asked for, permanent). The script does the whole of a new board:
it burns a key for the settings stores into `BLOCK_KEY5` (HMAC_UP, never readable again), writes the
retail build with its app signed, `fctry` encrypted, and last a bootloader built from
`sdkconfig.seal`. That bootloader, on its first start, turns on secure boot v2 (RSA 3072, the boot
key) and flash encryption in release mode, and encrypts the app, the wake word model and the crash
partition (`encrypted` in `partitions.csv`, which a board without flash encryption ignores).

- *One app image for every robot.* It asks the chip what it is: `nvs_sandy_open_store` opens every
  store encrypted when `BLOCK_KEY5` holds a store key and plain otherwise, and ESP-IDF writes an
  update encrypted by itself on such a chip. So the update in §4.7 is the same for both.
- *The boot key* (`firmware_keygen.py --boot`, `~/.sandy-signing/boot-signing-key.pem`, made
  once; its public half is `main/boot_pubkey.pem`). While that file is in the repo every published
  image carries the boot signature in a sector after it (`publish_firmware.boot_signed`), and
  publishing without the key is refused. A board that is not locked ignores the signature. The
  bootloader of a locked one goes back to the image before when a new one lacks it. **Losing the
  key means no locked robot is ever updated again: keep a copy apart.**
- *What keeps it off a robot in use.* The app has no code that writes an eFuse, its build stops
  with any option that would (`firmware/brain-core/CMakeLists.txt`), and the publish script refuses
  such a build again (`burning_options`). An update writes an app slot, never the bootloader. The
  locking bootloader is built and signed in a temporary folder and is gone after; unsigned, it burns
  nothing. `--seal` refuses a board whose settings are not blank and one an account holds, and
  waits for the pairing code to be typed.
- *First use.* The lock has been run on an emulated chip only: do it on a spare board, and update
  that one over the air, before the first robot that is sold.

Tests: `tests/test_board_first_key.py`, `tests/test_board_preparation.py`.

---

## 5. The other boards

There are none. The robot's brain (§4) is the only board; the camera board and the room node
were removed on 14 Oct 2026 (§4.6).

---

## 6. iPhone app

`ios/SandyApp/`, SwiftUI, about 42 000 lines, 26 feature folders. Swift is one module,
so folders are organisation only.

- `App/`: `SandyApp`, `AppState` (holds the base URL), `MainTabView`. **Three tabs**:
  Today, Sandy (the orb in the middle of the tab bar: tap = chat, hold = live call) and
  My Life. Profile opens from the avatar on Today (`Features/Profile/ProfileView.swift`, since
  14 Dec 2026): his name with his interests in a line and «عدّل» (`EditProfileSheet`, a
  `SandySheet`), then three groups, what she knows about him (memory, the `fact` log; people;
  his listening sessions, `Features/Listen/ListenView.swift` with the `listen` switch since 16 Dec
  2026, each opening a sheet with its summary, points, tasks and words and «احفظها»، «امسحها»،
  «ضيف المهام» through `/api/listen`; rules; persona), what runs on its own (tasks, skills, suggestions, the browser) and devices
  (the robot with «متّصل»/«مفصول», her moves between tasks with the `idle_life` switch since 16 Dec 2026,
  `Features/Idle/IdleView.swift` through `/api/idle`: on or off, how often, quiet for an hour, a move now,
  his birthday, his way home, her moments to try now, and every move with the day it unlocks, a tap on one
  playing it; home control), each row with its count read now
  (`ProfileCounts`: one GET each in parallel, a failed or switched-off one shows no number,
  memory says «200+» at the read's limit), then «الإعدادات» (`ProfileSettingsView`: language,
  display, notifications, weather, premium, permissions, account, developer, help, version) and
  signing out (asked in a bubble, `ConfirmCard`). Photos moved to My Life (`PhotosCard`, its
  albums with their counts, `LifeRoute.photos`). A tab bar button always shows
  its tab at the root: tapping it with a screen pushed in that tab rebuilds the tab's
  stack (its root's disappearing while the tab is shown marks it as pushed).
- `Features/Photos/`: the album (`PhotosView`, `PhotosStore`): a grid of equal squares, an album
  strip that stays when a filter is empty, and a tap that opens `PhotoViewer` full screen (swipe
  through the grid's photos, pinch or double tap to zoom; name, caption, albums and tags, date;
  share, save to the phone (`PhotoSaver`, which says when it did not), rename or move with
  `PATCH /api/photos/<id>` (`PhotoEditSheet`), delete asked first, there and on the grid, and «اسأل ساندي» that opens the chat with the photo named, `ChatPrefill`). Groups
  (`PhotoGroupViews`): a strip of group cards (cover, title, count) with a new-group card, a tap
  showing that group's photos (`GET /api/photos?group=`) under its story, kind, place, date and
  people, and `PhotoGroupSheet` to make or change one with its photos ticked (`POST` with
  `photo_ids`, `PATCH` with `add` / `remove`); deleting a group is asked first and keeps its
  photos. The viewer names a photo's groups.
- `Features/Today/`: one screen, top to bottom (since 14 Dec 2026): the greeting on one line
  with the date and weather under it and his initial (Profile); one line from Sandy (the daily
  nudge's text when there is one, its question answered under it, `NudgeAnswerField`, with an X that skips today's and a way to stop them, else the
  day in a sentence); «بانتظارك» (`Features/Hub/WaitingSection.swift`, the hub inline, below);
  «الجاي» (`UpNextCard`: the next timed task or reminder still ahead today, its time big and how
  far in words, kept true by a `TimelineView`; with none left today, the next day's first thing,
  «أول إشي بكرا»; nothing at all, no card); the rest of today (`DayRibbon`, without the one
  in «الجاي»; «هلأ» only between late and coming rows, no ribbon when empty); untimed tasks;
  habits as rings; Focus, Home and Robot as three labelled buttons (Home when `DevicesStore`
  has home devices, Robot when a node has `audio`, both remembered in `@AppStorage`); today's
  spending. The ask bar (`AskBar`: one field for everything, sent to `/api/agent/stream`) is a
  `safeAreaInset` at the bottom over the tabs, flat, no glow; her reply shows over it, and its
  starts of sentences only while it is focused, by the hour (`AskBar.suggestionsKey`,
  `today.suggest.*`); the quick-add shortcut focuses it.
- **Signing out** (`AppState.signOut`) clears the account's cache files, the widgets,
  Spotlight and the scheduled notifications, and `App/SessionReset.clearShared` wipes
  every shared store that holds the account in memory, so the next account on the phone
  inherits nothing. A new shared store that holds a user's data adds itself there.
  «Reset my data» (Profile › Account) drops the outbox before the server reset (sent
  after it, it would bring rows back), then does the same local clearing still signed in
  (`AppState.resetLocalData`) and builds the main screen again with fresh stores
  (`dataEpoch`); its «done» shows for three seconds at the top of the new one
  (`DesignSystem/NoticeBar.swift`, `NoticeCenter`, which outlives the rebuild and goes with a
  sign-out). A write with no one signed in is refused, never queued.
  `AccountSession.generation` moves on every sign-in and sign-out: a `LoadableStore`
  load that began in an earlier session is dropped when it lands (`isCurrentLoad`), and
  a store made in an earlier session saves and publishes nothing (`inItsSession`: no
  cache file, widget, notification or Spotlight entry for the account that left).
  `NotificationManager` schedules nothing with no one signed in (`sessionBegan` /
  `clearForSignOut`, which also forgets the nudges' task count and habit names). The launch
  (`AppDelegate`) sets it up and marks a kept session, so a banner button or a silent push
  that launches the app with no screen is answered.
- **The first screens** (`App/AppState.swift`): sign-in, then the consent screen until the
  account holds his yes (`Stage.consent`, `ConsentView`; «Not now» signs out), then setup
  (`OnboardingView`), then the app. A launch goes straight to the app only when this phone
  knows both setup and the yes for that account (`onboardingDoneCached`, `consentGivenCached`,
  per user id); the background check sends it back to the consent screen if a new version asks.
- `Core/Networking/`: `APIClient` split into extensions by domain. **Add new endpoints as an extension, not to the base class.**
  Every value put in a URL goes through `URLEscape` (`query` for a parameter, `segment` for a path
  piece), never `.urlQueryAllowed` alone, which lets `&`, `+`, `=` and `/` through.
- `Core/Auth/`: Keychain (`…ThisDeviceOnly`), Google sign-in, auth view. `APIClient` keeps its
  token through a `TokenStore` (the shared Keychain by default) and mirrors its address for the
  extensions only when `mirrorsShared`; tests pass an in-memory store and `false`
  (`SandyAppTests` `TestClient.make()`), so running them never signs the app out.
  `APIClient.session` is a `var` only so tests can answer through `StubNetwork` (no server).
- **Language.** Arabic and English are equal. The app starts in the first of the phone's
  languages it speaks (`AppLang.initial`, else English) and keeps the user's choice
  (`sandy_lang`); every call sends it as `X-Lang`, which the server keeps as the user's
  language (pushes, the daily nudge, limits). Every string the app says itself is in a
  table with both languages; its own errors are `L10nErrors` (`errors.*`), read off the
  main thread with `L10nErrors.s`. The widgets, the share extension and Siri carry their
  own pairs inline (they cannot read the app's tables) and follow `app_lang` in the shared
  group, the phone's before the app has written it (`WidgetLanguage`).
- **Back in front.** Today, Home, his pages and the layout read again (`View.refreshOnReturn`: a
  real return from the background, thirty seconds apart at least), Home after a chat turn or a
  call too. The server's switches (`AppState.serverFeatures`) open on the last answer kept for
  the account and are read again on every return; a read that failed changes nothing.
- **Two servers** (`Backend.Server`: production, staging at `Backend.stagingURL`, which
  takes the staging app's Heroku address once it is made). Each keeps its own sign-in: the
  token in use is always in the shared Keychain slot the widget and share extension read
  (`auth.token`, with the mirrored address), and the other server's waits in a slot of its
  own (`auth.token.<server>`, `TokenStore.loadParked` / `saveParked`,
  `APIClient.switchServer`). `AppState.switchServer` refuses while anything is unsent (it
  would reach the wrong server), then does a sign-out's local clearing with the token kept,
  takes the phone's push token off the server it leaves, and opens the other with its own
  sign-in or the sign-in screen. The developer screen (`Features/Developer/`) holds the
  switch (two fixed choices) and the owner's trace and cost pages (`APIClient+Owner`,
  `/api/owner/*`, through `OwnerStore`). It shows in Profile for an account with
  `dev_tools` in `/api/features`' `on` (`ServerFeatures`, `DeveloperAccess`) and always on
  staging, where an orange «تجريبي» badge sits over every screen and opens it, signed in or
  not.
- `Features/Tasks/`: the Tasks screen, in Profile for an account with `tasks` in
  `/api/features`' `on` (`ScheduledTasksAccess`): the tasks Sandy runs on her own with their
  state, interval, next run, failures and unseen count; one opened shows what it does and its
  results (opening them marks them seen, `POST …/seen`), pause or resume (shown at once, put
  back when the server refused) and delete at once with «تراجع» (`deleteWithUndo`: the server hears of it when the offer ends; the ask went on 14 Dec 2026); and the email the results go to, with
  the confirmation link asked from it; a change made anywhere else shows at once (`TasksFollow`: after a chat turn or a call, `sandyBlocksChanged`; the `{"sync": "tasks"}` push, `sandyTasksChanged`; back in the front; and every twenty seconds while it is open, since pushes wait on the paid account) (`APIClient+Tasks`, `/api/scheduled-tasks`,
  `/api/notify/email`, through `ScheduledTasksStore`). A list's done ones (folded under «خلصوا N») show each item with when it was done (`ListItem.doneAt`, «تمّت …») and «فضّي» clears them at once, put back when refused (`ItemsStore.hideDone`, `/api/items/hide-done`); the server shows only this week's done. Tasks are made by talk and changed by talk or here, the same changes: `TaskEditSheet` (what it does, how often it checks, how it tells: right away, a daily summary at an hour, at most every N hours), only what differs sent (`TaskEditSheet.change`), «راجع التعديل» asks `/preview` for the question Sandy asks by talk, shown in the sheet under her face, and only «احفظ» on it sends the change with the check the preview brought (a change after it asks again); the task's way of telling shows on it (`TaskFormat.how`), and how often is said as the chat says it, «كل ساعتين», «Every two hours» (`TaskFormat.every`, `span`: one, two, three to ten, eleven on; English spells two to ten).
- `Features/Connections/`: the Services screen, in Profile for an account with `connections` on (`ConnectionsAccess`) and from
  `sandy://connections`: what she offered, his own, then the list by groups with a search, each service connected through the system's sign-in window (`webAuthenticationSession`), what it hands
  back read by `ConnectionReturn` and finished with his session, disconnected after a question, any other added by its address.
- `Features/Skills/`: the Skills screen, in Profile for an account with `skills` in `/api/features`' `on` (`SkillsAccess`): each skill with its state, version, successes and how many steps she won't do on her own here; one opened whole (its steps with their tool in people's words, a blocked step marked), activate (a draft, his button is his yes), pause, resume, delete at once with «تراجع» (`SkillsStore.remove`, sent when the offer ends), and its versions, each read only, with «go back to this version» after a dialog (a new version copied from it); the permission for a draft to turn on by itself is a toggle here and only here. The words are changed by talk (an on-screen editor is later). A change made elsewhere shows on `sandyBlocksChanged`, on the `{"sync": "skills"}` push (`sandySkillsChanged`) and back in the front (`SkillsFollow`) (`APIClient+Skills`, `/api/skills`, through `SkillsStore`). The developer screen's turn shows the skills it worked by (`TraceSkill`).
- `Features/Learning/`: phase five's two screens in Profile (`APIClient+Learning`,
  `L10n+Learning`): **Rules** for an account with `rules` on (`RulesAccess`, `state.showsRules`):
  each rule with its date and an on/off toggle (shown at once, put back when refused), a tap
  opens a bubble with its words (`RuleCard`), «+» the same bubble for a new one (the screen is his own yes),
  a swipe removes it at once with «تراجع» on the bar (`deleteWithUndo`); a refusal (`full`, `too_long`) is the server's own
  words (`RulesStore`). **Suggestions** for an account with `routines` on (`SuggestionsAccess`,
  `state.showsSuggestions`, also `sandy://suggestions` → `DeepLink.suggestions` → the
  `NotifRoute.suggestions` sheet): a card per open one (new, offered, refused once) with its
  question and «اعمليها» / «لأ» / «ولا مرة», today's count under them, then «انعملت» and «ما بدّي»
  to read only (`SuggestionsStore`; a yes shows Sandy's own reply). Between them «الملخص الأسبوعي»:
  a switch (starting at Friday 6 PM), its day and its time, each change sent at once
  (`SuggestionsStore.setWeekly`, `PUT /api/suggestions/weekly`; a refusal keeps what he had and says
  the server's words; a page without `weekly` reads as off). The summary's push (`kind`
  `weekly_summary`) opens this screen (`NotificationManager.route`).
- **Phase nine in the app** (§2.4e). Her live lines: `sendMessageStreaming`'s `onStep` gets the
  tool and its `line`; the chat (`ChatStore`) and the ask bar (`AskBar`) show the line, else
  `ChatStep.label`, each kept at least 600 ms (`StepPacer`, the newest waiting one shown next, said
  by VoiceOver, faded with Reduce Motion honoured); the app's call shows the `working` frame's
  `line` (`GeminiLiveManager.workingLine`). A reply that started background work carries `jobs`
  (`ChatReply.jobs`, `ChatMessage.jobs`): a card for each under the reply (`JobCard`, `GET /api/jobs/<id>`
  every five seconds while on screen: her face working, her live line and the step, the server gives
  no total; then how it ended) until it ended and was told, then `sandyJobEnded` with its id and the
  chat fetches the conversation and puts her result right under the card (`ChatStore.refresh(endedJob:)`;
  rows are matched by role and words, and keep their job and buttons). The same comparison card shows
  on a result opened from Today. `Features/People/`: «ناسي» in Profile for an account with
  `people` (`PeopleAccess`, `state.showsPeople`): the list, a sheet to read and change one (`SandySheet`; a note taken off at once with «تراجع»), «+», a
  swipe to forget at once with «تراجع» on the bar (`PeopleStore`, `APIClient+People`). `Features/Hub/`:
  for an account with `hub` (`HubAccess`, `state.showsHub`): «بانتظارك» on Today
  (`WaitingSection`, since 14 Dec 2026 instead of a bell and a screen of its own): questions first,
  then what came in, then drafts (`HubStore.all`), three at a glance and «كمان N». A held question
  is answered on its card with its time left (once by its nonce through `/api/hub/answer`; gone:
  the server's words and the item goes); a yes that takes something away and a draft's delete
  ask once more in a bubble (`HubStore.asksFirst`, `HubConfirmCard`); a suggestion or a skill
  draft is acted on in place. A job or task result opens in a bubble (`HubResultCard`) with all
  its words and its `parts` (`HubItem.parts`, read as `KeptParts`) and «كمّل بالشات» (the
  conversation it came from, `ChatPrefill.openConversation` → `ChatStore.openRequested`) or
  «افتح المهمة»; opening it is seeing it (`HubStore.seen` at once, the item goes when the card
  closes; there is no «شفته»). A fill opens Sandy's browser; a question to choose in, its chat.
  `sandy://hub` → `DeepLink.hub` → the Today tab. It reads again on `{"sync": "hub"}`
  (`sandyHubChanged`), `sandyBlocksChanged`, `sandyJobEnded`, back in the front and every 20 s
  while Today is on screen (`HubFollow`); `SandyAppTests/HubTests.swift`.
- The radio (phase six, §2.4f): for an account with `radio` (`RadioAccess`, `state.showsRadio`).
  `Services/RadioPlayer.swift`, one shared player over `AVPlayer` (`AVRadioEngine`, a stand-in in
  tests): it takes a `RadioCommand` (`APIClient+Radio`) from a chat reply (`ChatReply.radio`,
  handed over in `ChatStore`), the call's `{"type":"radio",…}` frame (`GeminiLiveManager`) or the
  bar; an older `rev` is ignored, `where: robot` stops the phone (one station an account), http
  and https links only (no other scheme; http through `NSAllowsArbitraryLoadsForMedia` in
  `Info.plist`, AVFoundation media alone, every other request still https). A link `.failed` or stalled `stallLimit` (8 s) moves to the station's next backup with a
  `NoticeCenter` line; with none left `POST /api/radio/event` and the server's next station. Ducked to
  `duckLevel` (15 %) while a call is on (`GeminiLiveManager.inCall`) or a reply is read
  (`SpeechManager`, by `player.volume`: `.duckOthers` does not lower the app's own); both give the
  audio session back to the radio (`keepSession`) instead of deactivating it while it plays. After a
  phone call or Siri it plays again (`interrupted`), or stops when the system says not to; headphones
  pulled out stop it. Its
  sleep timer fades over `sleepFade` (5 s); `quietLimit` (4 h) with no turn of his stops it; while on
  it asks `/api/radio/now` every `pollEvery` (30 s) and back in the front, and stops when nothing
  plays there. Lock screen: `MPNowPlayingInfoCenter`, pause and stop. `SessionReset` resets it.
  `Features/Radio/RadioBar.swift` over the tabs under the call's bar: the name, the sleep timer's
  minutes, change and stop (`POST /api/radio`). The owner's `RadioHealthView` in Developer
  (`/api/owner/radio/health`, check now). `SandyAppTests/RadioPlayerTests.swift`.
- `Features/Tables/`: his tables (since 6 Dec 2026, behind the `tables` switch, `TablesAccess`,
  `AppState.showsTables`): a card each in «حياتي» under the lists and a «جدول جديد» card
  (`TablesCards` in `TablesIndexView`; on My Life since 14 Dec they are names on one card,
  `LifeCards`' pages card, a tap opening that one); `TableView` (since 8 Dec 2026 a grid, `TableGrid`: rows in columns,
  a small column of row numbers fixed at the leading side while every field scrolls sideways, or,
  since 9 Dec 2026, the field the server pinned (`SandyTable.pinned`, `TablesStore.pinned`) in its
  place; a cell shows only its own value, never another field's (`TableCell`); a header tap
  sorts by that column and again the other way (`TablesStore.sorted`: numbers by value, dates by
  the day, empties last), a cell by its type (`TableCell`, `TablesStore.shown`: a number and its
  unit apart by a no-break space, a date in the app's language, a choice as a badge, a rating as
  stars, a yes as a check), one row height so the halves stay in line, VoiceOver reads a row whole
  from its first cell; «اعرضه بطاقات» in its menu shows a card a row instead (`tables.asCards`);
  a card whose naming field is empty is titled by the next filled field, a choice (the category)
  before a text, a number or a date (`TablesStore.title`), a dash only when none is; search, more pages as it scrolls), `TableRowSheet`
  (an editor per type; a number read in either digits, a value the server refuses shown in his
  language), `TableSchemaSheet` (make one; rename, add a field, remove one or the table, asked
  first), the CSV through the share sheet, «النسخ السابقة» and a step back asked first.
  `TablesStore` (`LoadableStore`) over `APIClient+Tables` (every id through `URLEscape`); row
  writes go through the `Outbox` with the phone's own id, so a row added offline is sent when the
  network comes back; it reloads after a chat turn (`sandyBlocksChanged`) and on the
  `{"sync": "tables"}` push (`sandyTablesChanged`). Its store lives with the screen, so a
  sign-out leaves nothing shared to clear. `SandyAppTests/TablesTests.swift`.
- `Features/Boards/`: his pages (since 9 Dec 2026, behind the `boards` switch, `BoardsAccess`,
  `AppState.showsBoards`): a card each in «حياتي» under the tables (`BoardsCards`, reusing
  `TableCard`), no «new» card since a page is made by talk; `BoardView` draws the pieces in order
  (`PieceViews.swift`: words always `Text(verbatim:)`, a stat in the app's digits with its unit
  apart, a table through the Tables screen's own `TableGrid` with «N more» opening the table, a
  row button offered on a row's tap, a list (an item's link only http/https), a chart in Swift
  Charts with the x axis from the right in Arabic, stars, a button with its question and «done ·
  undo»; a piece's `error` on a grey card, an unknown type or a newer `schema` as «update the
  app»). Its menu: rename, arrange (drag, take off), versions (one opens read only, a step back
  asked first) and delete (at once, no ask since 14 Dec 2026), each with the server's undo. `BoardsStore` over `APIClient+Boards`
  (`fetchIfChanged`: the page's stamp as `If-None-Match`, a 304 moves nothing); `BoardFollow`
  asks again every 20 s while open, after a chat turn or call, on `{"sync": "tables"}` /
  `{"sync": "boards"}` (`sandyBoardsChanged`), back in the front and after a press. Kept on the
  phone (`DiskCache`), it opens offline with its buttons off. `sandy://boards/<id>`
  (`DeepLink.board`) opens it from «افتح الصفحة» under the reply that made it
  (`ChatReply.boards`, kept with the message in the history and the phone's copy, `ChatMessage.boards`,
  so it is there again when the chat is opened, since 9 Dec 2026). `SandyAppTests/BoardsTests.swift` decodes and
  draws the server's ten fixtures in both languages.
- **The Sandy tab is one chat** (`ChatView`, since 14 Dec 2026; the chat / search / images switch
  and its two screens are gone). Search and pictures are requests in it: «دوّري…» is the agent's
  `web_search`, «ارسميلي…» its `image` (the drawn picture comes back as an attachment in the reply),
  a photo sent with a question is read by the model. The header is history and new only; «ساندي
  تقرا ردودها بصوت» is a switch at the top of the history sheet (`sandy_voice_replies`). **Reply
  on the robot** (20 Dec 2026, §2.4f): a round speaker button in the input row and at the top of
  the call screen (`RobotVoiceButton`, filled while on) turns his switch through
  `/api/robot-voice`; `RobotVoice.shared` holds it for both, pulled when the chat or the call
  opens and set again from each reply (`ChatReply.robotVoice`, `result["robot_voice"]`: none means
  the switch was off) and each call frame (`{"type":"robot_voice"}`), so a switch turned by talk
  shows too. A reply the robot said keeps its words in the chat, with «قالته من الروبوت» under it,
  and is not read aloud on the phone as well; one it could not say says why under it
  (`chat.robotVoice.<why>`), and while the switch is on with no robot that can speak, a line over
  the input row says so (`RobotVoiceNotice`). On a call the screen says «صوتها طالع من الروبوت»
  while the robot speaks for it. A picture
  opened full screen (`ImageViewer`) keeps it in his album (`POST /api/photos`, the album in
  Profile), saves it to the phone, shares it, or changes it by his words (`/api/image/edit`).
  The app no longer calls `/api/image` or `/api/analyze-image`; both stay for the web studio
  (`sandy-web`, `Studio.jsx`), and the share extension still reads a shared picture with
  `/api/analyze-image`. `/api/research` and the Google Places client went on 14 Dec 2026 (no
  caller left).
- **A reply's parts** (§2.9, since 13 Dec 2026): `ChatPart` (`Core/Models/ChatPart.swift`) reads
  `parts` off the stream's `done` event (`ChatReply.parts`), each part on its own: an unknown type
  or `do`, a missing key or a link that is not https drops that part alone, and no `parts` is the
  chat as before. `Features/Sandy/ChatParts.swift` draws them under the reply, past the avatar: a
  callout tinted by its tone, a chart in Swift Charts (bars or a line, the labels from the right in
  Arabic, read by VoiceOver as its title and each label with its value), a link card that opens in
  the browser, a comparison (`compare`, `ChatCompare`, `CompareCard`, since 14 Dec 2026: title, a
  summary only when the words above do not already say it, the items as columns and a row per
  criterion with the best cell marked, three or four items scrolling sideways with the criteria held,
  laid out left to right with the columns turned round in Arabic, VoiceOver row by row, sources as
  chips that open; 2 to 4 items, every row one value per item, else the part is dropped; the reply's
  Markdown table is hidden while the card draws it, `[ChatPart].shownText`), and the buttons, 44 pt high. An undo button replaces the «تراجع» bar for that reply
  (`ChatReply.undoForBar`); a send button sends its words as his message (`ChatStore.act`, in `ChatStore+Again.swift`), a connect button signs him in at the service, then sends its line (`ChatStore+Connect`); a
  button goes once pressed (a refused undo comes back; one that worked leaves a short line under the
  reply, `ChatMessage.undoneLine`: the server's `said` from `POST /api/undo`, else «رجّعته»). `ChatMessage.parts` is kept in the history
  and the phone's copy without the buttons. `SandyAppTests/ChatPartsTests.swift`.
- `Core/Intents/`: App Intents / Siri shortcuts, including device intents.
- `Core/Stores/LoadableStore.swift`: the shared load/error/empty state machine. Every screen
  pulls to refresh with `.pullToRefresh` (its own `refreshable`, since 13 Dec 2026): a load begun
  during a pull does not raise `loading` and a notice stays until the pull ends, so nothing on the
  screen swaps under his finger (the empty state out, a spinner or skeleton in made it jump).
  What is not a list store waits too: `LoadableStore.whenNotPulling` holds a change until the pull
  is over and its spinner back up (My Life's numbers and project lists, `LifeStatsStore.load`).
- `Features/Blocks/`: **the screens for the blocks (§2.12)**: one generic list screen
  (`ItemsView`, any list in the kinds table; a habit keeps `data.days` (1 = Sunday … 7) and
  `data.time` and shows on Today only on its days, its streak skipping the others; a task
  with `data.repeat` (daily | weekly | monthly) is never closed: `items.update` moves its
  `due` on instead; a task's `data.notes` (where a shared link goes) shows under it, links tappable,
  and is edited in its sheet; habits check in per day as `habit` log
  entries instead of being "done"), one schedules screen (`SchedulesView`, reminders and
  messages to future self) and the log (`LogView`, the My Life tab, with the on-demand
  summary, search, and the rows under a title per day, «اليوم», «مبارح», then the date). The top
  of My Life is content cards (`Features/Life/LifeCards.swift`, since 14 Dec 2026, in place of the
  thirty-day strip, the three numbers, «بتفتحهم كتير» and the lists page): the month's spending as
  the number with the limit's bar (a tap opens the budget, «كل المصاريف» the expense log); a card per
  list and per project list, its first three open things (habits: today's not kept) with a tick that
  shows and strikes before the row slides off (`DesignSystem/TickCircle.swift`) and a line to add
  one (`ItemsStore.addWithUndo`: on the list at once, «تراجع» takes it off the list and the server);
  reminders and messages to the future; people as initials (`Initials`, one letter for an Arabic
  name), only with `people`; tables and pages as their names. Each card is one list row whose
  buttons set a `LifeRoute` the screen pushes (`navigationDestination`): several links in one row
  are one tap target, and one tap pushed all of them. The project lists load with the spending.
  A list's own screen (`ItemsView`) is one list since 14 Dec: the add line on top, the open ones,
  then the done ones folded under «خلصوا ٣» with «فضّي» (no open/done switch). The search's
  server hits live on the store (`LogStore.found`), so an entry found there (older than the
  newest rows the phone holds) is edited and deleted like any other, and the hits follow.
  Tapping a task, habit, reminder or log row anywhere (the lists, Today, My Life) opens one card,
  `BlockDetailCard` (`BlockDetail.swift`), as a bubble in the middle (`DesignSystem/BubbleCard.swift`,
  `.bubble(item:)`: springs in, goes on a tap outside, «تم» or a swipe down). Big editable title, the
  time in words that stays true while open (`TimeWords`, «اليوم ٩ م، بعد ساعتين»), quick time and
  repeat chips, the alarm switches, where it came in (`source` and `created_at` on the row, only when
  the row has them), its list when that is not the screen, and «احكيلها» that opens the chat with the
  row named (`ChatPrefill`). Changes are kept as he makes them (half a second after the last one), and
  closing offers one «تراجع» that saves the first version back; delete goes at once with «تراجع».
  Adding a row is the same card as a bottom sheet (`BlockAddSheet`), kept only on «ضيف». A reminder's
  `SchedulesStore.update` measures against the row as it is now, so saving the same row twice works.
  (The three stock edit forms it replaced went on 14 Dec.) Long work opens from the bottom as a
  `SandySheet` (`DesignSystem/SandySheet.swift`: a close button, the title, one action, flat fields
  `sheetField()`, groups `SheetSection`): a task's edit, a person, the chat history (its read-aloud
  switch and its own search field, rows flat with small day headers), picking a message's words, a
  table's row and its fields (`TableRowSheet`, `TableSchemaSheet`), adding a photo (`PhotoAddSheet`)
  and adding a browser site (`AddSiteSheet`). Small ones are bubbles with `BubbleActions`: a rule,
  any new name (`DesignSystem/RenameCard.swift`: a chat, a device, a board, the weather city, a
  remote button to learn), the month's spending (`SpendingCard`: the number, the limit's bar, each
  category's share, the limit set here), and every question for what can't come back
  (`ConfirmCard` in `BubbleCard.swift`). The old `SandyPopup` and the system alerts are gone. A
  task's own page (`ScheduledTaskView`) is its words big, a state line, three buttons (edit,
  pause or resume, remove) and its results as flat cards. Deleting a task, a skill, a table or a
  device is at once with «تراجع» (`deleteWithUndo`, sent when the offer ends; a device by
  `DevicesStore.delete`'s own offer) and a page by the server's undo; what still asks: signing out,
  a robot's new key, unpairing a board, selling a board off the account, resetting or deleting
  the account, dropping a table's field and stepping back to a version.
  `KindsStore` loads `/api/kinds` once; My Life builds a card per list from it, so a new
  list needs no app change. **Offline first:** every block change is applied on the
  phone, saved to `DiskCache` and reaches every copy of the same rows (the stores on
  screen, else the file on disk), then goes through `Core/Cache/Outbox.swift`, a
  per-account queue on disk sent in order now, on reconnect, or on return to the front.
  Nothing is queued or sent with no one signed in. A session that ends by itself (a 401) keeps its
  queue on disk (`DiskCache.clearAll(except:)` spares every account's outbox), and it is
  sent only when the same account signs in again; another account never loads it. A
  sign-out the user chooses sends the queue first and, when something is still waiting,
  warns before dropping it (`AppState.sendUnsent`, `Outbox.discard`).
  New rows carry their own 32-hex `id` (the blocks POSTs accept it and a resent POST
  returns the row already there). While the outbox holds anything, a reload keeps the
  phone's copy instead of the server's, and a reload that was already on its way when the
  store's rows changed on the phone is dropped when it lands (`LoadableStore.localEdits`, per
  store, counted from the rows' `didSet`; `applyLoad` puts a load's rows in uncounted). A row
  deleted with «تراجع» still offered stays out of every reload (`UndoCenter.hidden`) until its
  delete is queued. Only a server refusal (a 4xx other than 401, 408
  and 429) undoes a change; a delete answered 404 is done (the row was already gone, deleted
  from chat). A refusal with its caller still waiting is handed to it; one queued earlier
  has no caller left, so it shows a notice and the screens reload the server's copy
  (`sandyBlocksChanged`). A «not now» (5xx, 408, 429) keeps the write first in line: it
  is tried again after a pause that doubles from five seconds to ten minutes, or after the
  429's `Retry-After`; after `Outbox.maxTries` (12) such answers or a day of them it is
  parked beside the queue (`outbox.parked`, on disk, kept by a 401 sign-out like the queue)
  with a notice, so it neither holds the rest up nor is lost, and is queued again when the
  app comes back to the front and before a sign-out, whose warning counts it.
  **A chat line written with no internet** (`Features/Sandy/ChatStore+Offline.swift`, since 24 Dec
  2026) is the same «أعد المحاولة» line, kept on disk under its account (`chat.unsent`, spared by a
  sign-out like the outbox) with its `client_msg_id` and the time it first failed. Back online
  (`Core/Networking/NetworkPath.swift`, the app's one network watcher, which the outbox listens to
  too: `sandyBackOnline`), back in front, or its conversation opened, it is sent again by itself as
  the same message while inside `ChatStore.sendsItselfWithin` (600 s, the one constant); past it the
  line says «ما انبعتت. ابعتها هلأ؟» and waits for his tap. The server's send ledger answers a turn
  it already ran, so a resend after a reply lost on the way never runs it twice; one pass at a time
  (`lineIsBack`). It is no longer kept once its reply is in or the server refused it. Its photos and
  files are kept with it and go with it; one picked with no internet is not on the server yet, so its
  bytes wait on the phone too (`ChatStore+Picks.swift`, `WaitingPick`, a file each named under
  `chat.unsent`, so a sign-out spares them) and go up first, under the pick's own id, so the server
  keeps each once; the words never go without them. Until they are up the line is on the phone only,
  so anything but a refusal for good (a busy server, the day's limit, «stop») keeps it and it asks
  before it goes. The ask bar's line that found no
  internet waits in the same place, under no conversation (`ChatStore.askBarCid`): the bar says
  «ما في نت. ببعتها لحالها لما يرجع.» and sends it itself as the same message, back online or back
  on screen, inside the same window (`ChatStore.askBarDue`); past it, its words come back to the field.
  `SandyAppTests/OfflineMessageTests.swift`. A photo or file still going up, or refused (too big),
  holds the send (`AttachmentComposer.holdsSend`) until it is up or taken away, so a message never
  goes without it in silence; one that found no internet holds nothing and says «ما في نت. ابعتها
  وبتوصل لما يرجع.» (`SandyAppTests/WeakUploadTests.swift`, `OfflinePhotoTests.swift`).
  A chat or ask-bar reply that deleted or changed something (`undo` on the reply,
  `ChatUndo`) offers «تغيّر «…» · تراجع» through the same `UndoCenter` bar for four seconds
  (`ChatStep.offerUndo`); its «تراجع» calls `POST /api/undo` and the tabs reload.
  Done ticks and deletes (lists, reminders, log, conversations, people, rules, a table's rows; none
  asked first since 14 Dec, only the account, the robot and a whole table or field are) go through
  `Core/Stores/UndoCenter.swift`: one «تراجع» offer at a time; a delete leaves the
  screen at once and reaches the server only when the offer ends (4 s, the next offer,
  or the app leaving the front). A sign-out sends an offer still up first, with the
  session's token, waiting three seconds at most (`commitBeforeSignOut`); one still up
  when the session ends is dropped, never sent as the next account. `DesignSystem/PermissionCard.swift` shows a denied mic
  or notifications where they are needed (ask bar mic, the call, reminders, Profile).
  `DesignSystem/DisplaySettings.swift` holds Profile › Display (text step, element scale,
  light / dark / automatic) and `scaledFont`; every colour token has a light and a dark
  value. The look since 14 Dec 2026 (`DesignSystem/Theme.swift`): a flat background
  (`SandyBackground`, no gradients), one card level (`cardSurface`: the card colour and a
  hairline, no blur, no shadow; `sandyCard` and `SandyCard` use it), buttons flat
  (`SandyButton`), no glow anywhere but Sandy herself while she listens (the tab orb lights and
  breathes only while a call is on, `GeminiLiveManager.inCall`; her own light is part of how she is drawn).
  Cyan is the screen's one main action, selection and Sandy; the system accent
  (`AccentColor`) is the same cyan; kind colours only on small icons; no emoji in the app's own
  words (notifications aside). `DesignSystem/Accessibility.swift` gives list rows one screen-reader element with
  their gestures as named actions, and `Announce` speaks replies, errors and undo offers;
  every animation goes through `.reduced` (none under Reduce Motion).
  Chat: long-press copy / share / select on any message, «write it again» on Sandy's last
  reply and «edit and resend» on the user's last line (both through
  `POST /api/conversations/<cid>/rewind`, which also takes back what that reply did to
  the blocks, only for the turn of the line it drops: a user line carries the send's
  `client_msg_id` in the conversation and in memory (`stm.rewind` matches it, else the words),
  and nothing in memory is touched when nothing was dropped. The app names the line
  (`client_msg_id` in the rewind); when it is not the conversation's last user line (it never
  arrived, or this rewind already ran) nothing is dropped, so editing a line that failed
  leaves the turn before it alone. An older line of his is edited the same way, with `and_after`
  in the rewind: it and all that came after it go, from the conversation, from memory, from the
  summaries made since and from the question held (`threads.rewind_to`), and what those replies
  did is taken back; when memory no longer held them all, the answer says so
  (`rewind_kept_old`). The app says what will go while he edits. An older app names none and gets the old behaviour; it is refused, 409 `turn_running`, while a turn of the same
  user is still running, for two minutes at most (`conversations_api.turn_running`), and the app
  keeps both actions closed from «stop» until the server has the stop, and resends nothing when the
  rewind was refused: every block write in a turn is journaled with its before-state
  (`blocks/_base.journal`, kept on the reply's STM turn as `effects`) and `_base.undo`
  reverses it (a log row it puts back is embedded again, unless sealed); device actions are not undone; an undo that would pass his tables' limits writes nothing and the rewind answers `kept` (phrase `rewind_kept`), which the chat shows once the new reply is in, never silent), a stop button that keeps what arrived, as does opening another conversation or a
  new one while a reply streams (`ChatStore.leave`)
  (`POST …/stop`: a running turn stops before its next tool via `brain/stops.py`; the turn
  asks `stops.Watch` before each step and tool, which knows at once a stop this process took
  (`_heard`) and reads the database every `POLL_S`, 1 s, beside the turn for one another worker
  took, so a check is no round trip (20 Dec 2026; before, one read at every check), and
  memory keeps only the shown part with a «cut here» note; a turn takes only a stop made since it began,
  so the quick message after it leaves the stop to the reply it was pressed on), and a failed line marked
  with «أعد المحاولة», which sends that line again as the same message: its `client_msg_id`
  (kept on the line, `ChatMessage.clientMsgId`), so a turn the server already ran, its reply
  lost on the way, is answered from the ledger and its tools do not run again
  (`conversations_api.claim_turn`, per user and conversation, kept a day), and the line is
  kept once in the conversation. As a turn that names a conversation and a `client_msg_id` ends,
  the server writes both its lines there itself (`conversations_api.keep_turn`; of a stopped
  reply, what was shown), so a reply the app never got is in the chat when it is opened again.
  The app sends the same lines and each is kept once (`keep_line`): a user line by its
  `client_msg_id`, her reply by `reply_to`, the id of the message it answers. A reply whose
  stream was cut for good shows as cut (`ChatMessage.cut`) and is not saved; «أعد المحاولة» asks
  under the same id and gets the whole one. Every door keeps its request's id until the server
  answers clearly (`RequestIDs`: Today's bar, a page's button; `AskedBySiri`, ten minutes; the
  share sheet's `ids`, an id for each action, its button off once done).
  Attachments (`Features/Sandy/ChatAttachments.swift`): photos, the camera and documents
  upload at once to `POST /api/attachments` (`features/attachments.py`, `sandy_attachments`,
  bytes inline; images 8 MB, documents 5 MB; PDF / Word / text read to at most 20 000
  characters; a Word file whose text part unpacks past 20 MB is refused, `too_big`; a PDF is read page by
  page until there is enough text, at most 300 pages; every attachment, drawn images too, is deleted
  `KEEP_DAYS` (30) after it is saved by a TTL on `expire_at`, rows from before that got thirty days
  from the first boot, `attachments.ensure_expiry`), wait above the field with their progress, and go with the message as ids:
  the turn gives the model the photos as images and the documents as text, memory keeps
  «[صورة: name]». An image Sandy draws is saved the same way and comes back as `image` on
  the reply; the history keeps `attachments` on each message. A file she makes (a table's CSV,
  `table_export`, since 6 Dec 2026, `source="export"`) comes back as `files` ([{id, kind, name,
  mime, size}], from `ctx.artifacts["files"]` through `run_turn`); the app adds the picture and
  the files to her line (`ChatReply.made`), and a document's chip opens the share sheet
  (`AttachmentFileChip`: fetched, written to a temporary file, «الملف انتهت مدته» once it is gone).
  An attachment the server no longer has (404, past its thirty days) shows «الصورة انتهت مدتها»
  (`AttachmentImages.load` → `.expired`) instead of a loading placeholder.
  Loading (`DesignSystem/Loading.swift`): skeleton rows with a shine on first loads,
  `LoadingDots` inside buttons, and `SandyWaiting` (she thinks, over changing lines with
  the user's name) for long waits; nothing moves under Reduce Motion.
  Notifications
  (`Features/Profile/SettingsViews.swift`): a switch per kind (reminders, the daily
  nudge, Sandy's proactive nudges, her question of the day) and quiet hours, kept on the phone (`NotificationPrefs`,
  applied by NotificationManager: a kind off is not scheduled, a time inside the quiet
  hours rings silently; pulled on every session start, a change the server has not
  confirmed is kept and sent again rather than overwritten, and sign-out clears them,
  `NotificationPrefs.pull` / `change` / `clear`) and on the server (`GET/POST /api/notification-settings`,
  `features/notify_prefs.py`: the schedule runner and the daily send skip a kind turned
  off and push silently in the quiet hours; Sandy reads and changes the same settings from
  talk, `notifications` in `brain/tools_notify.py`). **Alarms**: a reminder with
  `payload.important` (Sandy sets it for «صحّيني»/«ضروري»; the reminder sheet has a switch)
  or a task with priority high and a time rings like an alarm: the bundled
  `Resources/Sounds/sandy_alarm.caf` (25 s), and twice more two minutes apart until it is
  answered (a one-off; `NotificationManager.clearAgain`). It keeps to a Focus and the quiet
  hours like any notification, unless that alarm was set to pass them (`payload.break_focus`,
  a switch under «منبه» in the sheet, off by default; then time-sensitive).
  Support sends `POST /api/feedback` with the
  version and device (`sandy_feedback`). The privacy, terms and support-mail values live
  only in `App/AppLinks.swift`: the pages are `site/` (GitHub Pages), and every page gives
  the same support address (`tests/test_app_public_links.py`).
  `Services/Guidance.swift`: one-time TipKit tips (the orb's hold-to-call, row actions,
  message actions; at most one a day, gone for good on «فهمت») and
  `ReviewPrompter` (asks for a rating after every fifth finished task, or after a week
  with ten replies; never within ten minutes of an error; at most every 120 days).
  The robot screen (`Features/Sandy/RobotView.swift`, since 14 Dec 2026): one status line on top
  (`RobotStatusLine`: «متّصل» with the Wi-Fi in a word, or «مفصول من ٣ ساعات» from the last
  heartbeat, `AppLocale.span`, with «شو أعمل؟» opening `DiagnoseView`), the heartbeat's call
  faults and weak power under it (`RobotFaultLines`, `robot.fault.*`, only while online), then
  three cards: her face (`RobotMoods`: the mood now and the moods in one row, drawn as the app's own
  Sandy (the robot's screen still has its older face for the same mood names), sent through
  `RobotStore`; `RobotLookSwitch`: the device `sandy_new_look`, output `new_look`, which of her two
  looks the robot's screen shows, there only when her board declares it; `RobotScreenControls`:
  words, a picture, «رجّعي الوش» which sends `dismiss`), her neck (`NeckDial`: a half circle drawn left to right in both languages, low angles on the left,
  chips at a quarter in from each end and the middle, from `meta` min/max) and her voice
  (`RobotVolume`, a percent). While the pulse says she is off, the three cards are dimmed and
  take no taps. Under them one list: the body test (`RobotTestView`: mics with their meters, the
  speaker and its sweep, gestures, tunes and her light as named chips, and any part no place
  knows yet), her board's Wi-Fi (`NodeWiFiView`), «صوتي», «why isn't a part showing?»
  (`DiagnoseView`, `GET /api/diagnose`), her key (`RobotRekeyRow`: asked in a bubble,
  `ConfirmCard`, then `APIClient.rekeyNode` → `POST /api/devices/<node_id>/rekey`; the notice
  tells him to call her within `window_min`; `robot.rekey.*`; `SandyAppTests/RobotKeyTests.swift`)
  and linking. The firmware version is a small line at the bottom. A dimmer card elsewhere says
  what its number is from `meta.unit` (`DeviceItem.dimmerUnit`).
  **His pages** (`Features/Layout/`, since 20 Dec 2026, `UI_CUSTOMIZATION.md`): «اليوم»
  (`TodayView`), Home control (`ControlView`) and My Life (`LifePageCanvas` above the log) are the
  built-in pages `today`, `home`, `life`; his own pages (`CustomPageView`) open from a link on any
  page. Each draws `PageCanvas` over its `PageModel` (`LayoutStore.shared.model(_:)`): rows packed
  by `GridPacker` from each component's 12-column span and new-row mark, laid out by `SpanRow` (a
  `Layout`, no `GeometryReader`). A `section` is a built-in page's part, drawn by its own page's
  code: by the host itself, or embedded through `ForeignPart` (`TodayView(only:)`,
  `ControlView(only:)`) when placed on another page; a `feature` is a shortcut (`ShortcutFace`:
  tile, icon, card or row, three heights, three icon sizes; `LayoutCatalog.destination`, hidden
  while its switch is off, `available`); a `device` its `DeviceTile` (`mainOnly` for a copy set to
  its main buttons; span 0 is its own width, `DeviceTile.isWide`); a `page` a link to his page.
  The model is `Features/Layout/Engine/` (Foundation only: `LayoutDocument`, `ComponentCatalog`
  mirroring the server's `CAPS`, the operations in `LayoutEngine`, `LayoutHistory`, `GridPacker`),
  compiled into the app and into `ios/Package.swift`, whose XCTests CI runs (`cd ios && swift
  test`). `LayoutStore` (not observed by views) opens on the disk copy (`LayoutRepository`, an
  actor), then `GET /api/layout`, and publishes only the pages a change touched
  (`changedPages`); an edit goes out debounced as one `PUT` against its revision, a 409 taking
  the server's copy and saying so. One the server did not get is marked on disk
  (`layout.unsent`) and goes before the next read; Done on a page that changed elsewhere
  meanwhile asks which arrangement stays (`PageEditor.changedMeanwhile`). «رتّب الصفحة» at the end of every page starts customize mode (`PageEditor`, a
  draft of the whole document with its own undo and redo): each component outlined, untouchable,
  with remove and settings buttons, dragged by id onto another (`draggable`/`dropDestination`,
  the document changes only on the drop) or onto the end zone; `CustomizeBar` (cancel, undo,
  redo, add, pages, done), `ComponentPicker` (this page's parts he took off, other pages' parts,
  features, devices, his pages, with search), `ComponentSettingsSheet` (width, height, look, icon
  size, new row, his own name, a device's buttons, duplicate, hide, move to a page, remove) and
  `PagesSheet` (make, rename, reorder, delete his pages; reset this page or all). `MainTabView`
  reads the layout once and again on `{"sync": "layout"}` (`.sandyLayoutChanged`), sent when
  Sandy changed it by talk (`screen_layout` tool). `tests/test_app_screen_layout.py` keeps the
  app's keys, names, ranges and hosts with the server's. Until that morning it was
  `ScreenLayoutStore` with one ordered list per screen and a list editor; both are gone.
  Home control (`Features/Control/ControlView.swift`, since 14 Dec 2026) shows only what is
  there: his own devices as fixed tiles in two columns, grouped by room when there are two or
  more (`DeviceTile`: icon, name, state in a word, `DeviceTile.stateWord`, and its controls on
  the square: power for a switch or light, open/close, play/off, every button of a remote with
  power ones first, an `enum` device's choices as a menu and its one-shot commands as buttons. A
  square whose buttons don't fit two to a row, a remote with more than two or an `enum` with any,
  takes the whole row, `DeviceTile.isWide` and `DeviceTile.rows`, in the devices' order; until
  20 Dec 2026 a remote showed its first two buttons only and his fan's others were hidden); a tap opens `DeviceDetailSheet` (every control through `DeviceCard`
  without its own card, edit, delete with undo), a long press edits or deletes. The robot's
  face, neck, screen and voice are rows with their value that open the robot screen; his
  boards are rows with a menu (rename in a `RenameCard` bubble, Wi-Fi, body test, unlink after
  a `ConfirmCard`). With no device of his, «علّمني جهاز جديد» with «يلا نبدأ» (remote type
  preselected, `DeviceSheet(startType:)`) is the screen, or «link the robot» with no board.
  «+» in the toolbar teaches a remote, adds another device or links a board. `DeviceSheet` and
  `NodePairSheet` are `SandySheet`s; a robot part's long press renames it in a bubble. The old
  resizable `CardBoard` is gone. Under his devices, the timed commands he asked for («طفّي المكيف
  بعد ساعة»: pending `scene` schedules with `payload.asked`, read with `GET /api/schedules?kind=scene`)
  as rows with the device's name, what it will do and when, each with «إلغاء» (`DELETE
  /api/schedules/<id>`; `DeviceTimer`, `DeviceTimersSection`, since 16 Dec 2026). Scenes
  (`ScenesSection`, `DeviceScene`) are in home control, only for an account with `scenes` in
  `/api/features`' `on` (`ScenesAccess`, `state.showsScenes`, since 14 Dec 2026; a server without
  the switch reads as off): off, home control shows no scene card and Focus shows
  no start or end scene and loads none. The code stays for when real devices come back; the
  scene editor offers the account's own devices and the values each takes. Project lists Sandy made from chat
  («project:<name>») get a card each in My Life.
  Habits: a committed day is one on which every habit due that day was kept; the
  commitment days and the streak (days with nothing due neither count nor break it)
  come from `blocks/habits.py` (up to yesterday, `/api/stats` → `habit_progress`, and
  in Sandy's state block), and the phone adds today when its last habit is ticked.
  A habits store's ticks belong to their day (`ItemsStore.checksDay`, saved with them): past
  midnight or back in front on another day they are cleared and today's are fetched
  (`startNewDayIfNeeded`), and a tap first does the same, so yesterday's check-in is never
  deleted as if it were today's.
  Shopping: when the user says he bought something on the shopping list (any wording),
  the rules tell the model to tick it by id with list_update (or set `qty` to what is
  left), log an expense if a price was said, and never add what is not on the list.
  `undo` takes back what the previous reply did (its journaled effects). Live
  voice: an interruption needs pitched sound (`turn_detector._voiced`), so noise no longer
  cuts a reply, and a turn opens only on voiced speech (`_ONSET_VOICED_MS`), so a door or
  the TV no longer becomes a question she answers; `gemini-3.8-live` is the first model tried.
  `APIClient+Blocks` is the only client of `/api/entries|items|schedules|kinds|summary`.
  Siri intents, the share extension, the tasks widget's ✓ (`PATCH /api/items/<id>`; a
  `LiveActivityIntent` declared in both targets, so it runs in the app, through the outbox, and
  takes the task's notification away, `CompleteTaskIntent`),
  Spotlight and the reminder banner buttons all write to the blocks. A reminder from Siri is
  sent under the phone's own id and rung on the phone under it (`SchedulesStore.addedElsewhere`). Focus sessions keep
  their own screen (they drive the Live Activity), opened from Today's «تركيز» button
  (`Features/Focus/FocusView.swift`, one screen since 14 Dec 2026): this week's minutes in a line
  on top (`FocusWeek`, sessions under a minute not counted, `AppLocale.minutes` for the plural),
  the ring with the time and what he works on in its middle (a field before it starts), the
  numbers as one line that opens a bubble of steppers (`FocusNumbersCard`), and the one button;
  no stats tab, and start and end scenes only with the scenes switch, as one line. Under the timer,
  one row opens the past sessions on their own page (`FocusHistoryView`, since 16 Dec 2026):
  grouped by day, week or month (`FocusLog.groups`, a segmented picker, week first), each group
  with its total and count, the newest open and the rest folded until tapped; a search over the
  labels asked of the server (`q`, so old sessions are found too); and older sessions 100 at a
  time on a «Show older» button (`before`, the last one's `started_at`), never an endless
  scroll. Each session shows its label, minutes and start time, a stopped one marked. Their phases advance
  when the session is read (`focus_store._catch_up`) and on the minute runner's tick, which moves
  every tenant's session whose phase is over in its own scope (`schedule_runner._move_focus`,
  `focus_store.users_with_phase_over`, since 16 Dec 2026), and each change shows on the
  robot's face with its tone (`focus_store.show_on_robots`, §4.5); a session found over more than
  `END_SCENE_LATE` (two minutes) ago is closed without its end scene, so opening the app the
  next day does not switch the room. The Live Activity is read again each time the app comes back
  to the front (`FocusLiveActivity.refresh`), is marked stale at its phase's end, and every change
  of phase to the session's end (`FocusPlan`, from `phase_ends_at_ms`) rings as a local
  notification (`focus.` ids), so a locked phone hears the break, the next round and the end.
- `Features/Sandy/Figure/` is Sandy herself, since 29 Dec 2026: a being of light in a dark home,
  the approved design. `SandyFigure` is the one view of her: `portrait` (a round window into her
  home, beside words), `whole` (all of her on the app's own screen, light or dark) and `home` (the
  call screen). `SandyAvatar` picks one of the first two by size. A mood is a name in the one table,
  `Resources/sandy_poses.json`: every mood, small move and scene as poses, beats and small waves
  (27, 32 and 5 of them), the same names the server and the robot use
  (`tests/test_sandy_poses.py`); a name it does not have is her resting pose. `SandyPoses` reads
  it, `SandyRig` moves her (every control a spring, so a change of mood is a movement; 120 steps a
  second), `SandyPicture` writes a frame as the shader's rows, and `SandyShader.metal` with its
  headers draws her (`SandyBody.h` her body, face and colours, `SandyHeld.h` what she holds,
  `SandySigns.h` the signs beside her head and the hats, `SandyShapes.h` the uniforms and the shapes
  they share). Her home is a still picture behind her (`SandyHome`). `SandyPainter` draws with one
  pipeline for all: into a `SandyStageView` that moves (60 frames a second when large, 30 when
  small, at most 780 pixels across, fewer when the phone is slow, none off the screen), or once into
  a picture that is kept, for lists: in the chat only the newest line's Sandy moves. Her voice is
  `GeminiLiveManager.loudness`, asked for each frame: she has no mouth, the light where it would be
  follows it. While she rests (`idle`) she plays a small move every 18 to 45 seconds (`SandyLife`). Under Reduce Motion she is a still picture and only that light moves.
- `Services/`: `GeminiLiveManager` (in-app live voice; one shared call that outlives its screen: `CallBar` over the tabs brings it back, the end button, the Live Activity or sign-out end it; a call whose sound does not start is
  ended whole, socket and bar and mic taps, so the next call starts clean; a phone call or Siri
  quiets her and sends nothing until it ends, then the call goes on, or ends with a line when
  its sound cannot come back, `LiveAudio.onLost`; nothing plays on a stopped engine; the `mode`
  frame sets `listeningMode`, the call screen then shows the steady white dot, the time listened and
  «خلصت» (`endListening` sends `listen_end` by `button`), the Live Activity's `writing` phase,
  `listen_cue` a soft tap and tone, `listen_idle` a sentence), `SpeechManager` (reply playback only: nothing is read during a live call, whose mic a switch
  to playback would silence, and once read the audio session is given back with
  `notifyOthersOnDeactivation`, so music lowered under the reply comes back up),
  `NotificationManager`, `SubscriptionManager` (RevenueCat configured once, the account switched with
  `logIn` on sign-in and before a purchase or restore, `logOut` on sign-out; the paid features open
  when the server has the purchase, asked a few times while the webhook lands; a failed refresh keeps
  the known status; the store's error shows on the paywall).
- `Localization/`: one `L10n+<Area>.swift` per feature. Arabic/English, RTL/LTR.
  `App/WindowDirection.swift` puts the app language's direction on the window: sheets, bars and menus
  take theirs from it, not from the environment, so they are right with the phone in another language.
  `Localization/Digits.swift` is the one reading of a typed number (Arabic-Indic and Persian
  digits; a comma or ٬ groups thousands; a point or ٫ starts the fraction); every numeric field
  goes through it instead of `Int(…)` / `Double(…)`, which return nil for «٥٠».
- `Widgets/`: home-screen widgets. The app writes the next five reminders' rings to the app group
  (`UpcomingReminders`, a file kept identical in `SandyWidget/`); the widget makes one entry per
  ring, so each shows until its time and then the next, with no app running. Sandy's widget is
  small, medium and large (the next three reminders, the first four tasks with their ✓, the three
  buttons) and her next reminder on the lock screen; the tasks widget small, medium and large
  (three rows, or eight) and on the lock screen a count, the first two by name, or one line.
  A tap on it opens his tasks (`sandy://todo`).

The Xcode project is in the repo (`ios/SandyApp.xcodeproj`, with `SandyWidget/`,
`SandyAppTests/`, `SandyAppUITests/`); its targets use synchronized groups, so
there is one copy of the sources and nothing to sync. Build from the Xcode GUI.

---

## 7. Android app

**There is no `android/` directory.** It was removed and the work deferred: the
owner's call, 25 Aug 2026: not its turn yet. This section used to describe four
thousand lines of Kotlin, a tab shell and eight mounted features, none of which
is in the tree.

Nothing depends on it. The backend is transport-agnostic by design (§0), so
whenever Android comes back it mounts the same API the iPhone client already
uses, and the only thing to rebuild is the client.

---

## 8. Data model

Written today, and what reads it:

- **The blocks**: `sandy_entries`, `sandy_items`, `sandy_schedules` (§2.12),
  through `scoped()` on `user_id`, and `sandy_changes` (what was deleted or changed, seven days, §2.5).
- **Identity and access**: `sandy_users` (profile, onboarding, persona,
  subscription, `ui_layout`: his pages and their components, schema 2, `{version, rev, pages}`,
  and `ui_layout_history` `{past, future}`, the last 20 documents for undo and redo,
  `features/screen_layout.py`, both forgotten on reset; `layouts`, the per-screen lists of the
  morning of 20 Dec 2026, is read once by `screen_layout.migrate` and removed on his first change), `sandy_auth` (login rate limit), `sandy_usage_daily`,
  `sandy_usage_rl`, `sandy_usage_monthly` (each user's cost this month, `features/allowance.py`; kept
  400 days, erased with the account, kept on a reset with his `sandy_users.spend_limit_usd`).
- **Conversation**: `sandy_stm`, `sandy_pending_state`, `sandy_prompt_cache`,
  `sandy_cache_stamps`, `conversations` (the app's chat threads, filtered by
  `user_id` by hand in `conversations_api.py`; `msg_seq`, the count its lines are numbered from; the
  list gives 200 at a time, `?before=<updated_at>` the older ones), `conversation_messages` (one row
  a line, `{conversation_id, seq, role, text, ts, ...}`, all through `features/chat_lines.py`; unique
  on `(user_id, conversation_id, seq)`, on a user line's `client_msg_id` and on her reply's
  `reply_to` within the conversation, so a line sent twice is kept once), `agent_turns` (the send ledger,
  keyed by the send's `client_msg_id` within its conversation, TTL a day), `turn_stops` (a stopped reply, `_id` `<user>:<thread>`, TTL a day) and
  `sandy_traces` (one row per turn, thirty days, §2.3).
- **Hardware**: `sandy_devices`, `sandy_nodes`, `sandy_device_keys`, `sandy_factory_keys`,
  `sandy_scenes`, `sandy_voiceprints`, `sandy_voice_enroll`, `sandy_firmware`, `sandy_firmware_chunks`,
  `node_pair_challenges`, `node_sightings`.
- **The browser**: `sandy_browser_sites` (his level, sealed sign-in, and the backend hosts he allowed or refused per site),
  `sandy_browser_forms` (each page's form map, 30 days) and `sandy_browser_jobs` (his fills, a day), all scoped and erased with the account (§2.4b).
- **Outside services**: `sandy_connections`, one row a service, unique on `(user_id, key)`: its address, era, status
  on | expired, its tools as last listed, his sign-in sealed, and a sign-in begun (`pending`, ten minutes); scoped,
  erased with a reset and with the account (§2.4h).
- **His skills notebook**: `sandy_skills` (one row a skill: name, `name_key` unique with
  `user_id`, the short description, `status` draft | active | paused, `current` version,
  `successes` and `trial` of a draft, `activated_by` yes | screen | auto, `last_used_at`) and
  `sandy_skill_versions` (one row a version, `_id` `<skill>:<n>`, never changed once written: when
  to use, steps `[{text, tool?}]`, pitfalls, check, sealed with `SANDY_LTM_KEY`; author, reason
  new | edit | restore, `restored_from`), both scoped, through `features/skill_store.py` only.
  A version's number is `$inc` on the skill's row, so two writers never share one; at most
  thirty versions (the oldest go, never the current), a hundred skills, a name of 50 and a
  description of 80, fifteen steps of 300. Every write of his (`add`, `edit`, `restore`,
  `set_status`, `remove`, a version pruned) is kept for undo (`skill_store._kept` → `blocks.changes`).
  `sandy_users.reply_on_robot` (his «reply on the robot» switch, §2.4f) is written by
  `users_store.set_reply_on_robot` only, through `robot_voice.set_wanted`.
  `sandy_users.skills_auto` (his permission for a draft to turn on after two clean trials) is
  set by `skill_store.set_auto` only, which refuses under `ctx.IN_TOOL`. A change sends
  `{"sync": "skills"}` (`schedule_sync`). Erased with the account and with a reset.
- **Learning (phase five)**: `sandy_rules` (his rules: text, lang, status active | paused,
  source, the rule it `replaced`; `features/rules_store.py`), scoped on `user_id`, erased with
  the account and with a reset (§2.4c); `sandy_suggestions` (what she offers to do on her own, one
  row per routine, and the day's offer slots; `features/suggestions_store.py`), scoped, unique on
  `(user_id, key)`, TTL on `expire_at` for the open ones, erased with the account and a reset (§2.4d).
- **Listening (phase eight)**: `sandy_listen` (`features/listen_store.py`, one row a session:
  channel, lang, status open | ended | saved | discarded, sealed `segments` by batch number, the
  sealed digest, `note_id`), scoped on `user_id`, TTL on `expire_at` (30 days after it ends, at once
  when discarded), erased with the account and with a reset (§3.3). `sandy_users.listen_consent_at`
  is forgotten by a reset.
- **Pages (phase four)**: `sandy_boards`, `sandy_board_versions`, `sandy_board_presses`
  (`blocks/boards.py`, §2.12), scoped on `user_id`, erased with the account and with a reset.
- **Phase nine** (§2.4e): `sandy_jobs` (background work: sealed request and result, status
  running | done | failed | stopped, steps, beat, `told_at`, `seen`; `features/jobs.py`),
  `sandy_call_inbox` (a job's end waiting for an open call; `voice_ws/inbox.py`), `sandy_people`
  (the people he talks about, sealed words, plain `key`/`aka`; `features/people_store.py`), all
  scoped on `user_id` and erased with the account (`account_delete`); `sandy_users.brief_told` is
  forgotten by a reset (`USER_ROW_FORGOTTEN`).
- **The radio** (§2.4f): `sandy_radio` (his one station, favourite and `rev`, scoped, erased with
  the account) and `sandy_radio_health` (shared, one row a curated station: `fails_in_row`,
  `benched`, `url_now`, `phone_dead`; `NOT_ERASED`, no user in it).
- **Everything else**: `sandy_focus`, `sandy_photos` + the `sandy_photo_files`
  GridFS bucket, `sandy_push_tokens`, `sandy_daily_nudge`, `sandy_nudge_locks`.

The pre-blocks stores (`sandy_tasks`, `sandy_facts`, `web_chat_history`, `guest_usage` and
the rest of the old per-feature collections) were dropped on 9 Dec 2026. Account deletion
(`features/account_delete.py`) erases a person's rows in every collection above:
most by `user_id` or `chat_id`, `sandy_voice_enroll` by `_id`, `turn_stops` by its `<user>:` prefix, so a deleted account leaves nothing behind.
Every collection the code opens is either erased there or named in
`account_delete.NOT_ERASED` with its reason (hardware keys, TTL'd nonces, firmware);
`tests/test_every_collection_is_erased_or_excused.py` reads the code (`db[...]`, `scoped(db, …)`,
the blocks' `_base.coll(…)`, GridFS; `tests/collections_in_code.py`) and fails on a collection that
is neither, or whose name it cannot read; a store that writes outside the scope has its own write
tried against the erase (`tests/test_review_account_delete.py`); a task's
`sandy_task_state` and `sandy_task_results` go with the account and with a reset. A partial erase answers 500 `partial` with a
`message`, keeps the account row, and keeps the photo rows when their GridFS bytes
could not go (the rows are the way back to them), so asking again carries on from
what is left; the app shows `account.reset.partial` / `account.delete.partial`.
«Reset my data» (`wipe_account_data`) runs the same erase but keeps the robot and its
devices, the push tokens and the usage counters, and on the `sandy_users` row keeps the
account (`USER_ROW_KEPT`: sign-in, subscription, token generation, zone, the confirmation links' daily count) while the person
goes (`USER_ROW_FORGOTTEN`: onboarding back to new, persona, budget, city, the skills permission, notification
settings). Every field the code writes to that row is in one of the two;
`tests/test_reset_keeps_the_account.py` fails on one that is not.

Indexes are created at boot on the raw handle, by each store's `init_*` and
`init_blocks`, and by `bootstrap.ensure_indexes()` for the rest (pending state,
prompt cache, pairing TTLs, conversations, attachments, the fills' `steel_id`, focus, and one active focus session
per user, `focus_store.ensure_one_active`, which first closes the extra ones, the newest kept), one `try` per
index, so one failure cannot skip the rest. `sandy_stm`'s three are created on
first use by `brain/stm.py::_ensure_stm_indexes`, same one-try-each rule, and
retried until they exist: `(user_id, updated_at desc)` is what keeps the
cross-channel read from scanning every conversation on the server.

---

## 9. Tests and CI

About 420 test files, pytest + mongomock, no hardware and no live credentials needed.
`tests/test_voice_ws_integration.py` is the one local integration set: it starts the real
app on a local port and talks to `/voice` over a real WebSocket, with only Gemini faked
(handshake, replay, oversized frames, relay order, barge-in, a hanging tool, a hanging
dial, quota, disconnect cleanup, the call lease, the per-worker cap, repeated cycles).
Everything else drives functions directly. Nothing in the suite reaches real Gemini or a board.
`tests/test_device_system.py` carries the headline guarantee: the brain may only
act on a **registered** device with a **validated** action, and refuses with the
allowed list rather than guessing. `tests/contracts/` holds the contracts between the
parts (§2.9b); `tests/test_tenant_isolation.py` runs every store through the
isolation contract; the `test_brain_*` files drive the loop with a scripted model.
The radio (§2.4f): `test_radio_tools.py` (the tools, the curated file, no on-demand music in the
code), `test_radio_relay.py` (the relay with a fake feeder and clock), `test_radio_health.py`
(health, the safe opener, the decoder on a real WAV, the routes), `test_radio_voice.py` (the
`mode: radio` hello over the real socket, with Gemini faked).

**His pages** are tested the same way: `tests/test_boards_spec.py` (with five hundred mutated
descriptions, none saved), `test_boards_resolve.py`, `test_boards_tools.py`,
`test_boards_buttons.py`, `test_boards_api.py` and `test_boards_isolation.py`, over the ten shared
fixtures in `tests/fixtures/boards/` (`board_fixtures.py`); the app's copies in `app/` are written
by `SANDY_WRITE_BOARD_FIXTURES=1` and read by the iPhone tests.

The app's unit tests run from the terminal with `scripts/run_ios_tests.sh`, which keeps every
run's log, result bundle and failed tests by name in `ios/test-results/` (not in git). The test
bundle's principal class (`SandyAppTests/TestRun.swift`, `INFOPLIST_KEY_NSPrincipalClass`)
removes the cache folders of the accounts the tests made once the run ends.

**The gate** (`scripts/gate`, its README is the reference): one command, `fast` or `full`, run by
hand, by the pre-push hook (`.githooks/pre-push`, off until the owner sets `core.hooksPath`) and by
CI. It maps what changed since `origin/main` to the server, the app or the robot and runs those
checks (the server tests in order; `SANDY_GATE_PARALLEL=1` runs them in four processes, off by default; the contracts of §2.9b on their own, `gate contracts`, and in fast and full); a path it cannot place runs everything. Each check says passed, failed, skipped, blocked
(a tool missing) or needs the robot, and a failure names the file and line. The checks are one
list, `CHECKS` in `scripts/gate/checks.py`; the debt they hold back (big files, repeated code,
unused names, SwiftLint warnings) is `scripts/gate/baseline.json`, which can only go down.
`tests/test_gate.py` plants each kind of fault in a throwaway repository. A commit that says it
fixes a bug changes a test, or says why not on a line `No-test: <reason>`. The server tests name
every skip with its reason, and in CI a skip fails unless `CI_SKIPS_ALLOWED` lists it.
A fourth level, `speed`, runs on its own (README, «The speed level»): every query the server's
code makes in the tests held to the indexes it makes as it boots or on first use (`tests/query_recorder.py`,
`scripts/gate/queries.py`, the known ones the `queries` list of the baseline), the main routes'
answer times on test data with her model replaced (`speed_server.py`), the app's start
(`SandyAppUITests`), and the firmware's size and memory from a real build. It measures only when
nothing else builds or tests on the Mac (`speed.busy`, asked before a time and again after it), and its budgets (`speed.json`) come only
from such a measurement (`--record`); with none, blocked. Scrolling is
`SandyAppTests/ScrollSpeed`: the chat, My Life and Today with made-up data from a stubbed server (the
simulator has no account), the main thread's CPU ms a frame.

The public pages (`.github/workflows/pages.yml`): on a push to `main` that changes `site/`,
that folder alone goes to GitHub Pages (Settings > Pages > Source: GitHub Actions). Never
`docs/`, which stays out of git.

The database backup (`.github/workflows/db-backup.yml`, `scripts/db_backup.sh`, [`BACKUPS.md`](BACKUPS.md)):
nightly `mongodump` of `MONGODB_DB_NAME`, piped into gpg (`BACKUP_PASSPHRASE`), uploaded as an
artifact kept 7 days, then restored into a throwaway server under `<db>_restore_check` and
failed unless every document came back. Atlas M0 keeps no backups of its own.

CI (`.github/workflows/tests.yml`) answers under three names, `test`, `firmware` and `ios`, and each
runs the gate for its area after giving it its tools:

- `test`: the server and the whole tree. A real MongoDB replica set for the transaction tests, and
  the cJSON of `dependencies.lock`, checked by its hash, so `tests/test_firmware_link.py` (the
  robot's link against the server's, both real) runs there; with `CI` set it fails without it
  instead of skipping. Coverage goes to Codecov when the tests ran.
- `firmware`: the gate inside the ESP-IDF v6.0.1 image: the C declaration-order check and a real
  `idf.py build` of the robot brain, against a placeholder `secrets.h` the gate puts in and takes
  away.
- `ios`: green when two Macs side by side are, `ios-code` and `ios-app`. The first: the pinned
  SwiftLint, then the gate: SwiftLint (errors and any warning over the baseline fail), `swiftc
  -typecheck` over the app's sources, the layout engine's `swift test`, and any other check of the
  app that needs no simulator. The second: `scripts/run_ios_tests.sh`, which builds the whole scheme
  (the widgets and the share extension too) and runs the app's XCTests on a simulator, its results
  kept as an artifact when it fails.

Android has no gate because there is no Android (§7).

CI runs on push only, every branch, so a pull request runs once. A new push cancels the old run of
the same branch; main always runs everything and is never cancelled, because Heroku waits for it.
Its token only reads, and its actions are pinned by commit.

Every package is pinned: `requirements.txt` names what the code uses, `constraints.txt` (which both
requirements files read, so Heroku installs by it too) what those bring, `tests/test_pins.py` says
when one is missing. One comes from the repo itself, not PyPI: browser-use's wheel in `cloud/vendor`
(`--find-links`, §2.4b; `tests/test_vendored_browser_use.py` holds its code to the published one), and
`constraints.txt` keeps its PyPI version, the one the gate asks the list of known holes about. Test and lint tooling is in `requirements-dev.txt`, which CI installs
alongside. It carries `pyOpenSSL`: without it
collection dies before the first test on an OpenSSL symbol mismatch
(`AttributeError: module 'lib' has no attribute ...`), which this paragraph used
to ask the next person to fix by hand. Coverage has a floor
(`COVERAGE_FLOOR` in `scripts/gate/checks.py`, 86; 88.6% on 22 Dec 2026).

---

## 10. Diagnosing without hardware

The sandbox proxy blocks raw WebSocket and non-allowlisted HTTPS, but a **browser**
can reach the deployed app. Open any page on the Heroku origin and run JS:

```js
const ws = new WebSocket("wss://<app>.herokuapp.com/voice");
ws.onopen    = () => ws.send(JSON.stringify({type:"hello",device_id:"probe",ts:Date.now(),hmac:"00"}));
ws.onmessage = e  => console.log(e.data);
```

The reply distinguishes every failure mode in the table in §3.1, including
whether the server has a key configured at all, without touching the robot.

To prove the board's own key works, compute the HMAC where the secret lives
(never paste it into a browser), generate candidate timestamps a little in the
future, and have the page pick the one nearest its own clock.

**Echo cancelling on the robot:** with the dev firmware on the LAN,
`~/sandy_app_venv/bin/python scripts/echo_probe.py <board ip>` arms the probe, waits for her
to talk, and reports what the front end did with her own voice. Measure before touching the
barge-in thresholds: on 9 Oct 2026 the reference wandered up to 300 ms behind the echo and the
cancelling added 8 dB instead of removing any.

**Serial log:** on macOS the
port must be opened *before* `stty` is applied and read from that same descriptor:
`cat` reopening the port resets the termios settings and you get garbage.

---

## 11. Conventions and hard rules

From `CONVENTIONS.md` and the owner's standing instructions:

- **Work goes on a branch; the owner merges it.** Nobody pushes to `main` or deploys by hand:
  Heroku deploys `main` once its checks pass. No force push, and never past a failing gate.
- Removals must be complete: no dead code, no orphan imports, no stale wiring.
- No `except Exception: pass`. Catch the narrowest exception; broad catches only
  at true boundaries (background thread, request handler, external call).
- One `logger = logging.getLogger(__name__)` per module, area-prefixed messages
  (`[router]`, `[auth]`, `[voice]`), lazy `%s` formatting, never `print`.
- All fire-and-forget work goes through `utils/thread_pool.submit_background`. Work asked for later
  (a burst of writes to settle first) goes through `submit_later`, one waiting thread for all of
  it: no worker of the pool (ten) ever sleeps on a wait (`tests/test_background_never_sleeps.py`).
  What someone is waiting for (a sign-in code, her voice on the robot) goes through `submit_soon`, a
  small pool no burst of the shared one stands before.
  Raw `threading.Thread` is not allowed for it (exempt: long-lived singletons such as the
  speaker-model warm-up, and work the request waits on).
- Docs and commit messages in English. Conversation with the owner in Arabic.
- `docs/` is excluded by `.gitignore`: working notes that exist only on the owner's machine.
  What the project needs written down lives at the repo root.
