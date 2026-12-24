"""واحد وتلاتين ثانية مكالمة، والسجل بيقول «من الجهاز للبث: صفر إطار».

    [voice_ws] 68 frames were buffered during setup — one turn, not several
    [voice_ws] device→live done: 0 frames, 0 bytes, 0.0s audio, 0 frames dropped

السطرين مع بعض بيحصروا الخلل بمكان واحد: الصوت **وصل** للسيرفر (تمانية وستين
إطارًا كانوا بالطابور)، وما عدّى بوابة كشف الكلام ولا مرّة. يعني جيميناي ما سمع
ولا حرف، وهي ما ردّت — مش بطء، انقطاع.

والسبب إنّ أرضية الضجّة كانت محسوبة بـ**عدد إطارات**، مش بالوقت. اللوح إطاره
مية وتمانية وعشرين جزء من الألف، فأربعة وعشرين إطارًا = تلات ثواني، وبهالمدة
أكيد في وقفة بتكون هي الغرفة. التطبيق إطاره أربعين جزء تقريبًا، فنفس الرقم صار
**ثانية وحدة**، وثانية من نصّ جملة ما فيها ولا وقفة — فأهدأ لحظة فيها هي أهدأ
كلمة، والعتبة انبنت فوق صوته وضلّت فوقه.

وأسوأ لحظة لهالحساب هي أول المكالمة بالذات: اللي بالطابور وقت ما بلّشنا هو صوت
صاحبه وهو عم يحكي قبل ما تفتح الجلسة.
"""
from __future__ import annotations

import asyncio

import numpy as np
import pytest
from call_source import call_source


def _tone(n: int, level: float):
    """`n` samples of a voice-like tone (160 Hz) whose loudness (RMS) is `level`:
    the server counts only pitched sound as someone talking over her."""

    t = np.arange(int(n)) / 16000
    return (level * np.sqrt(2) * np.sin(2 * np.pi * 160 * t)).astype("<i2")


class _Session:
    def __init__(self) -> None:
        self.starts = 0
        self.ends = 0
        self.audio = 0

    async def send_realtime_input(self, **kwargs):
        if "activity_start" in kwargs:
            self.starts += 1
        elif "activity_end" in kwargs:
            self.ends += 1
        elif "audio" in kwargs:
            self.audio += 1


class _Reader:
    def __init__(self, chunks, backlog: int = 0) -> None:
        self._chunks = list(chunks)
        self._backlog = backlog
        self.dropped = 0

    def pending(self) -> int:
        return self._backlog

    async def frames(self):
        for c in self._chunks:
            yield c


def _app_frame(level: int, ms: int = 40) -> bytes:
    """إطار بطول اللي بيبعتو التطبيق — أربعين جزء من الألف، مش مية وتمانية وعشرين."""
    return _tone(int(16000 * ms / 1000), level).tobytes()


@pytest.fixture()
def loop():
    lp = asyncio.new_event_loop()
    try:
        yield lp
    finally:
        lp.run_until_complete(lp.shutdown_asyncgens())
        lp.close()


def test_a_buffer_that_starts_mid_sentence_still_opens_the_gate(loop):
    """صاحبه بلّش يحكي قبل ما تفتح الجلسة، فأول اللي بالطابور صوته هو.

    قبل التصليح: أول أربع إطارات كلام، فأهدأ إطار عندنا هو كلام، والعتبة بتصير
    ضعفينه ونص — وما بتفتح أبدًا. تلات ثواني كلام، صفر إطار طالع.
    """
    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    # ما في برولّ غرفة أبدًا: الطابور بيبلّش بصوته، وشدّته ثابتة تقريبًا زي ما
    # بتطلع من معالجة الصوت بالأيفون.
    chunks = [_app_frame(2000)] * 75          # تلات ثواني كلام متواصل
    session = _Session()

    loop.run_until_complete(
        _device_to_live(_Reader(chunks, backlog=len(chunks)), session,
                        _RecentAudio(), verify=False))

    assert session.starts == 1, "البوابة ما فتحت — نفس «صفر إطار» يلّي بالسجل"
    assert session.audio >= 60, (
        f"{session.audio} قطعة بس وصلت جيميناي من خمسة وسبعين إطار — "
        "أول السؤال ضايع")


