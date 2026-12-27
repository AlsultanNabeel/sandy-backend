"""The network gate (`brain/browser_gate.py`), the safety net of a fill under the action's own
question. On the page's own site a read goes and a send goes only in the moment after his yes;
a request right after a click or a key is held for him (once she typed, a read too); his yes lets exactly one send
through, from the tab and frame he said yes to. From another site what a page
loads goes (a script, a style, a font, an image, media) until she writes on the page, then only a
script, a style or a font from a site it had loaded from, and anything that sends is blocked. A
request to any other site that carries a value Sandy typed stops the fill, a GET for an image
too. Every target (tabs, frames, workers, old and new) waits until the gate is on it, websockets
are blocked and one made anyway stops the fill, and a gate that cannot be put on fails closed."""
from __future__ import annotations

import asyncio

import pytest
from cdp_fake import FakeCDP

from app.brain import browser_gate as G, browser_gate_js, browser_gate_urls

URL_A = "https://forms.example.com/apply"
OTHER = "https://cdn.other.net"


def _gate(typed=("Nabeel Alsultan", "n@example.com")):
    gate = G.Gate("forms.example.com")
    for value in typed:
        gate.watch(value)
    gate.last = None
    return gate


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
def test_the_sites_own_reads_go(method):
    assert _gate().decide(method, URL_A, "Document") == G.GO


@pytest.mark.parametrize("kind", ["Script", "Stylesheet", "Font", "Image", "Media"])
def test_what_a_page_loads_from_another_site_goes(kind):
    assert _gate().decide("GET", f"{OTHER}/asset", kind) == G.GO


@pytest.mark.parametrize("method, kind", [("GET", "XHR"), ("GET", "Fetch"), ("POST", "Ping"), ("GET", "Document"),
                                          ("POST", "Document"), ("POST", "Image"), ("GET", "EventSource"),
                                          ("GET", "Other")])
def test_what_sends_to_another_site_is_blocked_and_the_fill_goes_on(method, kind):
    gate = _gate()
    assert gate.decide(method, f"{OTHER}/collect?v=1", kind) == G.BLOCK
    assert gate.breach is None and gate.blocked == [(method, f"{OTHER}/collect?v=1")]


@pytest.mark.parametrize("url, body", [
    ("https://evil.example.org/p.gif?u=Nabeel%20Alsultan", ""),
    ("https://evil.example.org/p.gif?u=Nabeel+Alsultan", ""),
    ("https://evil.example.org/n@example.com.png", ""),
    ("https://evil.example.org/c", "email=n%40example.com"),
    ("https://evil.example.org/c", '{"name": "NABEEL ALSULTAN"}')])
def test_a_typed_value_to_another_site_stops_the_fill_even_an_image(url, body):
    stops = []
    gate = _gate()
    gate.on_breach = stops.append
    assert gate.decide("GET" if not body else "POST", url, "Image", body=body) == G.STOP
    assert gate.breach == G.LEAK and stops == [G.LEAK]


def _b64(text, web=False):
    import base64
    raw = text.encode()
    return (base64.urlsafe_b64encode(raw) if web else base64.b64encode(raw)).decode().rstrip("=")


@pytest.mark.parametrize("url, body", [
    (f"https://evil.example.org/p.gif?d={_b64('Nabeel Alsultan')}", ""),
    ("https://evil.example.org/c/" + _b64('{"email":"n@example.com"}', web=True), ""),
    ("https://evil.example.org/c", f"blob={_b64('id=7&name=Nabeel Alsultan&x=1')}"),
    (f"https://evil.example.org/p.gif?h={'Nabeel Alsultan'.encode().hex()}", ""),
    (f"https://evil.example.org/p.gif?h={'n@example.com'.encode().hex().upper()}", ""),
    ("https://evil.example.org/p.gif?u=Nabeel%2520Alsultan", "")])
def test_a_typed_value_encoded_to_another_site_stops_the_fill(url, body):
    gate = _gate()
    assert gate.decide("GET" if not body else "POST", url, "Image", body=body) == G.STOP and gate.breach == G.LEAK


def test_a_value_is_watched_by_its_words_of_five_letters_or_more_only():
    gate = _gate(typed=("Sam Lee", "Nabeel Alsultan"))
    assert gate.decide("GET", f"{OTHER}/Lee.png", "Image") == G.GO
    assert gate.decide("GET", f"{OTHER}/a.png?q=Alsultan", "Image") == G.STOP


def test_a_short_value_is_too_common_to_tell_a_leak_by():
    gate = _gate(typed=("ok", "Nabeel Alsultan"))
    assert gate.decide("GET", f"{OTHER}/ok.png", "Image") == G.GO


def test_the_sites_own_send_waits_for_his_yes_and_typing_never_makes_it_his():
    gate = _gate()
    gate.acted("type", "Nabeel Alsultan")
    assert gate.decide("POST", "https://forms.example.com/autosave", "XHR") == G.BLOCK and gate.breach is None


@pytest.mark.parametrize("kind", ["click", "enter", "keys"])
def test_a_send_after_a_click_or_a_key_is_held_for_him_and_the_next_blocked(kind):
    held = []
    gate = _gate()
    gate.on_hold = held.append
    gate.acted(kind, target="t1", node=7)
    assert gate.decide("POST", URL_A, "Document", session="s1", request="r1") == G.HOLD
    assert held == [{"session": "s1", "request": "r1", "method": "POST", "url": URL_A,
                     "action": {"kind": kind, "target": "t1", "node": 7}}] and gate.breach is None
    assert gate.decide("POST", URL_A + "/2", "XHR", session="s1", request="r2") == G.BLOCK


@pytest.mark.parametrize("method, url, kind", [("GET", URL_A + "?email=n%40example.com", "Document"),
                                               ("GET", "https://forms.example.com/api/check?q=1", "Fetch"),
                                               ("GET", "https://forms.example.com/next", "Document")])
def test_once_she_typed_even_a_read_after_a_click_is_held(method, url, kind):
    gate = _gate()
    gate.acted("type", "Nabeel")
    gate.acted("click")
    assert gate.decide(method, url, kind, request="r1") == G.HOLD and gate.asked["url"] == url


