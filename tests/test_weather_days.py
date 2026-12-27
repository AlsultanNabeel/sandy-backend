"""«كيف الجو بكرا؟» is answered with tomorrow's weather: the report was always today's."""
from __future__ import annotations

import pytest
from brain_fakes import brain_db  # noqa: F401

from app.brain import lang, tools
from app.brain.ctx import TurnCtx
from app.features import weather


def _day(high, low, noon, rain):
    return {"maxtempC": high, "mintempC": low, "astronomy": [{"sunset": "04:40 PM"}],
            "hourly": [{"weatherDesc": [{"value": "Night"}], "chanceofrain": "0"}] * 4
            + [{"weatherDesc": [{"value": noon}], "chanceofrain": rain}] * 4}


WTTR = {"current_condition": [{"temp_C": "20", "FeelsLikeC": "19", "humidity": "40",
                               "weatherDesc": [{"value": "Sunny"}]}],
        "weather": [_day("22", "11", "Sunny", "0"), _day("15", "7", "Rain", "80"),
                    _day("13", "5", "Cloudy", "20")]}


@pytest.fixture()
def wttr(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(weather, "_cache", {})
    fetched = []
    monkeypatch.setattr(weather, "_fetch_weather", lambda url: fetched.append(url) or WTTR)
    return fetched


def _ask(language="ar", **args):
    with lang.using(language):
        return tools.execute("weather", {"city": "Ramallah", **args},
                             TurnCtx(user_id="userA", message="x"))


@pytest.mark.parametrize("language, said", [("ar", "بكرا"), ("en", "tomorrow")])
def test_tomorrow_is_tomorrows_weather(wttr, language, said):
    reply = _ask(language, day=1)["reply"]
    assert said in reply and "Rain" in reply and "15" in reply and "7" in reply and "80" in reply
    assert "Sunny" not in reply and "22" not in reply


def test_the_day_after_and_today_from_one_fetch(wttr):
    assert "Cloudy" in _ask(day=2)["reply"]
    assert "Sunny" in _ask()["reply"] and "Sunny" in _ask(day=0)["reply"]
    assert len(wttr) == 1


@pytest.mark.parametrize("day", [3, -1, "someday", True])
def test_a_day_past_the_forecast_is_refused_not_answered_with_today(wttr, day):
    out = _ask(day=day)
    assert not out["ok"] and "Sunny" not in out["reply"]


def test_the_model_is_told_how_to_ask_for_tomorrow():
    spec = next(t for t in tools.openai_tools() if t["function"]["name"] == "weather")["function"]
    assert spec["parameters"]["properties"]["day"]["type"] == "integer"


@pytest.mark.parametrize("language, words", [("ar", "ما لقيت مدينة اسمها «رامملله»"), ("en", "couldn't find a city called «رامملله»")])
def test_a_city_the_source_does_not_know_is_said_so_and_not_as_a_fault_of_the_source(brain_db, monkeypatch, language, words):  # noqa: F811
    from types import SimpleNamespace as NS
    monkeypatch.setattr(weather, "_cache", {})
    monkeypatch.setattr(weather.http_read, "call", lambda *a, **kw: NS(status_code=404))
    for _ in range(weather._cb.failure_threshold + 1):          # never counted against the source
        out = _ask(language, city="رامملله")
    assert not out["ok"] and words in out["reply"]