def test_the_room_is_measured_in_seconds_not_in_frames(loop):
    """نفس المشهد بالضبط، بس بإطارات اللوح — لازم يطلع نفس السلوك.

    هاد هو الفرق يلّي كان: نفس الكود، جهازين، ونتيجتين. الاختبار بيمسك الرجعة
    لعدّ الإطارات لأنّ الأربعة وعشرين إطار بيصيروا معنى تاني بكل جهاز.
    """
    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    board = [_app_frame(2000, ms=128)] * 24   # نفس التلات ثواني، إطارات اللوح
    app = [_app_frame(2000, ms=40)] * 75

    out = []
    for chunks in (board, app):
        session = _Session()
        loop.run_until_complete(
            _device_to_live(_Reader(chunks, backlog=len(chunks)), session,
                            _RecentAudio(), verify=False))
        out.append(session.starts)

    assert out[0] == out[1] == 1, (
        f"اللوح فتح {out[0]} مرّة والتطبيق {out[1]} — نفس الصوت، نفس الثواني")


def test_a_turn_cannot_stay_open_for_ever(loop):
    """الشبكة من الجهة التانية: تقدير واطي كتير بيخلّي كل الغرفة كلام.

    ساعتها الصمت اللي بينهي الدور ما بيتجمّع أبدًا، والتطبيق ما بيوقف الإرسال
    فحتى الفجوة ما بتجي — والنتيجة نفسها: ما بتردّ. فالدور بينتهي بالسقف.
    """
    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    chunks = [_app_frame(2000)] * 600         # أربعة وعشرين ثانية بلا ولا وقفة
    session = _Session()

    loop.run_until_complete(
        _device_to_live(_Reader(chunks), session, _RecentAudio(), verify=False))

    assert session.ends >= 1, "الدور ضلّ مفتوح للأبد — جيميناي ما بيعرف إنّ السؤال خلص"


def test_the_floor_windows_are_times_not_counts():
    from app.api.voice_ws import _config as cfg

    assert cfg._VAD_FLOOR_MS >= 2000, "أقصر من هيك ما بيضمن وقفة جوا النافذة"
    assert cfg._VAD_ROOM_MS > cfg._VAD_FLOOR_MS, "نافذة الأمان لازم تكون أطول"
    assert not hasattr(cfg, "_VAD_FLOOR_FRAMES"), (
        "نافذة بعدد الإطارات بتعني مدّة مختلفة بكل جهاز — هاد الخلل نفسه")


class _StatefulSession(_Session):
    """بتسجّل ترتيب الأحداث، عشان نعرف وين وقع الدور مش بس كم مرّة."""

    def __init__(self) -> None:
        super().__init__()
        self.order: list[str] = []

    async def send_realtime_input(self, **kwargs):
        await super().send_realtime_input(**kwargs)
        if "activity_start" in kwargs:
            self.order.append("start")
        elif "activity_end" in kwargs:
            self.order.append("end")


def _pause(ms: int = 40) -> bytes:
    return _app_frame(5, ms=ms)


def test_a_pause_inside_a_sentence_does_not_end_it(loop):
    """«بدّي... (يفكّر)... تذكّريني بكرا» — الوقفة بالنصّ سكّرت الدور وردّت ع نصّ
    السؤال. الكلام اللي إجا بعد الإقفال وقبل ما تقول هي ولا كلمة هو تكملة."""
    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    chunks = ([_pause()] * 6 + [_app_frame(2000)] * 30      # نصّ الجملة الأوّل
              + [_pause()] * 30                              # وقفة تفكير أطول من الحدّ
              + [_app_frame(2000)] * 23                      # وكمّل — أقصر من حدّ المقاطعة
              + [_pause()] * 40)                             # وخلص فعلًا
    session = _StatefulSession()
    state: dict = {}

    loop.run_until_complete(
        _device_to_live(_Reader(chunks), session, _RecentAudio(),
                        verify=False, live_state=state))

    # الدور الأوّل بينسكّر (الوقفة طويلة فعلًا)، بس التكملة لازم تفتح دورًا
    # وتوصل — مش تنحجز كأنها مقاطعة لردّ ما بلّش.
    assert session.order.count("start") == 2, (
        f"التكملة ما فتحت دور: {session.order}")
    assert session.order[-1] == "end", "آخر إشي لازم يكون إقفال، وإلا ما بتردّ"


def test_the_bar_goes_back_up_once_she_starts_talking(loop):
    """الفرق كلّو بالكلفة: إلغاء ردّ ما بلّش غير إلغاء ردّ نصّو طالع."""
    import time as _time

    from app.api.voice_ws import _config as cfg
    from app.api.voice_ws.turn_detector import _barge_bar_ms

    now = _time.monotonic()
    assert _barge_bar_ms({"turn_closed_at": now}) == cfg._CONTINUE_MIN_MS
    # قالت كلمة بعد الإقفال ← صار في ردّ يتقاطع، والحدّ بيرجع كامل.
    assert _barge_bar_ms(
        {"turn_closed_at": now, "last_out_at": now + 0.2}) == cfg._BARGE_MIN_MS
    assert cfg._CONTINUE_MIN_MS < cfg._BARGE_MIN_MS