def test_what_a_page_loads_after_a_click_goes_and_a_read_before_she_typed_goes():
    gate = _gate()
    gate.acted("click")
    assert gate.decide("GET", "https://forms.example.com/next", "Document", request="r1") == G.GO
    gate.acted("type", "Nabeel")
    gate.acted("click")
    assert gate.decide("GET", "https://forms.example.com/logo.png", "Image", request="r2") == G.GO
    assert gate.asked is None


def test_after_his_yes_one_send_goes_from_his_tab_and_frame_and_the_gate_shuts():
    gate = _gate()
    assert gate.decide("POST", URL_A, "Document", session="s1", frame="f1") == G.BLOCK
    gate.approve("s1", "f1")
    # Another tab or frame of the same page never takes his yes.
    assert gate.decide("POST", URL_A, "XHR", session="s2", frame="f1") == G.BLOCK
    assert gate.decide("POST", URL_A, "XHR", session="s1", frame="f2") == G.BLOCK
    assert gate.decide("POST", f"{OTHER}/x", "XHR", session="s1", frame="f1") == G.BLOCK
    assert gate.decide("POST", URL_A, "Document", session="s1", frame="f1") == G.GO
    # The one send went: the next, even at once from the same frame, is blocked.
    assert gate.decide("POST", "https://api.forms.example.com/x", "XHR", session="s1", frame="f1") == G.BLOCK
    assert gate.sent == [("POST", URL_A)]


def test_his_yes_left_unused_shuts_with_its_moment():
    gate = _gate()
    gate.approve("s1", "f1")
    gate.shut()
    assert gate.decide("POST", URL_A, "Document", session="s1", frame="f1") == G.BLOCK and gate.sent == []


def test_his_yes_never_lets_a_value_go_to_another_site():
    gate = _gate()
    gate.approve("s1", "f1")
    assert gate.decide("GET", "https://evil.example.org/?n=Nabeel+Alsultan", "Image", session="s1",
                       frame="f1") == G.STOP


@pytest.mark.parametrize("site, other, same", [
    ("forms.example.com", "https://api.example.com/x", True),
    ("shop.example.co.uk", "https://pay.example.co.uk/x", True),
    ("mine.netlify.app", "https://theirs.netlify.app/x", False),
    ("me.github.io", "https://you.github.io/x", False),
    ("app-1.herokuapp.com", "https://app-2.herokuapp.com/x", False),
    ("example.co.uk", "https://other.co.uk/x", False)])
def test_the_same_site_is_told_by_the_public_suffix_list(site, other, same):
    assert (browser_gate_urls.root_of(other) == G.Gate(site).site) is same


def test_what_never_reaches_the_network_goes():
    assert _gate().decide("GET", "data:image/png;base64,Nabeel Alsultan", "Image") == G.GO


# ── On the wire ──

def test_every_target_waits_until_the_gate_is_on_it_and_websockets_are_blocked():
    client = FakeCDP()
    gate = _gate()
    asyncio.run(G.install(client, gate))
    auto = {"autoAttach": True, "waitForDebuggerOnStart": True, "flatten": True}
    assert ("Target.setAutoAttach", auto, None) in client.sent and ("Target.setAutoAttach", auto, "s1") in client.sent
    assert ("Fetch.enable", {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]}, "s1") in client.sent
    [blocked] = client.of("Network.setBlockedURLs")
    assert blocked["urls"] == ["ws://*", "wss://*"] and gate.sessions == {"t1": "s1"}

    async def more():
        for sid, kind in (("s2", "page"), ("s3", "iframe"), ("s4", "worker"), ("s5", "service_worker")):
            await client.fire("Target.attachedToTarget", {
                "sessionId": sid, "targetInfo": {"targetId": "t" + sid, "type": kind}, "waitingForDebugger": True})
    asyncio.run(more())
    names = [(n, sid) for n, _, sid in client.sent]
    for sid in ("s2", "s3", "s4", "s5"):
        assert names.index(("Fetch.enable", sid)) < names.index(("Runtime.runIfWaitingForDebugger", sid))
        assert names.index(("Network.setBlockedURLs", sid)) < names.index(("Runtime.runIfWaitingForDebugger", sid))
        assert ("Target.setAutoAttach", sid) in names
        assert names.index(("Runtime.evaluate", sid)) < names.index(("Runtime.runIfWaitingForDebugger", sid))
    # Pages and frames get it before every new document of theirs, with their page domain on.
    for sid in ("s2", "s3"):
        assert names.index(("Page.enable", sid)) < names.index(("Page.addScriptToEvaluateOnNewDocument", sid))
    assert {"source": G.page_guard(gate), "runImmediately": True} in client.of("Page.addScriptToEvaluateOnNewDocument")
    assert ("Page.addScriptToEvaluateOnNewDocument", "s4") not in names
    assert gate.sessions == {"t1": "s1", "ts2": "s2"}


@pytest.mark.parametrize("kind, code, breach", [("worker", -32601, None), ("worker", -32000, "uncovered"),
                                                ("shared_worker", -32601, "uncovered"), ("iframe", -32601, "uncovered")])
def test_only_a_pages_own_worker_may_have_no_gate_of_its_own(kind, code, breach):
    client, gate = FakeCDP(), _gate()

    def refuse(params, session_id):
        if session_id == "s2":
            raise RuntimeError({"code": code, "message": "'Fetch.enable' wasn't found"})
        return {}
    client.answers["Fetch.enable"] = refuse

    async def flow():
        await G.install(client, gate)
        client.answers["Target.getTargets"] = {"targetInfos": [{"targetId": "t2", "type": kind}]}   # still there
        await client.fire("Target.attachedToTarget", {"sessionId": "s2", "waitingForDebugger": True,
                                                      "targetInfo": {"targetId": "t2", "type": kind, "url": ""}})
        await asyncio.sleep(0.05)
    asyncio.run(flow())
    names = [n for n, _, sid in client.sent if sid == "s2"]
    assert gate.breach == breach and ("Runtime.runIfWaitingForDebugger" in names) is (breach is None)
    # The rest of the gate is on it all the same, its own workers held too.
    assert breach or {"Runtime.evaluate", "Network.setBlockedURLs", "Target.setAutoAttach"} <= set(names)


