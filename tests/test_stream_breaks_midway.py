"""A model's streamed answer that hangs or breaks half way goes to the next model, as one that
fails before its first piece does. The SDK gives httpx's own error there, which neither the light
step nor the Responses path took for a provider's failure: the turn ended in «something went
wrong» with every other model up (25 Dec 2026, a `ReadTimeout` on the light deployment)."""
from __future__ import annotations

import functools
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from openai import OpenAI

from app import config
from app.brain import model, responses, router
from app.brain.model import Reply
from app.integrations import openai_client
from app.utils.circuit_breaker import CircuitBreaker


@pytest.fixture(params=["hangs", "breaks"])
def provider(request):
    """A real server that sends the first piece of a stream and then hangs or drops the line."""
    over = threading.Event()

    class _Half(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", "100000")
            self.end_headers()
            piece = ({"type": "response.output_text.delta", "delta": "أه"} if "responses" in self.path else
                     {"id": "1", "object": "chat.completion.chunk", "created": 1, "model": "m",
                      "choices": [{"index": 0, "delta": {"content": "أه"}, "finish_reason": None}]})
            self.wfile.write(f"data: {json.dumps(piece)}\n\n".encode())
            self.wfile.flush()
            if request.param == "hangs":
                over.wait(5)

        def log_message(self, *_a):
            pass

    server = HTTPServer(("127.0.0.1", 0), _Half)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield OpenAI(api_key="k", max_retries=0, base_url=f"http://127.0.0.1:{server.server_port}/v1")
    over.set()
    server.shutdown()
    server.server_close()


def test_the_light_step_hands_off_to_the_big_model(provider, monkeypatch):
    ask = functools.partial(openai_client.create_chat_completion, openai_client=provider,
                            openai_model="m", timeout=0.3, breaker=CircuitBreaker("test-light"))
    monkeypatch.setattr(model, "chat_fn", lambda: ask)
    seen = []
    turn = router._Turn(lambda *_a: Reply(text="من الكبير"), None, "كيفك")
    assert turn([{"role": "user", "content": "كيفك"}], [], seen.append).text == "من الكبير"
    assert seen == ["أه"], "the stream never started, so this proved nothing"


def test_the_responses_path_goes_on_on_chat_completions(provider, monkeypatch):
    monkeypatch.setattr(openai_client, "responses_client", lambda: provider)
    monkeypatch.setattr(openai_client, "_cb_responses", CircuitBreaker("test-responses"))
    monkeypatch.setattr(openai_client, "DEFAULT_CHAT_TIMEOUT_S", 0.15)
    monkeypatch.setattr(config, "SANDY_RESPONSES_DEPLOYMENT", "m")
    monkeypatch.setattr(model, "complete", lambda *_a: Reply(text="من الاحتياط"))
    seen = []
    with model.turn_budget(1.3):
        out = responses.complete([{"role": "user", "content": "كيفك"}], [], seen.append)
    assert out.text == "من الاحتياط" and seen == ["أه"]
