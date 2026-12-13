"""A voice call uses the worker's one genai client, not a new one each call."""
import inspect
import threading

import pytest

pytest.importorskip("google.genai")

from app.api.voice_ws import session  # noqa: E402


def test_one_client_a_worker_shared_across_threads(monkeypatch):
    from google import genai

    built = []

    class _Client:
        def __init__(self, api_key):
            built.append(api_key)

    monkeypatch.setattr(genai, "Client", _Client)
    monkeypatch.setattr(session, "_live_client_kept", (None, None, None))
    got = []
    threads = [threading.Thread(target=lambda: got.append(session._live_client("k")))
               for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert built == ["k"]
    assert len({id(c) for c in got}) == 1
    # A changed key is a new client.
    assert session._live_client("k2") is not got[0]
    assert built == ["k", "k2"]


def test_the_call_takes_the_shared_client():
    src = inspect.getsource(session._live_session)
    assert "genai.Client(" not in src
    assert "_live_client(GEMINI_API_KEY)" in src
