"""On his call a device is switched once for what he asked (20 Dec 2026): «شغّلي المروحة», the
fan went on, then «هيني طفيت المروحة». A learned IR code toggles, so the same command sent a
second time, by a repeated call in one tool round or again after its answer, switches it back.
The second is answered with what the first did and nothing is sent."""
from __future__ import annotations

import asyncio

import pytest
from brain_fakes import A, brain_db, on_node  # noqa: F401
from test_brain_honesty import _call, _content, _Gemini

from app.features import device_store
from app.utils.user_profiles import active_user_profile_context
from app.integrations.robot_link import Sent

NS = __import__("types").SimpleNamespace
FAN = {"device": "المروحة", "action": "on"}


class _Fan:
    def __init__(self):
        self.sent = []

    def send_to_device(self, address, payload):
        self.sent.append((address, payload))
        return Sent(True)


@pytest.fixture
def fan(brain_db, monkeypatch):  # noqa: F811
    client = _Fan()
    monkeypatch.setattr("app.integrations.robot_link.get_robot_link", lambda: client)
    with active_user_profile_context(A):
        device_store.add_device("fan", "المروحة", "switch", on_node("fan"), room="الصالة")
    return client


class _Again(_Gemini):
    """«شغّلي المروحة»: rounds of calls (each a list of args), each waiting for its answer."""

    def __init__(self, rounds, heard="شغّلي المروحة"):
        super().__init__()
        self.rounds, self.heard, self.answers = rounds, heard, []

    async def send_tool_response(self, function_responses):
        self.answers.append([r.response["output"] for r in function_responses])
        self.answered.set()

    async def receive(self):
        self.turns += 1
        if self.turns > 1:
            self.done.set()
            await asyncio.sleep(3600)
        yield _content(input_transcription=NS(text=self.heard))
        for n, calls in enumerate(self.rounds):
            self.answered.clear()
            yield NS(server_content=None, go_away=None, session_resumption_update=None,
                     tool_call=NS(function_calls=[NS(id=f"{n}-{i}", name="device_control", args=a)
                                                  for i, a in enumerate(calls)]))
            await self.answered.wait()
            yield _content(turn_complete=True)
        yield _content(output_transcription=NS(text="تم، شغّلت المروحة"))
        yield _content(turn_complete=True)


@pytest.mark.parametrize("rounds", [
    [[FAN, FAN]],          # the same call twice in one round
    [[FAN], [FAN]],        # the same call again after its answer
])
def test_voice_a_device_is_switched_once_for_one_request(monkeypatch, fan, rounds):
    gemini = _Again(rounds)
    notes = _call(monkeypatch, gemini)
    assert len(fan.sent) == 1
    first = gemini.answers[0][0]
    assert all(a == first for answers in gemini.answers for a in answers)
    assert notes == []


def test_voice_a_new_request_switches_it_again(monkeypatch, fan):
    """Another command, the fan off then on, is sent: only the very same call is kept."""
    gemini = _Again([[FAN], [{"device": "المروحة", "action": "off"}]])
    _call(monkeypatch, gemini)
    assert [p for _, p in fan.sent] == ["on", "off"]


class _AskedAgain(_Again):
    """He speaks before each round: each round is a request of its own."""

    async def receive(self):
        self.turns += 1
        if self.turns > 1:
            self.done.set()
            await asyncio.sleep(3600)
        for n, calls in enumerate(self.rounds):
            yield _content(input_transcription=NS(text=self.heard))
            self.answered.clear()
            yield NS(server_content=None, go_away=None, session_resumption_update=None,
                     tool_call=NS(function_calls=[NS(id=f"{n}-{i}", name="device_control", args=a)
                                                  for i, a in enumerate(calls)]))
            await self.answered.wait()
            yield _content(turn_complete=True)
        yield _content(output_transcription=NS(text="تم"))
        yield _content(turn_complete=True)


def test_voice_the_same_switch_asked_for_again_by_him_is_sent_again(monkeypatch, fan):
    """«شغّليها», «طفّيها», «شغّليها» again, each answered in a tool's own turn: the second «on»
    is his new request, not her repeat, so it is sent."""
    gemini = _AskedAgain([[FAN], [{"device": "المروحة", "action": "off"}], [FAN]])
    _call(monkeypatch, gemini)
    assert [p for _, p in fan.sent] == ["on", "off", "on"]