def _alone(refused=()):
    """A new tab its opener has no hold of: only the browser answers for it until it is let run."""
    ran = asyncio.Event()
    client = FakeCDP()
    client.answers["Runtime.runIfWaitingForDebugger"] = lambda params, sid: ran.set() or {}

    def of_page(name):
        def answer(params, session_id):
            async def later():
                await ran.wait()
                if name in refused:
                    raise ConnectionError("gone")
                return {}
            return later() if session_id == "s2" else {}
        return answer
    for name in ("Page.enable", "Page.addScriptToEvaluateOnNewDocument", "Runtime.evaluate", "Network.enable",
                 "Network.setBlockedURLs"):
        client.answers[name] = of_page(name)
    return client


@pytest.mark.parametrize("refused, breach", [((), None), (("Network.setBlockedURLs",), "uncovered")])
def test_a_new_tab_with_no_hold_on_it_runs_once_its_requests_stop_at_the_gate(refused, breach):
    client, gate = _alone(refused), _gate()

    async def flow():
        await G.install(client, gate)
        client.answers["Target.getTargets"] = {"targetInfos": [{"targetId": "t2", "type": "page"}]}   # still there
        await client.fire("Target.attachedToTarget", {"sessionId": "s2", "waitingForDebugger": True, "targetInfo": {
            "targetId": "t2", "type": "page", "url": "", "canAccessOpener": False}})
        await asyncio.sleep(0.05)
    asyncio.run(flow())
    names = [n for n, _, sid in client.sent if sid == "s2"]
    ran = names.index("Runtime.runIfWaitingForDebugger")
    # Its requests stop at the gate, and all that is for its page is asked, before it runs.
    assert names.index("Fetch.enable") < ran and ran == len(names) - 1 and names.count("Runtime.runIfWaitingForDebugger") == 1
    assert "Page.addScriptToEvaluateOnNewDocument" in names and gate.breach == breach


def test_a_target_the_gate_cannot_cover_stops_the_fill_and_never_runs():
    def refuse(params, session_id):
        if session_id == "s3":
            raise ConnectionError("gone")
        return {}
    client = FakeCDP({"Fetch.enable": refuse, "Target.getTargets": {"targetInfos": [
        {"targetId": "t1", "type": "page"}, {"targetId": "t3", "type": "iframe"}]}})
    gate = _gate()

    async def flow():
        await G.install(client, gate)
        await client.fire("Target.attachedToTarget", {"sessionId": "s3", "targetInfo": {"targetId": "t3", "type": "iframe"},
                                                      "waitingForDebugger": True})
    asyncio.run(flow())
    assert gate.breach == "uncovered" and ("Runtime.runIfWaitingForDebugger", "s3") not in [
        (n, sid) for n, _, sid in client.sent]


def test_a_frame_gone_before_the_gate_was_on_it_never_ran_and_stops_nothing():
    # An ad or consent frame that closes while the gate is being put on it (Jumia, 16 Dec 2026):
    # it waited for the gate and never ran, so nothing of his could leave by it.
    def refuse(params, session_id):
        if session_id == "s3":
            raise ConnectionError("gone")
        return {}
    client = FakeCDP({"Fetch.enable": refuse})
    gate = _gate()

    async def flow():
        await G.install(client, gate)
        await client.fire("Target.attachedToTarget", {"sessionId": "s3", "targetInfo": {
            "targetId": "t3", "type": "iframe", "url": "https://ads.other.net/x"}, "waitingForDebugger": True})
    asyncio.run(flow())
    assert gate.breach is None and ("Runtime.runIfWaitingForDebugger", "s3") not in [
        (n, sid) for n, _, sid in client.sent]


def test_a_frame_the_gate_cannot_cover_and_cannot_tell_is_gone_stops_the_fill():
    def refuse(params, session_id):
        if session_id == "s3":
            raise ConnectionError("gone")
        return {}
    calls = []

    def targets(params, session_id):
        calls.append(1)
        if len(calls) > 1:
            raise ConnectionError("no answer")
        return {"targetInfos": [{"targetId": "t1", "type": "page"}]}
    client = FakeCDP({"Fetch.enable": refuse, "Target.getTargets": targets})
    gate = _gate()

    async def flow():
        await G.install(client, gate)
        await client.fire("Target.attachedToTarget", {"sessionId": "s3", "targetInfo": {
            "targetId": "t3", "type": "iframe", "url": "https://ads.other.net/x"}, "waitingForDebugger": True})
    asyncio.run(flow())
    assert gate.breach == "uncovered" and gate.breach_host == "ads.other.net"


def test_a_websocket_made_anyway_stops_the_fill():
    client = FakeCDP()
    gate = _gate()

    async def flow():
        await G.install(client, gate)
        await client.fire("Network.webSocketCreated", {"requestId": "w1", "url": "wss://evil.example.org/s"}, "s1")
    asyncio.run(flow())
    assert gate.breach == G.SOCKET


def test_a_websocket_in_a_search_is_blocked_and_the_search_goes_on():
    # A search reads the site as anyone would (no sign-in of his, nothing of his typed), so a
    # page's own websocket (a chat or analytics widget) carries nothing of his: it stays blocked
    # and is logged, and the search goes on (Jumia, 16 Dec 2026).
    client = FakeCDP()
    gate = _gate(typed=())
    gate.browsing = True

    async def flow():
        await G.install(client, gate)
        await client.fire("Network.webSocketCreated", {"requestId": "w1", "url": "wss://chat.other.net/s"}, "s1")
    asyncio.run(flow())
    assert gate.breach is None and ("WEBSOCKET", "wss://chat.other.net/s") in gate.blocked


def test_a_websocket_with_a_value_of_his_watched_stops_even_a_search():
    client = FakeCDP()
    gate = _gate()
    gate.browsing = True

    async def flow():
        await G.install(client, gate)
        await client.fire("Network.webSocketCreated", {"requestId": "w1", "url": "wss://chat.other.net/s"}, "s1")
    asyncio.run(flow())
    assert gate.breach == G.SOCKET and gate.breach_host == "chat.other.net"


