"""Her voice, one piece: a piece Google refused for its rate limit (429) is asked once more after
a short wait, and the whole of it ends in `gemini_tts.TOTAL_S`, its answer read in it too."""
import types

import pytest
from google.genai import errors

from weak_net import timed, weak_server

from app.integrations import gemini_tts
from app.utils import http_read

PCM = b"\x00\x00" * 2400


def _said():
    part = types.SimpleNamespace(inline_data=types.SimpleNamespace(mime_type="audio/L16;rate=24000",
                                                                   data=PCM))
    return types.SimpleNamespace(candidates=[types.SimpleNamespace(
        content=types.SimpleNamespace(parts=[part]))])


def _refused(code=429):
    return errors.ClientError(code, {"error": {"code": code, "message": "slow down",
                                               "status": "RESOURCE_EXHAUSTED"}})


@pytest.fixture
def google(monkeypatch):
    """What Google answers, in turn; the timeout of each ask; the waits taken."""
    seen = types.SimpleNamespace(answers=[], timeouts=[], waits=[])

    def generate_content(**kw):
        seen.timeouts.append(kw["config"].http_options.timeout)
        out = seen.answers.pop(0)
        if isinstance(out, Exception):
            raise out
        return out
    monkeypatch.setattr(gemini_tts, "_get_genai_client", lambda key: types.SimpleNamespace(
        models=types.SimpleNamespace(generate_content=generate_content)))
    monkeypatch.setattr(gemini_tts.time, "sleep", seen.waits.append)
    monkeypatch.setattr(gemini_tts._cb, "call", lambda fn, *a: fn(*a))
    return seen


def test_a_piece_refused_for_the_rate_is_asked_once_more_after_a_wait(google):
    google.answers = [_refused(), _said()]
    assert gemini_tts.synthesize_voice_with_gemini("أهلين", api_key="k")
    assert google.waits == [gemini_tts.RETRY_WAIT_S] and len(google.timeouts) == 2


def test_only_once_more(google):
    google.answers = [_refused(), _refused(), _said()]
    assert gemini_tts.synthesize_voice_with_gemini("hello", api_key="k") is None
    assert len(google.timeouts) == 2


def test_another_refusal_is_not_asked_again(google):
    google.answers = [_refused(400), _said()]
    assert gemini_tts.synthesize_voice_with_gemini("hello", api_key="k") is None
    assert len(google.timeouts) == 1 and not google.waits


def test_the_second_try_gets_only_the_time_left(google, monkeypatch):
    clock = iter([100.0, 100.0 + gemini_tts.TOTAL_S - gemini_tts.RETRY_WAIT_S - 11.0])
    monkeypatch.setattr(gemini_tts.time, "monotonic", lambda: next(clock))
    google.answers = [_refused(), _said()]
    assert gemini_tts.synthesize_voice_with_gemini("hello", api_key="k")
    assert google.timeouts[1] == 11000


def test_no_second_try_when_the_time_left_cannot_take_one(google, monkeypatch):
    clock = iter([100.0, 100.0 + gemini_tts.TOTAL_S - 5.0])
    monkeypatch.setattr(gemini_tts.time, "monotonic", lambda: next(clock))
    google.answers = [_refused(), _said()]
    assert gemini_tts.synthesize_voice_with_gemini("hello", api_key="k") is None
    assert len(google.timeouts) == 1


# ── the answer itself, read within the time ──

LIMIT = 1.5


def test_the_gemini_client_reads_its_answer_within_the_whole_time(monkeypatch):
    monkeypatch.setattr(gemini_tts, "_genai_client", None)
    client = gemini_tts._get_genai_client("k")
    assert isinstance(client._api_client._httpx_client._transport, http_read._WholeTime)


@pytest.mark.parametrize("path", ["/trickle", "/stall", "/cut"])
def test_a_gemini_answer_on_a_weak_line_ends_in_time(path):
    from google import genai
    from google.genai import types as gt
    with weak_server() as base:
        client = genai.Client(api_key="k", http_options=gt.HttpOptions(
            base_url=base + path, httpx_client=http_read.whole_time_http()))
        out, took = timed(lambda: client.models.generate_content(
            model="m", contents="hi",
            config=gt.GenerateContentConfig(http_options=gt.HttpOptions(timeout=int(LIMIT * 1000)))))
    assert took < LIMIT + 1.5, f"Gemini on {path} took {took:.1f} s"
    assert isinstance(out, Exception) and not isinstance(out, AssertionError), out
