"""On a call she answered Arabic in Chinese or Spanish (Dec 2026): Gemini Live's native-audio
models choose a reply's language from what they heard, and a weak voice was heard as another
language. The call sends his language, heads its instruction with the language rule, and a
reply in a third language steers the next turn back without a model call."""
from __future__ import annotations

import asyncio
import contextlib

import pytest
from brain_fakes import brain_db  # noqa: F401
from google.genai import types
from test_brain_honesty import _call, _content, _Gemini

from app.api.voice_ws import speech_lang
from app.brain import lang

NS = __import__("types").SimpleNamespace


@pytest.mark.parametrize("text", [
    "¿Qué?", "Hola, ¿cómo estás?", "Hola que tal, como esta usted", "Bonjour, je suis Sandy",
    "你好，我是Sandy", "こんにちは", "Привет, как дела", "Γεια σου", "안녕하세요",
])
def test_a_third_language_is_found(text):
    assert speech_lang.is_foreign(text)


@pytest.mark.parametrize("text", [
    "", "...", "تمام، ضفت الحليب على القائمة", "I added the milk to your list",
    "ضفت Nescafe Gold Blend", "We met at the café near Müller's place yesterday evening",
    "حجزتلك بمطعم Café de Paris", "ok", "١٢٣",
])
def test_arabic_and_english_are_not_foreign(text):
    assert not speech_lang.is_foreign(text)


def test_the_rule_says_both_languages_and_arabic_when_unclear():
    rule = speech_lang.RULE
    assert "عربي أو إنجليزي" in rule and "ردّي بالعربي" in rule and "يعيد" in rule
    assert "only Arabic or English" in rule and "Arabic by default" in rule
    assert "answer in Arabic and ask him to repeat" in rule


def test_the_rule_heads_the_calls_instruction(monkeypatch):
    from app.api.voice_ws import tools as voice_tools
    monkeypatch.setattr("app.brain.context.profile_block", lambda chat_id: "")
    body = voice_tools._system_instruction_body("", False)
    assert body.startswith(speech_lang.RULE)


@pytest.mark.parametrize("language, text", [("ar", "System note: reply in Arabic."),
                                            ("en", "reply in English")])
def test_the_note_names_his_language(language, text):
    assert text in speech_lang.steer(language)


# --- the Live config ------------------------------------------------------------------------

class _Said(_Gemini):
    """One turn: what she heard and what she said, then its end."""

    def __init__(self, heard, said):
        super().__init__()
        self.heard, self.said = heard, said

    async def receive(self):
        self.turns += 1
        if self.turns > 1:
            self.done.set()
            await asyncio.sleep(3600)
        yield _content(input_transcription=NS(text=self.heard))
        yield _content(output_transcription=NS(text=self.said))
        yield _content(turn_complete=True)


def _configs(monkeypatch):
    seen = []
    real = types.LiveConnectConfig
    monkeypatch.setattr(types, "LiveConnectConfig", lambda **kw: seen.append(real(**kw)) or seen[-1])
    return seen


@pytest.mark.parametrize("saved, code", [("ar", "ar-XA"), ("en", "en-US")])
def test_the_call_sends_his_language_as_the_speech_language(monkeypatch, brain_db,  # noqa: F811
                                                             saved, code):
    monkeypatch.setattr(lang, "for_user", lambda uid: saved)
    seen = _configs(monkeypatch)
    _call(monkeypatch, _Said("مرحبا", "أهلين"))
    assert seen and seen[0].speech_config.language_code == code
    assert seen[0].speech_config.voice_config.prebuilt_voice_config.voice_name
    assert seen[0].input_audio_transcription is not None
    assert seen[0].output_audio_transcription is not None


class _Live:
    """Refuses the speech language for the models named, as a 1007 at the first frame."""

    def __init__(self, refuse=()):
        self.refuse, self.dials = set(refuse), []

    def connect(self, *, model, config=None):
        code = config.speech_config.language_code
        self.dials.append((model, code))
        refusal = "1007 None. Unsupported language code." if code and model in self.refuse else ""

        class _S:
            async def send_realtime_input(self, **kw):
                if refusal:
                    raise RuntimeError(refusal)

        @contextlib.asynccontextmanager
        async def _cm():
            yield _S()
        return _cm()


def test_a_model_that_refuses_the_language_is_dialled_again_without_it(monkeypatch):
    import app.api.voice_ws.session as session_mod

    import app.api.voice_ws._config as cfg

    cfg._reset_live_model_cache()
    monkeypatch.setattr(cfg, "_persist_refusal", lambda setting, model: None)
    name = "gemini-2.5-flash-native-audio-latest"
    monkeypatch.setattr(session_mod, "live_model_candidates", lambda: (name,))
    monkeypatch.setattr(session_mod, "pinned_live_model", lambda: name)
    live = _Live(refuse={name})
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"], speech_config=types.SpeechConfig(language_code="ar-XA"))
    client = type("_C", (), {"aio": type("_Aio", (), {"live": live})()})()
    loop = asyncio.new_event_loop()
    try:
        _cm, _s, got, err = loop.run_until_complete(session_mod._open_live_session(client, config))
    finally:
        loop.close()
    assert got == name, err
    assert live.dials == [(name, "ar-XA"), (name, None)]
    assert config.speech_config.language_code == "ar-XA", "the caller's copy changed"


