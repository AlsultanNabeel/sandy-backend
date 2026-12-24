"""A click by place (`coordinate_x`, `coordinate_y` on the agent's screenshot) is checked as a click
by index is: the point is taken to the page's own coordinates, the element under it found by the
same hit test the click makes (`DOM.getNodeForLocation`), then the control it belongs to
(`browser_page._CONTROL_JS`), and on that control his values are checked (`_vetted`), a send is held
for his yes (`_sending`), repeats are counted, and the gate is told before the click is made. A
point with nothing under it is refused, and nothing is clicked."""
from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace as NS

from cdp_fake import FakeCDP

from app.features import browser_agent, browser_page
from app.integrations import steel_client

BUTTON = {"tag": "button", "type": "submit", "label": "Send", "name": "", "id": "", "checked": False, "choices": []}
SPAN, CONTROL = 41, 42


def _cdp(sends, field=None, hit=SPAN, scrolled=(0, 300)):
    """The page under a point: ``hit`` the node there (None: nothing), a span inside the control
    `CONTROL`, which ``sends`` (`_SENDS_JS`) and is ``field`` (`_FIELD_JS`)."""
    from app.brain import browser_gate

    def located(params, session):
        if hit is None:
            raise browser_gate._WIRE_ERRORS[0]("No node found at given location")
        return {"backendNodeId": hit, "frameId": "f1"}

    def called(params, session):
        js = params["functionDeclaration"]
        if js == browser_page._CONTROL_JS:
            return {"result": {"objectId": "control"}}
        if js == browser_page._FIELD_JS:
            return {"result": {"value": field or BUTTON}}
        return {"result": {"value": sends}}

    def described(params, session):
        if params.get("objectId") == "control":
            return {"node": {"backendNodeId": CONTROL, "nodeName": "BUTTON", "attributes": ["id", "send-btn"]}}
        return {"node": {"backendNodeId": 8, "nodeName": "INPUT", "attributes": ["name", "email"]}}
    return FakeCDP({"Page.getLayoutMetrics": {"cssLayoutViewport": {"pageX": scrolled[0], "pageY": scrolled[1]}},
                    "DOM.getNodeForLocation": located,
                    "DOM.resolveNode": lambda params, session: {"object": {"objectId": f"o{params['backendNodeId']}"}},
                    "Runtime.callFunctionOn": called, "DOM.describeNode": described,
                    "Runtime.evaluate": {"result": {"objectId": "o8"}}})


def _tools(monkeypatch, client, said=(), name=""):
    """The agent's tools and event handlers as a fill builds them, with what browser-use itself
    would do recorded."""
    import browser_use
    from browser_use.tools.service import Tools

    from app.brain import browser_gate, fill_values
    built, done, handlers = {}, [], {}

    class Session:
        def __init__(self, **kw):
            self.event_bus = NS(on=lambda kind, fn: handlers.__setitem__(kind, fn))

        async def stop(self):
            pass

    class Agent:
        def __init__(self, **kw):
            built.update(kw)

        async def run(self, max_steps):
            return NS(final_result=lambda: "")

    async def act(self, action, browser_session, *a, **kw):
        done.append(action.model_dump(exclude_unset=True))
        return "done by browser-use"
    monkeypatch.setattr(browser_use, "Agent", Agent)
    monkeypatch.setattr(browser_use, "BrowserSession", Session)
    monkeypatch.setattr(Tools, "act", act)
    monkeypatch.setattr(steel_client.config, "STEEL_API_KEY", "k")
    gate = browser_gate.Gate("forms.example.com")
    gate.sessions["t1"] = "s1"
    asked = {}
    row = {"_id": "j1", "site": "forms.example.com", "steel_id": "st1", "goal": "apply", "args": {},
           "values": json.dumps(fill_values.his_values(list(said), name), ensure_ascii=False)}
    asyncio.run(browser_agent._agent(row, gate, client, "s1", "userA", asked))
    # The screenshot is `SCREEN`; the window behind it is Steel's 1920x1080.
    page = NS(agent_focus_target_id="t1", llm_screenshot_size=browser_agent.SCREEN,
              _original_viewport_size=(1920, 1080))

    async def element(index):
        return NS(target_id="t1", backend_node_id=7, attributes={"name": "field"}, tag_name="input")
    page.get_element_by_index = element

    def run(**action):
        return asyncio.run(built["tools"].act(NS(model_dump=lambda exclude_unset: action), page))
    return NS(run=run, asked=asked, done=done, gate=gate, handlers=handlers, built=built, row=row)


def test_the_fills_tools_offer_a_click_by_place(monkeypatch):
    """browser-use offers a click by place only to models it names: the fill turns it on."""
    t = _tools(monkeypatch, _cdp(sends=""))
    tools = t.built["tools"]
    fields = tools.registry.registry.actions["click"].param_model.model_fields
    assert {"index", "coordinate_x", "coordinate_y"} <= set(fields)


def test_a_point_on_a_send_is_not_clicked_and_he_is_asked_about_its_control(monkeypatch):
    client = _cdp(sends="send")
    t = _tools(monkeypatch, client)
    result = t.run(click={"coordinate_x": 640, "coordinate_y": 360})
    assert result.is_done and t.done == []
    # The control the span belongs to, what his yes clicks again (`_act`).
    assert t.asked == {"kind": "click", "target": "t1", "node": CONTROL, "label": "send-btn"}
    # The screenshot's point taken to the window, then to the page as it is scrolled.
    [where] = [p for name, p, _ in client.sent if name == "DOM.getNodeForLocation"]
    assert (where["x"], where["y"]) == (960, 540 + 300)


def test_a_point_on_a_choice_he_never_gave_is_refused(monkeypatch):
    medium = {"tag": "input", "type": "radio", "label": "Medium", "name": "size", "id": "", "checked": False,
              "choices": ["Small", "Medium", "Large"]}
    t = _tools(monkeypatch, _cdp(sends="", field=medium), said=["fill it, name Nabeel, size large"], name="Nabeel")
    result = t.run(click={"coordinate_x": 100, "coordinate_y": 200})
    assert t.done == [] and "never gave" in result.extracted_content and t.gate.refused[0]["field"] == "Medium"


def test_a_point_that_does_not_send_is_clicked_and_the_gate_knows_its_control(monkeypatch):
    from browser_use.browser.events import ClickCoordinateEvent
    t = _tools(monkeypatch, _cdp(sends=""))
    action = {"click": {"coordinate_x": 100, "coordinate_y": 200}}
    assert t.run(**action) == "done by browser-use" and t.done == [action] and t.asked == {}
    # browser-use then clicks the point with no element: the gate is told the control under it.
    t.handlers[ClickCoordinateEvent](NS(coordinate_x=150, coordinate_y=300))
    assert t.gate.last == "click" and t.gate.action == {"kind": "click", "target": "t1", "node": CONTROL}


def test_a_point_with_nothing_under_it_is_refused(monkeypatch):
    t = _tools(monkeypatch, _cdp(sends="send", hit=None))
    result = t.run(click={"coordinate_x": 5000, "coordinate_y": 5000})
    assert result.error and "Nothing to click" in result.error and t.done == [] and t.asked == {}


def test_the_same_control_by_place_counts_as_a_repeat(monkeypatch):
    t = _tools(monkeypatch, _cdp(sends=""))
    first = [t.run(click={"coordinate_x": 100, "coordinate_y": 200 + n}) for n in range(browser_agent.REPEAT_REFUSED)]
    assert first[-1].extracted_content == browser_agent.REPEAT_RESULT["extracted_content"]
    assert len(t.done) == browser_agent.REPEAT_REFUSED - 1