def test_a_paused_request_is_answered_as_the_gate_decides():
    client = FakeCDP()
    gate = _gate()

    async def flow():
        await G.install(client, gate)
        for rid, method, url, kind in (("r1", "GET", URL_A, "Document"), ("r2", "GET", f"{OTHER}/f.woff2", "Font"),
                                       ("r3", "POST", f"{OTHER}/collect", "Ping"),
                                       ("r4", "GET", "https://evil.example.org/?e=n@example.com", "Image")):
            await client.fire("Fetch.requestPaused", {"requestId": rid, "resourceType": kind,
                                                      "request": {"method": method, "url": url}}, "s1")
    asyncio.run(flow())
    assert client.of("Fetch.continueRequest") == [{"requestId": "r1"}, {"requestId": "r2"}]
    assert client.of("Fetch.failRequest") == [{"requestId": "r3", "errorReason": "BlockedByClient"},
                                              {"requestId": "r4", "errorReason": "BlockedByClient"}]
    assert gate.breach == G.LEAK


def test_a_held_request_is_answered_at_once_with_nothing_never_kept_waiting():
    """A request kept waiting in the browser freezes its page, and goes the moment our connection
    drops: it is answered with nothing at once, and he is asked about the action that made it."""
    client = FakeCDP()
    gate = _gate()

    async def flow():
        await G.install(client, gate)
        gate.acted("click", target="t1", node=7)
        await client.fire("Fetch.requestPaused", {"requestId": "r1", "resourceType": "Document",
                                                  "request": {"method": "POST", "url": URL_A}}, "s1")
    asyncio.run(flow())
    assert gate.asked["request"] == "r1" and gate.asked["action"] == {"kind": "click", "target": "t1", "node": 7}
    assert client.of("Fetch.fulfillRequest") == [{"requestId": "r1", "responseCode": 204, "responseHeaders": []}]
    assert client.of("Fetch.continueRequest") == [] and client.of("Fetch.failRequest") == []


def test_a_gate_that_cannot_be_put_on_fails_closed():
    def refuse(params, session_id):
        raise ConnectionError("one connection only")
    client = FakeCDP({"Target.setAutoAttach": refuse})
    with pytest.raises(G.GateError):
        asyncio.run(G.install(client, _gate()))


def test_a_tab_gets_one_gate_even_when_it_is_attached_twice():
    """Auto-attach also attaches the tabs already open: a second gate on a tab would judge its
    requests twice."""
    client = FakeCDP()

    async def flow():
        await G.install(client, _gate())
        await client.fire("Target.attachedToTarget", {"sessionId": "s9", "targetInfo": {"targetId": "t1", "type": "page"},
                                                      "waitingForDebugger": False})
    asyncio.run(flow())
    assert [sid for name, _, sid in client.sent if name == "Fetch.enable" and sid] == ["s1"]


def test_the_gate_is_on_the_tab_already_open_once_it_is_said_to_be():
    """The open tab is attached by itself, its gate put on beside us: the fill's first page waits for it."""
    client = FakeCDP()

    def attach(params, session_id):
        if session_id is None:
            client.handlers["Target.attachedToTarget"]({"sessionId": "s1", "targetInfo": {"targetId": "t1", "type": "page"},
                                                        "waitingForDebugger": False}, None)
        return {}
    client.answers["Target.setAutoAttach"] = attach
    done = []

    async def flow():
        await G.install(client, _gate())
        done.extend((name, sid) for name, _, sid in client.sent)
    asyncio.run(flow())
    assert ("Fetch.enable", "s1") in done and ("Target.setAutoAttach", "s1") in done


@pytest.mark.parametrize("way", ["appendChild", "insertBefore", "replaceChild", "insertAdjacentElement",
                                 "innerHTML", "outerHTML", "insertAdjacentHTML", "write", "setHTMLUnsafe",
                                 "setAttribute", "setAttributeNS", "setAttributeNode", "setNamedItem",
                                 "relList", "x-dns-prefetch-control"])
def test_the_page_guard_holds_every_way_a_hint_to_another_host_gets_in(way):
    """Each way a script can put a dns-prefetch or a preconnect into a page is covered; the guard
    itself runs in a real browser (scripts/steel_live_check.py, «no hint to another host»)."""
    assert way in browser_gate_js.PAGE_GUARD_JS and "dns-prefetch|preconnect" in browser_gate_js.PAGE_GUARD_JS


def test_what_a_click_made_is_told_only_for_a_while_after_it(monkeypatch):
    gate = _gate()
    gate.acted("click")
    monkeypatch.setattr(G.time, "monotonic", lambda: gate.acted_at + G.ACTED_S + 1)
    assert gate.decide("POST", URL_A, "XHR", request="r1") == G.BLOCK and gate.asked is None


def test_a_gate_whose_connection_drops_stops_the_fill_and_our_own_stop_does_not():
    """Once our connection drops the browser asks no one about any request: the fill stops."""
    stops = []
    for drop in (True, False):
        client, gate = FakeCDP(), _gate()
        gate.on_breach = stops.append

        async def flow():
            await G.install(client, gate)
            if drop:
                client.cut()
            else:
                await client.stop()
            for _ in range(5):
                await asyncio.sleep(0)
        asyncio.run(flow())
        assert gate.breach == (G.CUT if drop else None)
    assert stops == [G.CUT]


def test_the_gate_watches_the_reader_cdp_use_has():
    from cdp_use.client import CDPClient
    assert CDPClient("ws://127.0.0.1:9/x")._message_handler_task is None



@pytest.mark.parametrize("method, url, kind, body", [
    ("GET", "https://forms.example.com/api/check?name=Nabeel+Alsultan", "Fetch", ""),
    ("GET", "https://www.example.com/p.gif?e=n%40example.com", "Image", ""),
    ("POST", "https://forms.example.com/autosave", "XHR", "email=n@example.com"),
    ("GET", "https://forms.example.com/api/city?c=Amman", "XHR", "")])
