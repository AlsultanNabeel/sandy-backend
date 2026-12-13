"""The weather and radio-search caches stay bounded: expired entries go on write, and
there is a size cap, whatever cities or station names are asked for."""
import app.features.radio_store as radio_store
import app.features.weather as weather


def test_weather_cache_drops_expired_and_stays_capped(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(weather.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(weather, "_cache", {})
    monkeypatch.setattr(weather, "_get_weather_uncached", lambda city: {"city": city})
    weather.get_weather("old")
    clock[0] += 601
    weather.get_weather("new")
    assert set(weather._cache) == {"new"}
    for i in range(300):
        weather.get_weather(f"city{i}")
    assert len(weather._cache) == 256


def test_radio_search_cache_drops_expired_and_stays_capped(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(radio_store.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(radio_store, "_searches", {})
    monkeypatch.setattr(radio_store, "directory", lambda path, params=None: [])
    radio_store.search(name="old")
    clock[0] += 3601
    radio_store.search(name="new")
    assert len(radio_store._searches) == 1
    for i in range(300):
        radio_store.search(name=f"station{i}")
    assert len(radio_store._searches) == 256