# --- the guard ------------------------------------------------------------------------------

@pytest.mark.parametrize("saved, heard", [("ar", "¿Qué tal?"), ("ar", "شو الأخبار"),
                                          ("en", "what's up")])
def test_a_reply_in_a_third_language_steers_the_next_turn(monkeypatch, brain_db,  # noqa: F811
                                                          saved, heard):
    monkeypatch.setattr(lang, "for_user", lambda uid: saved)
    kept = []
    # Three words: too short to cut as it streams, so only the next turn is steered.
    gemini = _Said(heard, "¿Qué tal, amigo?")
    _call(monkeypatch, gemini, save=lambda heard, said, *a: kept.append((heard, said)))
    # `_call` keeps the notes that ask for a reply; this one asks for none.
    steer = [n for n in gemini.notes if n["turn_complete"] is False]
    assert len(steer) == 1
    # His words in a third language are no language he speaks: the call's stays.
    want = saved if speech_lang.is_foreign(heard) else lang.of(heard)
    assert steer[0]["turns"][0].parts[0].text == speech_lang.steer(want)
    assert kept and kept[0][0] == heard, "his words were dropped"


def test_a_reply_in_arabic_or_english_sends_no_note(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setattr(lang, "for_user", lambda uid: "ar")
    gemini = _Said("شو الأخبار", "تمام الحمدلله، وإنت؟")
    _call(monkeypatch, gemini)
    assert not [n for n in gemini.notes if n.get("turn_complete") is False]



# --- a reply cut as it starts ---------------------------------------------------------------

_PCM = "audio/pcm;rate=24000"


def _audio(n=4800):
    part = NS(inline_data=NS(data=b"\x01\x00" * n, mime_type=_PCM), text=None)
    return _content(model_turn=NS(parts=[part]))


class _Streamed(_Gemini):
    """One turn whose transcript and audio come in pieces, as Gemini sends them."""

    def __init__(self, heard, pieces):
        super().__init__()
        self.heard, self.pieces = heard, pieces

    async def receive(self):
        self.turns += 1
        if self.turns > 1:
            self.done.set()
            await asyncio.sleep(3600)
        yield _content(input_transcription=NS(text=self.heard))
        for piece in self.pieces:
            yield _audio()
            yield _content(output_transcription=NS(text=piece))
        yield _audio()
        yield _content(turn_complete=True)


def _call_seen(monkeypatch, gemini, save=None):
    import test_brain_honesty as honesty_tests
    sockets = []

    class _Kept(honesty_tests._Socket):
        def __init__(self):
            super().__init__()
            sockets.append(self)
    monkeypatch.setattr(honesty_tests, "_Socket", _Kept)
    asked = _call(monkeypatch, gemini, save=save)
    return asked, sockets[0].sent


def test_a_reply_that_starts_in_a_third_language_is_cut_and_asked_again(monkeypatch,
                                                                       brain_db):  # noqa: F811
    monkeypatch.setattr(lang, "for_user", lambda uid: "ar")
    kept = []
    gemini = _Streamed("شو الأخبار", ["Hola, ", "¿cómo estás? ", "Estoy bien, ", "gracias."])
    asked, sent = _call_seen(monkeypatch, gemini, save=lambda *a: kept.append(a))
    audio = [m for m in sent if isinstance(m, (bytes, bytearray))]
    told = [m for m in sent if isinstance(m, str)]
    # Three pieces of audio went out before the fourth word arrived; none after the cut.
    assert len(audio) == 3
    assert any('"interrupted"' in m for m in told)
    assert [n["turns"][0].parts[0].text for n in asked] == [speech_lang.redo(lang.AR)]
    assert not kept, "the cut reply was kept as her answer"


def test_an_arabic_reply_is_never_cut(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setattr(lang, "for_user", lambda uid: "ar")
    gemini = _Streamed("شو الأخبار", ["تمام ", "الحمدلله، ", "الدنيا ", "ماشية ", "وإنت؟"])
    asked, sent = _call_seen(monkeypatch, gemini)
    assert len([m for m in sent if isinstance(m, (bytes, bytearray))]) == 6
    assert not asked


def test_a_name_at_the_start_does_not_cut_an_english_reply():
    assert not speech_lang.cut_now("Hola Nabeel")
    assert not speech_lang.cut_now("José said that")
    assert speech_lang.cut_now("Hola, ¿cómo estás? Estoy")