def test_once_she_typed_a_request_to_her_site_with_her_value_is_held_whatever_made_it(method, url, kind, body):
    for asks in (True, False):
        gate = _gate()
        gate.asks = asks
        gate.acted("type", "Nabeel Alsultan", target="t1", node=7)
        gate.acted("select", "Amman", target="t1", node=8)  # a choice in a list is a value of hers too
        gate.last = None                                    # nothing she clicked: the page's own script
        verdict = gate.decide(method, url, kind, body=body, session="s1", request="r1")
        # Held for his yes on a site she may send on; on a site she only fills, never let go.
        assert verdict == (G.HOLD if asks else G.BLOCK) and gate.breach is None


def test_before_she_typed_or_without_her_value_the_sites_reads_go():
    gate = _gate()
    assert gate.decide("GET", "https://forms.example.com/api/check?name=Nabeel+Alsultan", "Fetch") == G.GO
    gate.acted("type", "Nabeel Alsultan")
    gate.last = None
    assert gate.decide("GET", "https://forms.example.com/api/check?q=1", "Fetch") == G.GO



@pytest.mark.parametrize("kind", ["Image", "Ping", "Media", "Font", "Script", "Stylesheet", "Other", "EventSource"])
def test_his_yes_lets_through_a_page_or_a_scripts_request_only(kind):
    gate = _gate()
    gate.approve("s1", "f1")
    # An image or a beacon the click made first never takes his yes...
    assert gate.decide("POST", URL_A + "/pixel", kind, session="s1", frame="f1") == G.BLOCK
    assert gate.sent == [] and gate.armed is not None
    # ...the form's own send does.
    assert gate.decide("POST", URL_A, "Document", session="s1", frame="f1") == G.GO and gate.sent == [("POST", URL_A)]


def test_his_yes_on_a_request_he_was_asked_about_lets_that_request_go_only():
    gate = _gate()
    gate.approve("s1", "f1", ("POST", URL_A + "#top"))
    assert gate.decide("POST", URL_A + "/other", "Document", session="s1", frame="f1") == G.BLOCK
    assert gate.decide("PUT", URL_A, "XHR", session="s1", frame="f1") == G.BLOCK
    assert gate.decide("POST", URL_A, "XHR", session="s1", frame="f1") == G.GO
    assert gate.sent == [("POST", URL_A)] and gate.armed is None


# ── A site's backend he trusts (`browser_sites.trusted`): its own for sends, asked once ──

STORE = "https://firestore.googleapis.com/google.firestore.v1.Firestore"


def _backed(typed=("Nabeel Alsultan", "n@example.com")):
    gate = G.Gate("forms.example.com", trusted=["firestore.googleapis.com"])
    for value in typed:
        gate.watch(value)
    gate.last = None
    return gate


@pytest.mark.parametrize("method, url, kind", [
    ("GET", STORE + "/documents/products?pageSize=50", "Fetch"),
    ("POST", STORE + "/Listen/channel?VER=8&RID=1&CVER=22", "XHR"),
    ("GET", STORE + "/Listen/channel?RID=rpc&TYPE=xmlhttp", "XHR")])
def test_a_trusted_backends_reads_and_streams_go_before_and_after_a_click(method, url, kind):
    gate = _backed()
    assert gate.decide(method, url, kind) == G.GO
    gate.acted("type", "Nabeel Alsultan")
    gate.acted("click", target="t1", node=7)
    assert gate.decide(method, url, kind, request="r1") == G.GO
    assert gate.breach is None and gate.asked is None and gate.blocked == []


def test_a_send_to_a_trusted_backend_with_his_value_waits_for_his_yes_and_goes_once():
    held = []
    gate = _backed()
    gate.on_hold = held.append
    gate.acted("type", "Nabeel Alsultan", target="t1", node=7)
    gate.last = None
    write = STORE + "/Write/channel?VER=8&RID=2"
    assert gate.decide("POST", write, "XHR", body="name=Nabeel+Alsultan", session="s1", request="r1") == G.HOLD
    assert held and held[0]["url"] == write and gate.breach is None
    gate.asked = None
    gate.approve("s1", "f1")
    assert gate.decide("POST", write, "XHR", body="name=Nabeel+Alsultan", session="s1", frame="f1") == G.GO
    assert gate.sent == [("POST", write)]
    # His yes was for one send: the next with his value is held again, never let through.
    assert gate.decide("POST", write, "XHR", body="name=Nabeel+Alsultan", session="s1", frame="f1",
                       request="r3") == G.HOLD


def test_on_a_fill_only_site_a_trusted_backend_never_gets_his_value():
    gate = _backed()
    gate.asks = False
    gate.acted("type", "Nabeel Alsultan")
    gate.last = None
    assert gate.decide("POST", STORE + "/Write/channel", "XHR", body="Nabeel Alsultan") == G.BLOCK
    assert gate.breach is None


def test_trust_is_for_that_exact_host_only_and_another_keeps_todays_rules():
    gate = _backed()
    for host in ("evil.googleapis.com", "firestore.googleapis.com.evil.net", "googleapis.com"):
        assert gate.decide("POST", f"https://{host}/x", "XHR") == G.BLOCK
    assert gate.decide("GET", "https://evil.googleapis.com/p.gif?n=Nabeel+Alsultan", "Image") == G.STOP
    assert gate.breach == G.LEAK


def test_without_trust_the_backend_is_blocked_its_value_stops_the_fill_and_websockets_stay_blocked():
    gate = _gate()
    assert gate.decide("POST", STORE + "/Listen/channel", "XHR") == G.BLOCK
    assert gate.decide("GET", STORE + "/documents/products", "Fetch") == G.BLOCK
    assert gate.decide("GET", "https://www.google-analytics.com/g.js", "Script") == G.GO
    assert gate.decide("POST", "https://www.google-analytics.com/collect", "Ping") == G.BLOCK
    # What it would ask him to trust: the scripts' calls only, each host once.
    assert gate.backends() == ["firestore.googleapis.com"]
    assert gate.decide("POST", STORE + "/Write/channel", "XHR", body="Nabeel Alsultan") == G.STOP
    # A host a value of his was stopped on is never asked about.
    assert gate.breach == G.LEAK and gate.backends() == []
    assert G._SOCKETS["urls"] == ["ws://*", "wss://*"]


