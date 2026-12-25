"""A fill's agent in a real Chrome with a scripted model, run in this process and on a machine of its
own (`driver_local.py`): the same questions, the same gate, the same end, and on the machine no key."""
from __future__ import annotations

import asyncio
import json
import re
import time
from types import SimpleNamespace as NS

import pytest
from chrome_local import BINARY, SITE, Chrome
from driver_local import Machines

from app.brain import browser_gate, browser_llm, fill_values
from app.features import browser_agent, browser_store
from app.integrations import browser_cdp, driver_link, driver_page, steel_client

pytestmark = pytest.mark.skipif(BINARY is None, reason="no Chrome on this machine")
FORM = """<!doctype html><html><body><h1>Apply</h1><form method=post action=/apply>
<label for=n>Name</label><input id=n name=name><button id=go type=submit>Send</button></form></body></html>"""


@pytest.fixture(scope="module")
def chrome():
    try:
        browser = Chrome()
    except (OSError, RuntimeError) as exc:
        pytest.skip(f"Chrome did not start: {exc}")
    yield browser
    browser.close()


@pytest.fixture(params=[False, True], ids=["in this process", "on its own machine"])
def machines(request, monkeypatch):
    if not request.param:
        yield None
        return
    found = Machines(monkeypatch)
    yield found
    found.close()


def _step(*actions) -> str:
    return json.dumps({"evaluation_previous_goal": "", "memory": "", "next_goal": "", "thinking": "",
                       "action": list(actions)})


def _index(messages, tag: str) -> int:
    """The element's number as browser-use writes the page to the model."""
    return int(re.findall(rf"\[(\d+)\]<{tag}\b", json.dumps(messages))[-1])


def _run(chrome, monkeypatch, model, mode=browser_store.FILL):
    """`_agent` on the form's page behind a real gate; ``model`` answers each step."""
    chrome.page(FORM)
    monkeypatch.setattr(steel_client, "connect_url", lambda steel_id: chrome.url)
    asks = []

    async def answer(user_id, messages, response_format):
        asks.append(messages)
        return await model(len(asks), messages)
    monkeypatch.setattr(browser_llm, "answer", answer)
    row = {"_id": "j1", "site": SITE, "steel_id": "st1", "goal": "apply", "args": {"details": "name: Nabeel"},
           "mode": mode, "values": json.dumps(fill_values.his_values(["my name is Nabeel"], "Nabeel"))}

    async def go():
        client = await browser_cdp.connect(chrome.url)
        gate, asked = browser_gate.Gate(SITE), {}
        gate.browsing = mode == browser_store.BROWSE
        try:
            mine = (await client.send.Target.createTarget(params={"url": "about:blank"}))["targetId"]
            await chrome._close_others(client, mine)
            await browser_gate.install(client, gate)
            tab = gate.sessions[mine]
            await browser_cdp.goto(client, tab, f"http://{SITE}/form")
            chrome.hits.clear()
            driver_link.begin("j1", "st1")
            began = time.monotonic()
            out = await browser_agent._agent(row, gate, client, tab, "userA", asked)
            typed = await browser_cdp.evaluate(client, tab, "document.querySelector('#n').value")
            return NS(out=out, asked=asked, gate=gate, typed=typed, asks=asks, hits=list(chrome.hits),
                      took=time.monotonic() - began, pages=dict(driver_link._pages))
        finally:
            driver_link.end("j1")
            gate.stop = lambda why, host="": None
            await client.stop()
    return asyncio.run(asyncio.wait_for(go(), 90))


async def _fills(n, messages):
    if n == 1:
        return _step({"input": {"index": _index(messages, "input"), "text": "Nabeel", "clear": True}})
    return _step({"click": {"index": _index(messages, "button")}})


def test_it_writes_his_name_and_stops_before_the_send(chrome, monkeypatch, machines):
    refused = []
    really = driver_page.refused
    monkeypatch.setattr(driver_page, "refused", lambda raw: (said := really(raw)) and refused.append(raw) or said)
    seen = _run(chrome, monkeypatch, _fills)
    assert seen.out == {"status": browser_store.DONE} and seen.typed == "Nabeel"
    # The question is on the send, and nothing left for the site.
    assert (seen.asked["kind"], seen.asked["label"]) == ("click", "go") and seen.asked["node"]
    assert not [hit for hit in seen.hits if hit[0] == "POST"]
    # The gate was told of the typing before it was done: his value is watched, and the page sealed.
    assert seen.gate.wrote and "Nabeel" in seen.gate.typed and seen.gate.breach is None
    # Each step still carries the picture of the page.
    assert all("data:image" in json.dumps(messages) for messages in seen.asks)
    if machines:
        assert len(machines.processes) == 1 and seen.pages == {}
        # Nothing a fill needs is refused it.
        assert refused == []
        # It ends on its own once the fill lets it go, having written none of his words.
        said, _ = machines.processes[0].communicate(timeout=20)
        assert b"Nabeel" not in said


def test_a_search_comes_back_with_what_it_read(chrome, monkeypatch, machines):
    async def model(n, messages):
        if n == 1:
            return _step({"scroll": {"down": True, "pages": 1.0}})
        return _step({"done": {"text": "1. Apply: open", "success": True, "files_to_display": []}})
    seen = _run(chrome, monkeypatch, model, mode=browser_store.BROWSE)
    assert seen.out == {"status": browser_store.DONE, "result": "1. Apply: open"}


def test_a_step_that_hangs_ends_the_run_and_shuts_its_page(chrome, monkeypatch, machines):
    monkeypatch.setattr(browser_agent, "STEP_S", 4)

    async def model(n, messages):
        await asyncio.sleep(60)
    seen = _run(chrome, monkeypatch, model)
    assert seen.out == {"status": browser_store.FAILED, "reason": "step_slow"} and seen.pages == {}
    assert seen.asked == {} and not [hit for hit in seen.hits if hit[0] == "POST"]
