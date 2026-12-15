"""The agent sees the page on every step (`browser_job.SCREEN`): the fill builds browser-use's
agent with a screenshot always in the step's message, scaled to `SCREEN`, and that image reaches
our model as an image part. With browser-use's "auto" a step carried a screenshot only when the
model asked for one, and on harder pages it never did. Checked on browser-use's own message
manager and serializer, so a change in either shows here."""
from __future__ import annotations

import asyncio
import base64
from io import BytesIO
from types import SimpleNamespace as NS

from PIL import Image

from app.features import browser_job
from app.integrations import steel_client


def _built(monkeypatch):
    """The keyword arguments a fill gives browser-use's Agent (no browser runs here)."""
    import browser_use

    from app.brain import browser_gate
    from tests.test_browser_fill import FakeCDP
    built = {}

    class Session:
        def __init__(self, **kw):
            self.event_bus = NS(on=lambda kind, fn: None)

        async def stop(self):
            pass

    class Agent:
        def __init__(self, **kw):
            built.update(kw)

        async def run(self, max_steps):
            return NS(final_result=lambda: "")
    monkeypatch.setattr(browser_use, "Agent", Agent)
    monkeypatch.setattr(browser_use, "BrowserSession", Session)
    monkeypatch.setattr(steel_client.config, "STEEL_API_KEY", "k")
    row = {"_id": "j1", "site": "forms.example.com", "steel_id": "st1", "goal": "apply", "args": {}}
    asyncio.run(browser_job._agent(row, browser_gate.Gate("forms.example.com"), FakeCDP(), "s1", "userA", {}))
    return built


def _png(size):
    out = BytesIO()
    Image.new("RGB", size, "white").save(out, format="PNG")
    return base64.b64encode(out.getvalue()).decode()


def _step_message(use_vision, screen):
    """What the model is sent for a step on a 1920x1080 page, where no action asked for a screenshot."""
    from browser_use.agent.message_manager.service import MessageManager
    from browser_use.browser.views import BrowserStateSummary
    from browser_use.dom.views import SerializedDOMState
    from browser_use.filesystem.file_system import FileSystem
    from browser_use.llm.messages import SystemMessage
    from browser_use.llm.openai.serializer import OpenAIMessageSerializer
    import tempfile

    manager = MessageManager(task="fill the form", system_message=SystemMessage(content="s"),
                             file_system=FileSystem(tempfile.mkdtemp()), llm_screenshot_size=screen)
    state = BrowserStateSummary(dom_state=SerializedDOMState(_root=None, selector_map={}),
                                url="https://forms.example.com/apply", title="Apply", tabs=[],
                                screenshot=_png((1920, 1080)))
    manager.create_state_messages(state, use_vision=use_vision)
    return OpenAIMessageSerializer.serialize_messages(manager.get_messages())[-1]


def _images(message):
    parts = message["content"] if isinstance(message["content"], list) else []
    return [p["image_url"]["url"] for p in parts if p.get("type") == "image_url"]


def test_every_step_carries_a_screenshot_at_the_fills_size(monkeypatch):
    built = _built(monkeypatch)
    assert built["use_vision"] is True and built["llm_screenshot_size"] == browser_job.SCREEN
    [image] = _images(_step_message(built["use_vision"], built["llm_screenshot_size"]))
    data = base64.b64decode(image.split(",", 1)[1])
    assert Image.open(BytesIO(data)).size == browser_job.SCREEN


def test_auto_would_have_sent_none():
    """Why "auto" is not enough: a step no action asked a screenshot for goes without one."""
    assert _images(_step_message("auto", None)) == []


def test_the_image_reaches_our_model_as_it_is(monkeypatch):
    """`SandyLLM` hands the serialized step to `background.call` with its image part whole."""
    from browser_use.llm.messages import ContentPartImageParam, ContentPartTextParam, ImageURL, UserMessage

    from app.brain import background, browser_llm
    seen = []

    def call(what, messages, **kw):
        seen.append(messages)
        return NS(choices=[NS(message=NS(content="ok", tool_calls=None), finish_reason="stop")])
    monkeypatch.setattr(background, "call", call)
    url = "data:image/png;base64," + _png(browser_job.SCREEN)
    step = UserMessage(content=[ContentPartTextParam(text="page"),
                                ContentPartImageParam(image_url=ImageURL(url=url, media_type="image/png"))])
    asyncio.run(browser_llm.SandyLLM(user_id="u").ainvoke([step]))
    assert _images(seen[0][-1]) == [url]