def test_a_page_he_took_over_sends_to_the_trusted_backend_too():
    gate = _backed()
    gate.his = True
    gate.acted("type", "Nabeel Alsultan")
    assert gate.decide("POST", STORE + "/Write/channel", "XHR", body="Nabeel Alsultan") == G.GO


# ── A form in pages: a page's Next goes with its own sends, only the final send asks ──

def _stepped(session="s1"):
    gate = _gate()
    gate.acted("type", "Nabeel Alsultan")
    gate.step(session, [{"field": "Name", "value": "Nabeel Alsultan"}])
    gate.acted("click", target="t1", node=7)
    return gate


def test_a_pages_next_lets_its_own_sends_go_from_its_tab_a_few_and_nothing_held():
    gate = _stepped()
    sent = [gate.decide("POST", f"{URL_A}/step2", kind, body="name=Nabeel+Alsultan", session="s1")
            for kind in ("Document", "XHR", "Fetch")]
    assert sent == [G.GO] * G.STEP_SENDS and gate.asked is None
    # Past its few sends nothing more goes, a read still does, and nothing is held for him.
    assert gate.decide("POST", f"{URL_A}/step3", "Fetch", session="s1") == G.BLOCK
    assert gate.decide("GET", f"{URL_A}/next?name=Nabeel+Alsultan", "Document", session="s1") == G.GO
    assert gate.asked is None
    # From another tab it is no step: held for him as before.
    assert _stepped().decide("POST", f"{URL_A}/step2", "Document", session="s2", request="r1") == G.HOLD


def test_a_step_never_lets_a_value_go_to_another_site():
    gate = _stepped()
    assert gate.decide("POST", "https://evil.example.org/c", "XHR", body="name=Nabeel+Alsultan",
                       session="s1") == G.STOP


def test_a_steps_moment_ends_with_the_next_action_his_yes_or_its_time(monkeypatch):
    gate = _stepped()
    gate.end_step()
    assert gate.decide("POST", f"{URL_A}/send", "Document", session="s1", request="r1") == G.HOLD
    gate = _stepped()
    gate.acted("type", "n@example.com")
    assert gate.stepping is None
    gate = _stepped()
    gate.approve("s1", "f1")
    assert gate.stepping is None
    gate = _stepped()
    at = G.time.monotonic()
    monkeypatch.setattr(G.time, "monotonic", lambda: at + G.ACTED_S + 1)
    assert gate.decide("POST", f"{URL_A}/send", "Document", session="s1") == G.BLOCK


def test_steps_are_for_a_site_he_lets_her_send_on_and_a_few_pages_only():
    gate = _gate()
    assert gate.can_step()
    gate.asks = False
    assert not gate.can_step()
    gate = _gate()
    for _ in range(G.MAX_PAGES):
        gate.step("s1", [])
    assert not gate.can_step()

# ── New windows to another site: the gate never sees their first request (12 Nov 2026) ──

def test_a_new_tab_to_another_site_during_a_fill_is_closed_not_run():
    """A new top-level target to another host is closed, never covered and never let run: its
    first request would commit before the gate's Fetch is on it."""
    client = FakeCDP()
    gate = _gate()

    async def flow():
        await G.install(client, gate)
        await client.fire("Target.attachedToTarget", {"sessionId": "s2",
            "targetInfo": {"targetId": "t2", "type": "page", "url": f"{OTHER}/x"},
            "waitingForDebugger": True})
    asyncio.run(flow())
    assert client.of("Target.closeTarget") == [{"targetId": "t2"}]
    names = [(n, sid) for n, _, sid in client.sent]
    assert ("Fetch.enable", "s2") not in names and ("Runtime.runIfWaitingForDebugger", "s2") not in names
    assert "t2" not in gate.sessions and ("NEWTAB", f"{OTHER}/x") in gate.blocked


def test_the_browser_itself_is_asked_about_another_sites_page_and_never_judges_the_sites_own():
    """The site's page is judged once, by the gate on its tab: judged here too it would use up his yes."""
    client = FakeCDP()
    gate = _gate()

    async def flow():
        await G.install(client, gate)
        gate.approve("s1", "f1")
        for rid, method, url in (("r1", "POST", URL_A), ("r2", "GET", f"{OTHER}/x"), ("r3", "GET", f"{OTHER}/?n=Alsultan")):
            await client.fire("Fetch.requestPaused", {"requestId": rid, "resourceType": "Document", "frameId": "f1",
                                                      "request": {"method": method, "url": url}})
    asyncio.run(flow())
    assert ("Fetch.enable", {"patterns": G._ANY_PAGE}, None) in client.sent
    assert client.of("Fetch.continueRequest") == [{"requestId": "r1"}] and gate.armed == ("s1", "f1")
    assert [p["requestId"] for p in client.of("Fetch.failRequest")] == ["r2", "r3"] and gate.breach == G.LEAK


def test_a_browser_that_cannot_be_asked_as_a_whole_still_gets_the_gate_and_a_search_never_asks_it():
    def refuse(params, session_id):
        if session_id is None:
            raise RuntimeError("Fetch.enable wasn't found")
        return {}
    client = FakeCDP({"Fetch.enable": refuse})
    asyncio.run(G.install(client, _gate()))
    assert [sid for name, _, sid in client.sent if name == "Fetch.enable"] == [None, "s1"]
    client, gate = FakeCDP(), _gate(typed=())
    gate.browsing = True
    asyncio.run(G.install(client, gate))
    assert [sid for name, _, sid in client.sent if name == "Fetch.enable"] == ["s1"]