def test_the_app_hands_every_frame_to_gemini_and_never_ends_a_turn_itself(loop):
    """مكالمة التطبيق: جيميناي بيقرّر وين الدور — زي تطبيق جيميناي نفسه.

    من عنّا ولا بداية دور ولا نهايته: لو بعتنا وحدة، رجعنا نقطع الجملة ع وقفة
    التفكير، وهاد بالضبط اللي خلّانا ننقل القرار.
    """
    from app.api.voice_ws.turn_detector import _device_to_live_auto
    from app.api.voice_ws.speaker import _RecentAudio

    chunks = ([_pause()] * 10 + [_app_frame(2000)] * 20 + [_pause()] * 30
              + [_app_frame(2000)] * 20 + [_pause()] * 10)
    session = _StatefulSession()
    state: dict = {}

    loop.run_until_complete(
        _device_to_live_auto(_Reader(chunks), session, _RecentAudio(),
                             live_state=state))

    assert session.order == [], f"قرّرنا الدور بدل جيميناي: {session.order}"
    assert session.audio == len(chunks), "في صوت ما وصل — حتى الصمت لازم يوصل"
    assert "turn_closed_at" in state, "ما في «آخر ما سمعناك» لقياس أول ردّ"


def test_a_question_whose_transcript_has_no_words_is_not_saved_as_dots():
    from app.api.voice_ws.live_relay import _HAS_LETTERS

    assert _HAS_LETTERS.search(". . . .") is None
    assert _HAS_LETTERS.search("اعرف عن المصطلحات") is not None
    assert _HAS_LETTERS.search("what is it") is not None


def test_talking_over_her_from_the_app_interrupts_her(loop):
    """المايك صار مفتوح وهي بتحكي — والمقاطعة بتمرق بحدّها الكامل.

    إطارات التطبيق مع إلغاء الصدى بتوصل مية جزء من الألف. قبل ما يصير سقف
    الحجز بالوقت، ستّاشر إطار ما كانوا يكفوا يعدّوا الحدّ بأي طول حكي.
    """
    import time as _time

    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    chunks = [_app_frame(30, ms=100)] * 10 + [_app_frame(3000, ms=100)] * 16
    session = _StatefulSession()
    # عم تحكي هلّق: آخر صوت منها طلع هلّق، والدور تبعو انسكّر من قبل.
    now = _time.monotonic()
    state: dict = {"replying": True, "turn_closed_at": now - 3, "last_out_at": now + 60}

    loop.run_until_complete(
        _device_to_live(_Reader(chunks), session, _RecentAudio(),
                        verify=False, live_state=state))

    assert session.order[:1] == ["start"], (
        f"حكى ثانية ونص فوقها وما انقطعت: {session.order}")
    assert state["replying"] is False, "بعد المقاطعة لسا معتبرينها عم تردّ"


def test_street_noise_over_her_does_not_cut_her_off(loop):
    """A car outside for three seconds is loud, but not a voice: her answer goes on."""
    import time as _time


    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    noise = np.random.default_rng(3).normal(0, 3000, 1600).astype("<i2").tobytes()
    chunks = [_app_frame(30, ms=100)] * 10 + [noise] * 30
    session = _StatefulSession()
    now = _time.monotonic()
    state: dict = {"replying": True, "turn_closed_at": now - 3, "last_out_at": now + 60}

    loop.run_until_complete(
        _device_to_live(_Reader(chunks), session, _RecentAudio(),
                        verify=False, live_state=state))

    assert "start" not in session.order, f"noise cut her off: {session.order}"


def test_a_bang_while_she_is_quiet_does_not_open_a_turn(loop):
    """A door or the TV while she is idle used to open a turn: Gemini answered the noise
    («sorry about that…»). Only a voice opens one now, and its first words still reach her."""
    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    noise = np.random.default_rng(5).normal(0, 3000, 1600).astype("<i2").tobytes()
    room = [_app_frame(30, ms=100)] * 10
    session = _StatefulSession()
    loop.run_until_complete(
        _device_to_live(_Reader(room + [noise] * 20), session, _RecentAudio(),
                        verify=False, live_state={}))
    assert "start" not in session.order, f"noise opened a turn: {session.order}"

    session = _StatefulSession()
    loop.run_until_complete(
        _device_to_live(_Reader(room + [_app_frame(3000, ms=100)] * 10), session, _RecentAudio(),
                        verify=False, live_state={}))
    assert "start" in session.order


