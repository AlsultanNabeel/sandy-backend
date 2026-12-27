"""The chat's two routes: a reply in one piece, and the reply streamed as it is written (SSE)."""

import functools
import json
import logging
import queue
import threading
import time

from flask import Response, g, jsonify, request

from app.api import answer_places
from app.api.auth_handlers import require_auth
from app.api.intake import line_of
from app.brain import lang, language_guard
from app.config import ROUTE_BUDGET_S
from app.features import threads
from app.utils import turn_timing

logger = logging.getLogger(__name__)

# A retried send whose first run is still going waits this long on the stream route.
_DUPLICATE_WAIT_S = 120
# Line ends to a reader that splits on Unicode lines, as the app's does: inside a reply they
# would cut its event in two, and the turn's `done` would never be read.
_LINE_ENDS = str.maketrans({"\x85": "\\u0085", "\u2028": "\\u2028", "\u2029": "\\u2029"})


def _sse(obj) -> str:
    """One event of a stream, on one line whatever its words hold."""
    return f"data: {json.dumps(obj, ensure_ascii=False).translate(_LINE_ENDS)}\n\n"


def _still_processing() -> dict:
    return {"error": "still_processing", "message": lang.say("still_answering")}


def register_agent_api(app, *, mongo_db=None):
    from app.api.metering import limit_response as _limit_response, meter_or_error as _meter_or_error

    def _timed(route: str):
        """The chat route under a timer (`utils/turn_timing`), from its request's arrival. Inside
        `require_auth`, so the token check is the line's ``auth``."""
        def wrap(view):
            @functools.wraps(view)
            def timed_view(*args, **kwargs):
                arrived = g.get("arrived")
                with turn_timing.timing(route, t0=arrived):
                    if arrived is not None:
                        turn_timing.add("auth", (time.perf_counter() - arrived) * 1000)
                    return view(*args, **kwargs)
            return timed_view
        return wrap

    def _run_authenticated_agent(claims: dict, body: dict, *, saves_after: bool = False):
        """Run one brain turn for the caller and format the reply: (the result, what the next
        turn reads still to write, the turn's trace to write once the caller has answered).
        What the next turn reads (its memory, its held confirmation, what the answer settled)
        is written before it returns, and the second is a no-op, unless ``saves_after``: then
        the caller answers first and writes them, holding the next turn meanwhile
        (`saving_turn` / `wait_for_saves`).

        Shared by /api/agent and /api/agent/stream (inside its worker thread). Raises on failure.
        """
        from app.brain import context_memory, pending, stm
        from app.brain.loop import Writes, first_reads, run_turn
        from app.features import allowance, robot_voice
        from app.utils.thread_pool import at_once
        from app.utils.user_profiles import active_user_profile_context, build_user_profile

        user_id = claims.get("user_id") or ""
        role = claims["role"]
        message = str(body.get("message") or "").strip()

        with turn_timing.step("profile"):
            _profile = build_user_profile(claims)
        # A turn answered just before may still be writing what this one reads.
        with turn_timing.step("wait_saves"):
            wait_for_saves(mongo_db, user_id)
        # Optional chat session: each conversation gets its own memory thread.
        conversation_id = str(body.get("conversation_id") or "").strip()
        # Must match run_turn's thread_id so the held action round-trips.
        thread_id = conversation_id or user_id
        cmid = _client_msg_id(body)
        from app.features import attachments
        # His memory's lookup starts first and runs while the turn's own reads and checks do
        # (`context_memory.lookup_ahead`): after the wait above, so it sees what the last turn wrote.
        with active_user_profile_context(_profile), context_memory.lookup_ahead(message, thread_id):
            sent = attachments.for_message(body.get("attachments") or [])
            # The held confirmation, the conversation so far and the turn's own first reads, at once.
            with turn_timing.step("load"):
                loaded_pending, (_, history), trials, complete = (f.result() for f in at_once(
                    lambda: pending.load(thread_id, user_id, mongo_db),
                    lambda: stm.history(thread_id, user_id),
                    *first_reads(message, user_id, thread_id, sent)))
            state = run_turn(
                message,
                user_id=user_id,
                chat_id=user_id,
                conversation_id=conversation_id or None,
                pending_state=loaded_pending,
                claim=lambda nonce: pending.claim(thread_id, user_id, mongo_db, nonce) is not None,
                history=history,
                trials=trials,
                complete=complete,
                attachments=sent,
                client_msg_id=str(body.get("client_msg_id") or ""),
                deferred=True,
            )
        # A stand-in turn (the tests') hands back nothing to write.
        writes = state.pop("writes", Writes())

        made = state.get("execution_result") or {}
        image = None
        img_bytes = made.get("image_bytes")
        if img_bytes:
            # Kept as an attachment: the chat shows it, and its history brings it back.
            with active_user_profile_context(_profile), turn_timing.step("image_save"):
                try:
                    image = attachments.save(img_bytes, "sandy.png", "image/png",
                                             source=attachments.DRAWN)
                except attachments.AttachmentError:
                    logger.warning("[web_agent] generated image not saved")
                    # It never reached him, so she does not remember sending it.
                    state.get("sent", [])[:] = [x for x in state.get("sent", []) if x["kind"] != "image"]

        # Deleted while she answered, the conversation or the whole account: nothing is written back.
        _here = functools.partial(threads.there, mongo_db, user_id, conversation_id)

        def _saves():
            if not _here():
                return
            with turn_timing.step("persist"):
                for done in at_once(writes.memory, writes.after,
                                    lambda: pending.save(thread_id, user_id, mongo_db,
                                                         state.get("pending_state"), loaded_pending)):
                    done.result()
        if not saves_after:
            _saves()
        text = state.get("final_response") or ""
        result = {"reply": text, "role": role}
        if image is not None:
            result["image"] = image
        if state.get("undo"):
            # The «تراجع» the app shows under this reply for a few seconds (`POST /api/undo`).
            result["undo"] = state["undo"]
        if state.get("live"):
            # The fill it named: the app's «خليني أشوف» under the reply, never a link in its words.
            result["live"] = state["live"]
        if state.get("files"):
            # A file she made (a table's CSV): the app's chip under the reply, kept with it.
            result["files"] = state["files"]
        if state.get("boards"):
            # A page she made or changed: the app's «open the page» under the reply.
            result["boards"] = state["boards"]
        if state.get("radio"):
            # The radio's change: the app's player does it (`tools_radio.payload`).
            result["radio"] = state["radio"]
        if state.get("jobs"):
            # Background work it started: a card for each under the reply (`GET /api/jobs/<id>`).
            # `job` is the last one, for an app from before one reply could start two.
            result["jobs"] = state["jobs"]
            result["job"] = state["jobs"][-1]
        if state.get("parts"):
            # Charts, warnings, links and buttons under the reply (`brain/parts.py`, the
            # `chat_parts` switch); absent otherwise, so an app that does not know them is as before.
            result["parts"] = state["parts"]
        # His «reply on the robot» switch: the robot says it too (`robot_voice`); absent when off.
        robot = robot_voice.reply(user_id, text)
        if robot is not None:
            result["robot_voice"] = robot
        told = allowance.notice(user_id, "chat")
        if told is not None:
            # Near the end of his month's allowance, or past it: the app's line under the reply.
            result["allowance"] = told

        def _keep():
            if not _here():
                return
            with turn_timing.step("keep_lines"):
                keep_turn(mongo_db, user_id, conversation_id, cmid, message,
                          [attachments.public(a) for a in sent], result, state.get("shown"))

        def _saves_and_keep():
            kept, = at_once(_keep)      # beside them: the next message waits for both
            try:
                _saves()
            finally:
                kept.result()
        if not saves_after:
            _keep()
        return result, (_saves_and_keep if saves_after else (lambda: None)), (lambda: writes.trace() if _here() else None)

    from app.api.conversations_api import (claim_turn, ensure_conversation, finish_turn, keep_turn, release_turn,
                                           saving_turn, turn_status, valid_client_id,
                                           wait_for_saves)

    def _conversation_refusal(user_id: str, body: dict):
        """A named conversation must be the caller's; the first turn naming a new app-chosen id creates it."""
        cid = str(body.get("conversation_id") or "").strip()
        if not cid or mongo_db is None:
            return None
        if ensure_conversation(mongo_db, user_id, cid):
            return None
        return jsonify({"error": "conversation_not_found"}), 404

    def _client_msg_id(body: dict) -> str:
        cmid = body.get("client_msg_id")
        return cmid if valid_client_id(cmid) else ""

    def _asked(claims):
        """((the body, his words, his role, his id, the send's id, the conversation), None) of a
        chat request, or (None, its refusal)."""
        body = request.get_json(silent=True) or {}
        message, unread = line_of(body)
        if unread is not None:
            return None, unread
        user_id = claims.get("user_id") or ""
        refused = _conversation_refusal(user_id, body)
        if refused is not None:
            return None, refused
        return (body, message, claims["role"], user_id, _client_msg_id(body),
                str(body.get("conversation_id") or "").strip()), None

    places = answer_places.in_app(app)

    def _admitted(kind, parts, role, user_id, cmid, cid):
        """(a place for a turn he has paid for, None), or (None, what he is told). Turns still going
        (his own past a 504, or the server's) refuse it before it is paid for."""
        place, full = places.take(user_id, kind, parts)
        told = answer_places.refused(full) if place is None else None
        if place is not None:
            with turn_timing.step("meter"):
                over = place.unless(lambda: _meter_or_error(role, user_id))
            told = (jsonify(_limit_response(over)), 429) if over else None
        if told is not None and cmid:
            release_turn(mongo_db, user_id, cmid, cid)
        return place, told

    def _begun(place, worker, user_id, cmid, cid):
        """The turn begun in a thread of its own; what he is told when the machine has none left."""
        told = answer_places.begun(place, worker)
        if told is not None and cmid:
            release_turn(mongo_db, user_id, cmid, cid)
        return told

    @app.route("/api/agent", methods=["POST"])
    @require_auth
    @_timed("agent")
    def web_agent(claims):
        asked, refused = _asked(claims)
        if refused is not None:
            return refused
        body, _, role, user_id, cmid, cid = asked
        # Idempotency: a retried send (same client_msg_id, same conversation) is
        # answered from the ledger — never run, never metered twice.
        if cmid:
            with turn_timing.step("claim"):
                turn, cached = claim_turn(mongo_db, user_id, cmid, cid)
            if turn == "done":
                return jsonify(cached), 200
            if turn == "processing":
                return jsonify(_still_processing()), 409

        place, told = _admitted("plain", ("turn",), role, user_id, cmid, cid)
        if told is not None:
            return told

        outcome: dict = {}
        finished = threading.Event()

        def _worker():
            try:
                outcome["result"], _, trace = _run_authenticated_agent(claims, body)
                turn_timing.mark("done")
                with turn_timing.step("trace"):
                    trace()
            except Exception:
                logger.exception("[web_agent] user pipeline failed")
            try:
                if cmid:
                    with turn_timing.step("ledger"):
                        finish_turn(mongo_db, user_id, cmid, outcome.get("result"),
                                    error="result" not in outcome, cid=cid)
            finally:
                place.over("turn")
                finished.set()
                turn_timing.emit()

        # A turn with tools can outlast Heroku's 30 s (H12, the turn going on unseen): past
        # `ROUTE_BUDGET_S` the caller is told it is still answering, and the turn it paid for
        # finishes in its thread, its reply in the ledger for a retry and in the conversation.
        told = _begun(place, _worker, user_id, cmid, cid)
        if told is not None:
            return told
        if not finished.wait(ROUTE_BUDGET_S):
            return jsonify(_still_processing()), 504
        if "result" not in outcome:
            return jsonify({"error": "internal_error"}), 500
        return jsonify(outcome["result"]), 200

    @app.route("/api/agent/stream", methods=["POST"])
    @require_auth
    @_timed("stream")
    def web_agent_stream(claims):
        """/api/agent with the chat reply streamed token by token over SSE (accounts only)."""
        from app.brain.model import clear_stream_hooks, set_stream_hooks

        asked, refused = _asked(claims)
        if refused is not None:
            return refused
        body, message, role, user_id, cmid, cid = asked

        sse_headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}

        # A retry of a send the network cut: replay the stored reply, or wait for the running one.
        if cmid:
            with turn_timing.step("claim"):
                turn, cached = claim_turn(mongo_db, user_id, cmid, cid)
            if turn == "done":
                return Response(_sse({**cached, "done": True}),
                                mimetype="text/event-stream", headers=sse_headers)
            if turn == "processing":
                # Said now: the stream runs after the request, outside its language.
                still = _still_processing()
                waiting, _ = places.take(user_id, "wait")
                if waiting is None:
                    return jsonify(still), 409
                sent = (user_id, cid, cmid)
                newest = places.newest(sent)

                def _await_first_run():
                    try:
                        yield from _first_run()
                    finally:
                        _waited()

                def _waited():
                    places.waited(sent, newest)
                    waiting.over("turn")

                def _first_run():
                    deadline = time.monotonic() + _DUPLICATE_WAIT_S
                    last_ping = time.monotonic()
                    while newest() and time.monotonic() < deadline:
                        status, result = turn_status(mongo_db, user_id, cmid, cid)
                        if status == "done":
                            yield _sse({**(result or {}), "done": True})
                            return
                        if status in ("error", "missing"):
                            yield _sse({"error": "internal_error"})
                            return
                        if time.monotonic() - last_ping >= 10:
                            last_ping = time.monotonic()
                            yield ": keep-alive\n\n"
                        time.sleep(0.5)
                    yield _sse(still)

                waits = Response(_await_first_run(), mimetype="text/event-stream",
                                 headers=sse_headers)
                waits.call_on_close(_waited)     # he left before its first line
                return waits

        # Held until both the turn and the line that carries it are over: a phone that left is
        # found at the next word or beat, and its turn goes on to its end.
        place, told = _admitted("stream", ("turn", "line"), role, user_id, cmid, cid)
        if told is not None:
            return told

        chunk_queue: "queue.Queue" = queue.Queue()
        outcome: dict = {}

        def _text_out(piece) -> None:
            # Marked as it goes out, after `language_guard.streamed` held what it holds.
            turn_timing.mark("first_text")
            chunk_queue.put(piece)

        def _step_out(name, line=None) -> None:
            turn_timing.mark("first_step")
            chunk_queue.put({"step": name, **({"line": line} if line else {})})

        def _worker():
            try:
                _turn()
            finally:
                place.over("turn")

        def _turn():
            # Stream hooks and the profile are thread-local: set them in this thread.
            # A piece in the wrong language is never sent (`language_guard.streamed`).
            set_stream_hooks(on_start=lambda: None,
                             on_chunk=language_guard.streamed(_text_out, message),
                             on_step=_step_out)
            trace = saves = None
            try:
                # With the ledger, `done` goes out before the writes the next turn reads: the
                # turn is marked saving and his next message waits on it (`wait_for_saves`).
                outcome["result"], saves, trace = _run_authenticated_agent(
                    claims, body, saves_after=bool(cmid))
                with turn_timing.step("saving_mark"):
                    marked = not cmid or saving_turn(mongo_db, user_id, cmid, cid)
                if not marked:
                    # Not marked, so nothing would hold the next turn: written before `done`.
                    saves()
                    saves = None
            except Exception:
                logger.exception("[web_agent_stream] user pipeline failed")
                outcome["error"] = True
            finally:
                clear_stream_hooks()
                # The reply is whole: done goes out now.
                turn_timing.mark("done")
                chunk_queue.put(None)  # sentinel: no more chunks
            if saves is not None:
                try:
                    saves()
                except Exception:  # noqa: BLE001 — the reply is out: logged, the turn stays answered
                    logger.exception("[web_agent_stream] the writes after the reply failed")
            if trace is not None:
                with turn_timing.step("trace"):
                    trace()
            if cmid:
                # Last: a resend of this message waits on the ledger until the turn wrote it all.
                with turn_timing.step("ledger"):
                    finish_turn(mongo_db, user_id, cmid, outcome.get("result"),
                                error=bool(outcome.get("error")), cid=cid)
            turn_timing.emit()

        # Not fire-and-forget (C3b): the request waits on this thread, and a
        # shared-pool worker per stream would starve background work. In a copy of the
        # request's context, as /api/agent's: the account row it read stays read.
        told = _begun(place, _worker, user_id, cmid, cid)
        if told is not None:
            return told

        def _generate():
            try:
                yield from _events()
            finally:
                place.over("line")

        def _events():
            while True:
                try:
                    item = chunk_queue.get(timeout=10)
                except queue.Empty:
                    # SSE comment so Heroku's router doesn't kill a slow turn (H12).
                    yield ": keep-alive\n\n"
                    continue
                if item is None:
                    break
                # A tool about to run ({"step": name}) or a piece of the reply.
                event = item if isinstance(item, dict) else {"text": item}
                yield _sse(event)

            if outcome.get("error"):
                yield _sse({"error": "internal_error"})
                return

            payload = dict(outcome.get("result") or {})
            payload["done"] = True
            yield _sse(payload)

        line = Response(_generate(), mimetype="text/event-stream", headers=sse_headers)
        line.call_on_close(lambda: place.over("line"))     # he left before its first word
        return line