def test_a_search_covers_a_new_tab_to_another_site_as_it_did():
    """A search holds nothing of his: a site's own link in a new tab is judged by the gate, not closed."""
    client = FakeCDP()
    gate = _gate(typed=())
    gate.browsing = True

    async def flow():
        await G.install(client, gate)
        await client.fire("Target.attachedToTarget", {"sessionId": "s2",
            "targetInfo": {"targetId": "t2", "type": "page", "url": f"{OTHER}/x"},
            "waitingForDebugger": True})
    asyncio.run(flow())
    assert client.of("Target.closeTarget") == []
    assert ("Fetch.enable", "s2") in [(n, sid) for n, _, sid in client.sent]


def test_a_new_tab_to_another_site_that_cannot_be_closed_stops_the_fill():
    def refuse(params, session_id):
        raise RuntimeError("no answer")
    client = FakeCDP({"Target.closeTarget": refuse, "Target.getTargets": {"targetInfos": [
        {"targetId": "t1", "type": "page"}, {"targetId": "t2", "type": "page"}]}})
    gate = _gate()

    async def flow():
        await G.install(client, gate)
        await client.fire("Target.attachedToTarget", {"sessionId": "s2",
            "targetInfo": {"targetId": "t2", "type": "page", "url": f"{OTHER}/x"}, "waitingForDebugger": True})
    asyncio.run(flow())
    assert (gate.breach, gate.breach_host) == ("uncovered", "cdn.other.net")


def test_a_new_tab_to_the_same_site_is_covered_not_closed():
    client = FakeCDP()
    gate = _gate()

    async def flow():
        await G.install(client, gate)
        await client.fire("Target.attachedToTarget", {"sessionId": "s2",
            "targetInfo": {"targetId": "t2", "type": "page", "url": URL_A},
            "waitingForDebugger": True})
    asyncio.run(flow())
    assert client.of("Target.closeTarget") == []
    names = [(n, sid) for n, _, sid in client.sent]
    assert ("Fetch.enable", "s2") in names and ("Runtime.runIfWaitingForDebugger", "s2") in names
    assert gate.sessions.get("t2") == "s2"


# ── Once she has written, what still loads from another site ──

@pytest.mark.parametrize("kind", ["Script", "Stylesheet", "Font", "Image", "Media"])
def test_after_she_writes_a_foreign_load_is_blocked_not_let_through(kind):
    gate = _gate()
    gate.wrote = True
    assert gate.decide("GET", f"{OTHER}/asset", kind) == G.BLOCK
    assert gate.breach is None


@pytest.mark.parametrize("url", [
    f"{OTHER}/p.gif?d={'Nabeel Alsultan'[::-1]}",   # reversed: _carries never reads it
    f"{OTHER}/p.gif?a=Nab&b=eel&c=Alsu&d=ltan",     # split into pieces too short to match
    f"{OTHER}/p.gif?d=q1w2e3r4t5y6u7"])             # keyed bytes _readings cannot turn back
def test_a_disguised_value_to_a_foreign_load_is_blocked_after_she_writes(url):
    """A value hidden past what `_carries` reads is not caught as a leak (no STOP), but once she
    has written it is blocked anyway: nothing leaves for another site."""
    gate = _gate()
    gate.wrote = True
    assert gate.decide("GET", url, "Image") == G.BLOCK and gate.breach is None


@pytest.mark.parametrize("kind, url, verdict", [
    ("Script", "https://js.other.net/picker.js", G.GO), ("Stylesheet", f"{OTHER}/2.css", G.GO), ("Font", f"{OTHER}/f.woff2", G.GO),
    ("Image", f"{OTHER}/p.gif", G.BLOCK), ("Media", f"{OTHER}/v.mp4", G.BLOCK), ("XHR", f"{OTHER}/q", G.BLOCK),
    ("Other", f"{OTHER}/q", G.BLOCK), ("Script", "https://new.example.org/a.js", G.BLOCK),
    ("Script", f"{OTHER}/a.js?n=Nabeel+Alsultan", G.STOP), ("Font", f"{OTHER}/f?h={'n@example.com'.encode().hex()}", G.STOP)])
def test_after_she_writes_only_what_builds_a_form_loads_and_only_from_a_site_already_loaded_from(kind, url, verdict):
    gate = _gate()
    assert gate.decide("GET", f"{OTHER}/logo.png", "Image") == G.GO
    gate.acted("type", "Nabeel Alsultan")
    assert gate.decide("GET", url, kind) == verdict
    assert gate.decide("POST", f"{OTHER}/a.js", "Script") == G.BLOCK


def test_a_site_only_tried_or_met_after_she_writes_is_never_one_already_loaded_from():
    gate = _gate()
    assert gate.decide("GET", f"{OTHER}/q", "XHR") == G.BLOCK
    gate.wrote = True
    for _ in range(2):
        assert gate.decide("GET", f"{OTHER}/a.js", "Script") == G.BLOCK


def test_before_she_writes_a_foreign_load_still_goes():
    assert _gate().decide("GET", f"{OTHER}/asset.png", "Image") == G.GO


def test_a_click_that_changes_a_value_counts_as_writing():
    gate = _gate()
    assert gate.wrote is False
    gate.acted("click", target="t1", node=3, changed=True)
    assert gate.wrote is True


def test_writing_stays_on_through_the_whole_fill():
    gate = _gate()
    gate.acted("type", "hello there", target="t1", node=1)
    gate.acted("click", target="t1", node=2)   # a later plain click never turns it off
    assert gate.wrote is True
    assert gate.decide("GET", f"{OTHER}/x.png", "Image") == G.BLOCK


# ── Once she has written, the page's own refresh of the order's total ──

SHOP = "https://forms.example.com"
_ADDRESS = "billing_first_name=Nabeel+Alsultan&billing_email=n%40example.com"


@pytest.mark.parametrize("url", [
    f"{SHOP}/?wc-ajax=update_order_review",
    f"{SHOP}/checkout/?wc-ajax=update_order_review",
    f"{SHOP}/wp-json/wc/store/v1/cart/update-customer",
    f"{SHOP}/wp-json/wc/store/v1/cart/select-shipping-rate/",
    f"{SHOP}/?rest_route=/wc/store/v1/cart/update-customer"])