def test_a_frame_cut_mid_sample_does_not_end_the_call(loop):
    """Live log: «buffer size must be a multiple of element size» and the call dropped. A
    message can end mid-sample; the stray byte now waits for the next one."""
    from app.api.voice_ws.device_reader import _DeviceReader

    reader = _DeviceReader(ws=None)
    for part in (b"\x01\x00\x02", b"\x00\x03\x00", b"\x04", None):
        reader._q.put_nowait(part)

    async def take():
        return [c async for c in reader.frames()]

    frames = loop.run_until_complete(take())
    assert all(len(f) % 2 == 0 for f in frames)
    assert b"".join(frames) == b"\x01\x00\x02\x00\x03\x00"
    reader._pool.shutdown(wait=False)


def test_noise_after_the_question_does_not_hold_the_turn_open(loop):
    """Live log: «turn closed after 9.4s of speech (device went quiet)» — the TV kept the
    turn open long after the question. Loud but unvoiced counts as quiet now."""
    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    noise = np.random.default_rng(9).normal(0, 3000, 1600).astype("<i2").tobytes()
    chunks = [_app_frame(30, ms=100)] * 10 + [_app_frame(3000, ms=100)] * 10 + [noise] * 40
    session = _StatefulSession()
    loop.run_until_complete(
        _device_to_live(_Reader(chunks), session, _RecentAudio(), verify=False, live_state={}))
    from app.api.voice_ws._config import _CHUNK_BYTES
    per_frame = -(-3200 // _CHUNK_BYTES)
    # Closed about a second into the noise; the rest of it never reached Gemini.
    assert session.order[:2] == ["start", "end"]
    assert session.audio <= (10 + 12) * per_frame, f"{session.audio} pieces: the noise held the turn"


def test_the_robots_barge_in_opens_the_turn_without_our_bar(loop):
    """The robot silences her itself and says {"type":"barge_in"}: the server opens the
    turn on its first voiced words instead of waiting out its own 1.2-second bar."""
    import time as _time

    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    chunks = [_app_frame(30, ms=100)] * 10 + [_app_frame(3000, ms=100)] * 4
    now = _time.monotonic()

    def run(barged):
        reader = _Reader(chunks)
        reader.barged_at = now if barged else None
        session = _StatefulSession()
        state = {"replying": True, "turn_closed_at": now - 3, "last_out_at": now + 60}
        loop.run_until_complete(_device_to_live(reader, session, _RecentAudio(),
                                                verify=False, live_state=state))
        return session.order

    assert "start" not in run(False)          # 0.4 s over her: below our own bar
    assert "start" in run(True)               # the robot vouched for it


def test_a_scrap_after_his_request_does_not_open_a_turn_over_her_answer(loop):
    """10 Dec 2026: he asked for a task, a word or a breath after it opened a turn, Gemini took
    back the tool it had called and said «أنا معاك وعم بسمعك» to the scrap. Her last reply's
    time, from before his request, no longer makes her «not answering»: the bar after his
    close is the continuation's, not a bare onset."""
    import time as _time

    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    chunks = [_app_frame(30, ms=100)] * 10 + [_app_frame(3000, ms=100)] * 4 + [_pause(100)] * 10
    now = _time.monotonic()
    session = _StatefulSession()
    state = {"replying": True, "turn_closed_at": now - 1, "last_out_at": now - 30}
    loop.run_until_complete(_device_to_live(_Reader(chunks), session, _RecentAudio(),
                                            verify=False, live_state=state))
    assert "start" not in session.order, f"0.4 s after his request cut her answer: {session.order}"


def test_while_a_tool_runs_only_real_speech_opens_his_turn(loop):
    """A tool she called is out (and Gemini ended its turn): a second of talk does not take it
    back; a long sentence still does."""
    import time as _time

    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    def run(voiced):
        chunks = [_app_frame(30, ms=100)] * 10 + [_app_frame(3000, ms=100)] * voiced + [_pause(100)] * 10
        session = _StatefulSession()
        state = {"replying": False, "tools_out": 1, "turn_closed_at": _time.monotonic() - 20,
                 "last_out_at": _time.monotonic() - 40}
        loop.run_until_complete(_device_to_live(_Reader(chunks), session, _RecentAudio(),
                                                verify=False, live_state=state))
        return session.order

    assert "start" not in run(10), "a second of talk took her tool back"
    assert "start" in run(20)


class _CountingReader(_Reader):
    """Counts the frames handed out, and at which one he was taken to talk over her."""

    def __init__(self, chunks) -> None:
        super().__init__(chunks)
        self.n = 0
        self.cut_at = None
        self.on_talk_over = lambda: self.cut_at is None and setattr(self, "cut_at", self.n)

    async def frames(self):
        for c in self._chunks:
            self.n += 1
            yield c


def _over_her(chunks, *, app=True, near=3000.0):
    """Run `chunks` while she is audibly answering on the app (or the robot), his level known."""
    import time as _time

    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    now = _time.monotonic()
    state: dict = {"replying": True, "turn_closed_at": now - 3, "last_out_at": now + 60,
                   "near_levels": [near]}
    if app:
        state["app"] = True
    reader = _CountingReader(chunks)
    session = _StatefulSession()
    lp = asyncio.new_event_loop()
    try:
        lp.run_until_complete(_device_to_live(reader, session, _RecentAudio(),
                                              verify=False, live_state=state))
    finally:
        lp.close()
    return session.order, reader.cut_at


_ROOM = [_app_frame(30, ms=100)] * 10


def test_a_short_word_over_her_on_the_app_silences_her_within_half_a_second():
    """24 Dec 2026: he talked over her story for twenty seconds and no interruption was logged:
    it took 1.2 s of voice with no quiet frame between, so each gap between words started
    the count again. «وقف» (two syllables and a stop between) now cuts her within the word."""
    word = [_app_frame(2500, ms=100)] * 2 + [_pause(100)] + [_app_frame(2500, ms=100)]
    order, cut_at = _over_her(_ROOM + word + [_pause(100)] * 12)
    assert order[:1] == ["start"], f"a clear word did not cut her: {order}"
    assert cut_at is not None and cut_at - len(_ROOM) <= 5, \
        f"cut {(cut_at or 0) - len(_ROOM)} frames of 100 ms into his word"


def test_her_own_voice_from_the_phone_speaker_does_not_cut_her():
    """What the echo canceller lets through is her voice, pitched, for as long as she talks,
    but far under his: it must not count as him."""
    order, cut_at = _over_her(_ROOM + [_app_frame(700, ms=100)] * 40)
    assert "start" not in order and cut_at is None, order


def test_a_cough_or_a_fan_over_her_does_not_cut_her():
    rng = np.random.default_rng(11)
    burst = [rng.normal(0, 3000, 1600).astype("<i2").tobytes() for _ in range(4)]
    blip = [_app_frame(2500, ms=100)] + [_pause(100)] * 5      # the cough's one voiced moment
    fan = [rng.normal(0, 1500, 1600).astype("<i2").tobytes() for _ in range(30)]
    order, cut_at = _over_her(_ROOM + burst + blip + fan + [_pause(100)] * 10)
    assert "start" not in order and cut_at is None, order


def test_with_his_level_unknown_the_app_keeps_the_long_bar():
    """No turn of his has set his level yet, so nothing tells her echo from him: a word alone
    does not cut her."""
    word = [_app_frame(2500, ms=100)] * 2 + [_pause(100)] + [_app_frame(2500, ms=100)]
    order, _ = _over_her(_ROOM + word + [_pause(100)] * 12, near=0.0)
    assert "start" not in order, order


def test_the_app_call_is_marked_as_the_apps():


    src = call_source()
    assert 'live_state["app"] = _channel == _APP_CHANNEL' in src


def test_the_robots_bar_is_as_it_was():
    word = [_app_frame(2500, ms=100)] * 2 + [_pause(100)] + [_app_frame(2500, ms=100)]
    order, _ = _over_her(_ROOM + word + [_pause(100)] * 12, app=False)
    assert "start" not in order, f"the robot's call now cuts her on one word: {order}"


def test_the_first_syllable_of_a_short_answer_reaches_gemini():
    """The same reset lost the start of a short answer: a first syllable under the onset bar,
    then a stop consonant's quiet frame, and that syllable was dropped (24 Dec 2026: a 1.3 s
    answer was heard as three characters)."""
    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    answer = [_app_frame(2500, ms=100), _pause(100)] + [_app_frame(2500, ms=100)] * 4
    session = _StatefulSession()
    lp = asyncio.new_event_loop()
    try:
        lp.run_until_complete(_device_to_live(_Reader(_ROOM + answer + [_pause(100)] * 12), session,
                                              _RecentAudio(), verify=False,
                                              live_state={"app": True}))
    finally:
        lp.close()
    assert session.order[:1] == ["start"]
    # Every frame from the first syllable to the 900 ms of quiet that close it, each 100 ms
    # frame in three pieces of at most 40 ms.
    assert session.audio == (len(answer) + 9) * 3, f"{session.audio} pieces reached Gemini"
