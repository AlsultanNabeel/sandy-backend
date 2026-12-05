"""The fallback is a different provider: with no Azure configured the primary already is
OpenAI direct, and calling it again is the same failure twice, billed twice."""

import pytest


def _primary_fails(monkeypatch):
    from app.brain import model

    def _down(*a, **k):
        raise RuntimeError("model down")
    monkeypatch.setattr(model, "_primary", _down)
    direct = []
    monkeypatch.setattr(model, "_openai_direct",
                        lambda *a, **k: direct.append(1) or None)
    return model, direct


def test_without_azure_the_same_provider_is_not_asked_twice(monkeypatch):
    from app.integrations import openai_client

    model, direct = _primary_fails(monkeypatch)
    monkeypatch.setattr(openai_client, "azure_is_primary", lambda: False)
    assert model.complete([{"role": "user", "content": "مرحبا"}], []) is None
    assert direct == []


def test_with_azure_primary_openai_direct_is_still_the_fallback(monkeypatch):
    from app.integrations import openai_client

    model, direct = _primary_fails(monkeypatch)
    monkeypatch.setattr(openai_client, "azure_is_primary", lambda: True)
    model.complete([{"role": "user", "content": "مرحبا"}], [])
    assert direct == [1]


# Every call outside a turn's loop (a title, the STM summary, a category, an image's answer, a
# time read, `background.call`) used to ask the primary alone: one failure, no title, no tags.
def _background_chain(monkeypatch, *, fallback=None, direct=None):
    from types import SimpleNamespace as NS

    from app.brain import model
    from app.integrations import openai_client

    asked = []

    def down(**kw):
        asked.append("primary")
        raise RuntimeError("429 exceeded token rate limit")
    monkeypatch.setattr(openai_client, "chat_fn", lambda: down)
    monkeypatch.setattr(openai_client, "azure_is_primary", lambda: True)

    def step(name, text):
        def call(*a, **k):
            asked.append(name)
            if text is None:
                raise RuntimeError(f"{name} down")
            return NS(choices=[NS(message=NS(content=text))])
        return call
    monkeypatch.setattr(model, "_azure_fallback", step("fallback", fallback))
    monkeypatch.setattr(model, "_openai_direct", step("direct", direct))
    return asked


def test_a_call_outside_a_turn_falls_back_as_the_chat_does(monkeypatch):
    from app.brain import background

    asked = _background_chain(monkeypatch, fallback="عنوان")
    out = background.call("title", [{"role": "user", "content": "x"}], priority=background.BACKGROUND)
    assert out.choices[0].message.content == "عنوان" and asked == ["primary", "fallback"]


def test_then_openai_direct_and_the_primarys_failure_when_none_answered(monkeypatch):
    from app.brain import background

    asked = _background_chain(monkeypatch, direct="ok")
    out = background.call("categorize", [], priority=background.BACKGROUND)
    assert out.choices[0].message.content == "ok" and asked == ["primary", "fallback", "direct"]
    _background_chain(monkeypatch)
    with pytest.raises(RuntimeError, match="429"):
        background.call("categorize", [], priority=background.BACKGROUND)


def test_outside_a_turn_without_azure_the_same_provider_is_not_asked_twice(monkeypatch):
    from app.brain import background
    from app.integrations import openai_client

    asked = _background_chain(monkeypatch, direct="ok")
    monkeypatch.setattr(openai_client, "azure_is_primary", lambda: False)
    with pytest.raises(RuntimeError):
        background.call("title", [], priority=background.BACKGROUND)
    assert asked == ["primary"]


def test_a_deadline_bounds_every_provider_and_none_starts_past_it(monkeypatch):
    import time

    from app.brain import model
    from app.integrations import openai_client

    waits = []

    def down(*a, **k):
        waits.append(k.get("timeout"))
        raise RuntimeError("down")
    monkeypatch.setattr(openai_client, "azure_is_primary", lambda: True)
    monkeypatch.setattr(model, "_primary", down)
    monkeypatch.setattr(model, "_azure_fallback", down)
    monkeypatch.setattr(model, "_openai_direct", down)
    assert model.complete([], [], deadline=time.monotonic() + 10) is None
    assert len(waits) == 3 and all(w is not None and w <= 10 for w in waits)
    waits.clear()
    assert model.complete([], [], deadline=time.monotonic() - 1) is None
    assert waits == []