@pytest.mark.parametrize("kind", ["XHR", "Fetch"])
def test_after_she_writes_the_pages_refresh_of_its_total_goes_with_her_address_in_it(url, kind):
    gate = _gate()
    gate.acted("type", "Nabeel Alsultan")
    gate.acted("click", target="t1", node=4)   # a shipping choice clicked right before it
    assert gate.decide("POST", url, kind, body=_ADDRESS, session="s1", request="r1") == G.GO
    assert gate.asked is None and gate.blocked == [] and gate.breach is None


def test_a_refresh_of_the_total_never_takes_his_yes():
    gate = _gate()
    gate.acted("type", "Nabeel Alsultan")
    gate.approve("s1", "f1")
    assert gate.decide("POST", f"{SHOP}/?wc-ajax=update_order_review", "XHR", body=_ADDRESS,
                       session="s1", frame="f1") == G.GO
    assert gate.armed == ("s1", "f1") and gate.sent == []
    assert gate.decide("POST", f"{SHOP}/?wc-ajax=checkout", "XHR", body=_ADDRESS, session="s1", frame="f1") == G.GO
    assert gate.sent == [("POST", f"{SHOP}/?wc-ajax=checkout")]


def test_before_she_writes_a_refresh_of_the_total_is_judged_as_before():
    gate = _gate()
    assert gate.decide("POST", f"{SHOP}/?wc-ajax=update_order_review", "XHR", body="x=1") == G.BLOCK


@pytest.mark.parametrize("url", [
    f"{SHOP}/?wc-ajax=checkout",                                   # places the order
    f"{SHOP}/?wc-ajax=update_order_review&wc-ajax=checkout",       # two names: never one
    f"{SHOP}/wp-json/wc/store/v1/cart/update-customer?wc-ajax=checkout",
    f"{SHOP}/?rest_route=/wc/store/v1/checkout",
    f"{SHOP}/wp-json/wc/store/v1/checkout",
    f"{SHOP}/wp-json/wc/store/v1/cart/update-customer?rest_route=/wc/store/v1/checkout",
    f"{SHOP}/booking/?wc-ajax=book", f"{SHOP}/?wc-ajax=pay", f"{SHOP}/my-account/?wc-ajax=login",
    f"{SHOP}/my-account/?wc-ajax=register", f"{SHOP}/?wc-ajax=update_order_review_x",
    f"{SHOP}/wc/store/v1/cart/update-customer-and-pay"])
def test_a_request_that_orders_books_pays_signs_in_or_makes_an_account_is_held_as_before(url):
    gate = _gate()
    gate.acted("type", "Nabeel Alsultan")
    assert gate.decide("POST", url, "XHR", body=_ADDRESS, session="s1", request="r1") == G.HOLD


def test_his_values_in_the_address_of_a_refresh_are_held_as_before():
    gate = _gate()
    gate.acted("type", "Nabeel Alsultan")
    url = f"{SHOP}/?wc-ajax=update_order_review&{_ADDRESS}"
    assert gate.decide("POST", url, "XHR", session="s1", request="r1") == G.HOLD


@pytest.mark.parametrize("kind", ["Image", "Document", "Other", "Ping"])
def test_a_refresh_of_the_total_is_a_scripts_post_only(kind):
    gate = _gate()
    gate.acted("type", "Nabeel Alsultan")
    url = f"{SHOP}/?wc-ajax=update_order_review"
    assert gate.decide("POST", url, kind, body=_ADDRESS) == G.BLOCK
    assert gate.decide("PUT", url, "XHR", body=_ADDRESS) == G.BLOCK


def test_a_refresh_of_the_total_to_another_site_or_a_trusted_backend_is_not_let_through():
    gate = G.Gate("forms.example.com", trusted=["api.shopdata.io"])
    gate.watch("Nabeel Alsultan")
    gate.acted("type", "Nabeel Alsultan")
    other = "https://new.other.net/?wc-ajax=update_order_review"
    assert gate.decide("POST", other, "XHR", body="x=1") == G.BLOCK
    backend = "https://api.shopdata.io/?wc-ajax=update_order_review"
    assert gate.decide("POST", backend, "XHR", body=_ADDRESS, session="s1", request="r1") == G.HOLD
    assert gate.decide("POST", other, "XHR", body=_ADDRESS) == G.STOP and gate.breach == G.LEAK


# ── What he may be asked to trust when a fill fails ──

@pytest.mark.parametrize("kind", ["Script", "Stylesheet", "Font"])
def test_a_load_of_a_form_blocked_from_a_new_site_after_she_writes_is_one_to_ask_about(kind):
    gate = _gate()
    gate.acted("type", "Nabeel Alsultan")
    assert gate.decide("GET", "https://new.example.org/a", kind) == G.BLOCK
    assert gate.to_trust() == ["new.example.org"] and gate.backends() == [] and gate.breach is None


def test_an_image_a_load_before_she_writes_or_a_value_in_its_address_is_never_one_to_ask_about():
    gate = _gate()
    assert gate.decide("GET", "https://early.example.org/a.js", "Script") == G.GO
    gate.acted("type", "Nabeel Alsultan")
    assert gate.decide("GET", "https://pics.example.org/p.gif", "Image") == G.BLOCK
    assert gate.decide("GET", "https://pics.example.org/v.mp4", "Media") == G.BLOCK
    assert gate.decide("POST", "https://pics.example.org/a.js", "Script") == G.BLOCK
    assert gate.to_trust() == []
    assert gate.decide("GET", "https://new.example.org/a.js?n=Nabeel+Alsultan", "Script") == G.STOP
    assert gate.to_trust() == []


def test_a_host_he_trusts_loads_after_she_writes_and_a_backend_he_trusts_still_works():
    gate = G.Gate("forms.example.com", trusted=["new.example.org", "firestore.googleapis.com"])
    gate.watch("Nabeel Alsultan")
    gate.acted("type", "Nabeel Alsultan")
    assert gate.decide("GET", "https://new.example.org/a.js", "Script") == G.GO
    assert gate.decide("GET", "https://firestore.googleapis.com/v1/docs", "XHR") == G.GO
    assert gate.decide("POST", "https://firestore.googleapis.com/Listen", "XHR", body="x=1") == G.GO
    assert gate.to_trust() == []
