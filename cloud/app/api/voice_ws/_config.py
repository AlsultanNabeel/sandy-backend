"""Shared constants, logger and env-tunables for the voice_ws package."""
from __future__ import annotations

import logging
import os
import re

logger = logging.getLogger(__name__)

_HMAC_KEY: bytes = os.environ.get("SANDY_WS_HMAC_KEY", "").encode()
# Live model candidates, tried in order; the first that connects is pinned (and
# persisted) so later sessions skip dead names. SANDY_LIVE_MODEL goes first but
# never excludes the rest: Google renames these faster than a deploy cycle, and
# discover_live_models asks the API when all of these are stale.
_LIVE_MODEL_CANDIDATES: tuple[str, ...] = (
    # Newest first: answers faster (first sound ~1.6s against ~2.6s, measured 2026-10-02).
    "gemini-3.8-live",
    "gemini-2.5-flash-native-audio-latest",
    "gemini-2.5-flash-native-audio-preview-12-2025",
    "gemini-2.5-flash-native-audio-preview-09-2025",
    "gemini-3.1-flash-live-preview",
)
_LIVE_MODEL: str = os.environ.get("SANDY_LIVE_MODEL", "")

_live_model_working: str = ""
# تثبيت آخر موديل اشتغل بيعيش بالقاعدة؛ بينقرا مرّة بعمر العمليّة.
_live_model_loaded: bool = False
_LIVE_MODEL_COLL = "sandy_runtime"
_LIVE_MODEL_ID = "live_model"
# Settings a model refused at its dial (`live_dial._refused_setting`): "thinking", "language".
# Kept on the same row, so a new process does not pay the refused dial again.
_refused: dict[str, set[str]] = {}


def _load_pinned_live_model() -> None:
    """آخر موديل اشتغل فعليًّا — من القاعدة، مرّة وحدة (العمّال بيتعاد تشغيلهم كل يوم)."""
    global _live_model_working, _live_model_loaded
    if _live_model_loaded:
        return
    _live_model_loaded = True
    try:
        from app.db import get_db

        db = get_db()
        if db is None:
            return
        doc = db[_LIVE_MODEL_COLL].find_one({"_id": _LIVE_MODEL_ID}, {"name": 1, "refused": 1})
        for setting, models in ((doc or {}).get("refused") or {}).items():
            _refused.setdefault(str(setting), set()).update(str(m) for m in models or [])
        name = str((doc or {}).get("name") or "").strip()
        if name and not _live_model_working:
            _live_model_working = name
            logger.info("[voice_ws] last working live model was %s", name)
    except Exception as exc:  # noqa: BLE001
        logger.debug("[voice_ws] pinned model read skipped: %s", exc)


def _persist_live_model(name: str) -> None:
    from datetime import datetime, timezone

    try:
        from app.db import get_db

        db = get_db()
        if db is None:
            return
        db[_LIVE_MODEL_COLL].update_one(
            {"_id": _LIVE_MODEL_ID},
            {"$set": {"name": name, "at": datetime.now(timezone.utc)}},
            upsert=True,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("[voice_ws] pinned model write skipped: %s", exc)


def live_model_candidates() -> tuple[str, ...]:
    """Preferred model (env var, else last working) first, then every other candidate."""
    _load_pinned_live_model()
    order: list[str] = []
    for name in (_LIVE_MODEL, _live_model_working, *_LIVE_MODEL_CANDIDATES):
        if name and name not in order:
            order.append(name)
    return tuple(order)


def remember_live_model(name: str) -> None:
    """Pin the model that worked."""
    global _live_model_working
    if name and name != _live_model_working:
        _live_model_working = name
        logger.info("[voice_ws] live model settled on %s", name)
        # بالخلفية: المكالمة مفتوحة وصاحبها بيستنّى.
        try:
            from app.utils.thread_pool import submit_background

            submit_background(_persist_live_model, name, _label="live-model-pin")
        except Exception:  # noqa: BLE001
            logger.debug("[voice_ws] pinned model not saved", exc_info=True)


def pinned_live_model() -> str:
    """The model a real session has already proved, if any."""
    return _live_model_working


def forget_live_model(name: str) -> None:
    """Unpin a model that just failed in a live session, so it isn't retried for the dyno's life."""
    global _live_model_working
    if name and name == _live_model_working:
        _live_model_working = ""
        logger.warning("[voice_ws] live model %s failed in session — unpinned", name)
        # وبتنشال من القاعدة كمان.
        try:
            from app.utils.thread_pool import submit_background

            submit_background(_persist_live_model, "", _label="live-model-unpin")
        except Exception:  # noqa: BLE001
            logger.debug("[voice_ws] unpin not saved", exc_info=True)


def refused(setting: str, model: str) -> bool:
    """This model refused this setting at a dial, in this process or an earlier one."""
    _load_pinned_live_model()
    return model in _refused.get(setting, ())


def remember_refusal(setting: str, model: str) -> None:
    if model in _refused.setdefault(setting, set()):
        return
    _refused[setting].add(model)
    try:
        from app.utils.thread_pool import submit_background

        submit_background(_persist_refusal, setting, model, _label="live-model-refused")
    except Exception:  # noqa: BLE001
        logger.debug("[voice_ws] refusal not saved", exc_info=True)


def _persist_refusal(setting: str, model: str) -> None:
    try:
        from app.db import get_db

        db = get_db()
        if db is None:
            return
        db[_LIVE_MODEL_COLL].update_one({"_id": _LIVE_MODEL_ID},
                                        {"$addToSet": {f"refused.{setting}": model}},
                                        upsert=True)
    except Exception as exc:  # noqa: BLE001
        logger.debug("[voice_ws] refusal write skipped: %s", exc)


def _reset_live_model_cache() -> None:
    """للاختبارات."""
    global _live_model_working, _live_model_loaded
    _live_model_working = ""
    _live_model_loaded = False
    _refused.clear()


_ANTI_REPLAY_MS: int = 30_000

# صوت الدور (16kHz·16bit·mono = 32KB/s) للتحقّق من صاحبه.
_RECENT_AUDIO_MAX_BYTES = 560_000      # a whole turn (`_VAD_MAX_UTTER_MS` and what was held)
_JUDGED_MAX_BYTES = 160_000            # its last five seconds make the voice's print

# VAD عندنا بيحدّد نهاية الدور. العتبة نسبة فوق أرضية الغرفة المقاسة (بتنزل
# فوراً للحظة أهدى وبتطلع ببطء)، مع حد أدنى مطلق.
_VAD_FLOOR_FACTOR = 2.5
_VAD_RMS_FLOOR = 120.0
# أرضية الغرفة: أهدأ لحظة بآخر تلات ثواني — بالوقت مش بعدد الإطارات، لأنّ
# إطار التطبيق 40ms وإطار اللوح 128ms.
_VAD_FLOOR_MS = 3000.0
_VAD_FLOOR_MIN_FRAMES = 4
# شبكة أمان: لو ما فتحت البوابة لهالمدة مع وجود صوت، العتبة غلط؛ منعيد الحساب من أهدأ لحظة بنص دقيقة.
_VAD_ROOM_MS = 30000.0
_VAD_STUCK_MS = 3000.0
# سقف تقدير الغرفة قبل أول فتح للبوابة: أول ثانية ممكن تكون صوت صاحبها نفسه.
_VAD_ROOM_MAX = 600.0
# سقف طول الدور الواحد: ربع دقيقة كلام متواصل معناها خلل.
_VAD_MAX_UTTER_MS = 15000.0

# توثيق جيميناي بيطلب قطع 20–40ms: 40ms × 16kHz × 2 بايت = 1280.
_CHUNK_BYTES = 1280


# Context compression (without it an audio session dies at fifteen minutes). The sliding window
# never drops the instruction or the tools (they «always stay at the beginning»), so both limits
# are the call's own fixed part plus room for the talk (`live_dial._compression`): fixed at 25,000
# and 8,000 under a fixed part of 25,600 (24 Dec 2026), every turn dropped all the ones before.
# The talk kept after a cut: about five minutes of both voices at 25 tokens a second.
_TALK_KEPT_TOKENS = 8_000
# The talk that sets off a cut, back down to what is kept.
_TALK_MAX_TOKENS = 16_000
# Characters a token, on the low side (measured 2.6 on the instruction, 3.1 on the tools'
# declarations): too few tokens counted would cut the talk, too many only keep a little more.
_CHARS_PER_TOKEN = 2.5
# صمت ينهي الدور (مع `_still_the_same_sentence` اللي بيرجّع الدور لو كمّل جملته).
_VAD_SILENCE_MS = int(os.getenv("SANDY_VAD_SILENCE_MS", "900"))
_VAD_MIN_UTTER_MS = int(os.getenv("SANDY_VAD_MIN_MS", "300"))      # أقصر = نتجاهله
# اللوح بيوقف الإرسال لمّا يسكت؛ فجوة بطول الصمت معناها الدور خلص.
_SILENCE_GAP_S = _VAD_SILENCE_MS / 1000.0
# أقل كلام يعتبر مقاطعة وهي عم تردّ (أقصر = ضجّة). بينحسب من الصوت البشري بس
# (`turn_detector._voiced`)، مش من أي ضجّة: سيارة أو مروحة ما بتقطع ردّها.
_BARGE_MIN_MS = 1200
# How strongly a frame must repeat at a speaking pitch to count as a voice (0–1).
_VOICED_MIN = 0.45
# On the app's call, while she is audibly speaking and his own level is known: a short word
# («وقف», «استنى», «stop») is enough. Her voice through the phone's echo canceller is far under
# his level (`noise.far`), and a fan, a car or a cough is not pitched for this long (`_voiced`).
_APP_BARGE_MS = 250
# On the app's call a gap this short between his words keeps what was held: a stop consonant or
# a breath started the count again, and dropped the first syllable of a short answer.
_HELD_GAP_MS = 250
# نفس الحدّ لمّا ما قالت ولا كلمة بعد إقفال الدور (غالبًا بيكمّل جملته). شوف `_barge_bar_ms`.
_CONTINUE_MIN_MS = 800
# Voiced speech that opens a turn when she is not answering: a word, not a bang.
_ONSET_VOICED_MS = 200
# سقف الكلام المحجوز قبل قرار المقاطعة — بالوقت، مش بعدد الإطارات.
_HELD_MS_MAX = 2000.0
# أكتر من هيك بالطابور معناها في كلام مخزون لسا ما مرّ.
_BACKLOG_FRAMES = 2
# مين بيقرّر نهاية الدور بمكالمة التطبيق: كاشفنا افتراضيًا. كاشف جيميناي
# (SANDY_APP_TURNS=gemini) انجرّب وما زبط (تأخير وتفريغ غلط للعربي).
_APP_TURNS_BY_GEMINI: bool = os.getenv("SANDY_APP_TURNS", "ours").strip().lower() == "gemini"
# المايك المفتوح بالتطبيق (بيخلّي المقاطعة ممكنة)؛ SANDY_APP_DUPLEX=0 للتراجع.
_APP_DUPLEX: bool = os.getenv("SANDY_APP_DUPLEX", "1").strip().lower() not in {"0", "false", "off", "no"}
_APP_SILENCE_MS = 900
# A call ends by itself after this long with neither a turn she understood nor her voice, and at
# this maximum whatever happens, for the robot and the app alike. Both from the settings.
_CALL_IDLE_S = float(os.getenv("SANDY_CALL_IDLE_S", "90"))
_CALL_MAX_S = float(os.getenv("SANDY_CALL_MAX_MIN", "20")) * 60
_APP_PREFIX_MS = 300
# A tool call may run this long before she is told it gave no answer (the call goes on).
TOOL_TIMEOUT_S = float(os.getenv("SANDY_VOICE_TOOL_TIMEOUT_S", "25"))
# Voice calls one worker serves at once (each holds a gunicorn thread): more are refused.
MAX_CALLS_PER_PROCESS = max(1, int(os.getenv("SANDY_VOICE_MAX_CALLS", "6")))
# Robots' radio sockets one worker serves at once (`radio_relay`), apart from the calls' slots:
# each holds a gunicorn thread for hours.
RADIO_MAX = max(1, int(os.getenv("SANDY_RADIO_MAX", "4")))
# Four hours of radio with no word to her end it, quietly.
RADIO_QUIET_MAX_S = float(os.getenv("SANDY_RADIO_QUIET_MAX_H", "4")) * 3600


# Listed as live but made for something else: they cannot hold a call, and dialling one only
# costs a refusal (on 23 Dec 2026 the last of them answered «quota» and ended the call).
_NOT_A_CALL_RE = re.compile(r"transcri|translat|robotics", re.IGNORECASE)


def discover_live_models(client) -> tuple[str, ...]:
    """Ask the API which models do bidirectional audio right now (fallback when the static list
    is stale), leaving out those made for transcription, translation or robotics."""
    try:
        models = list(client.models.list())
    except Exception as exc:  # noqa: BLE001 — discovery is a bonus, never a gate
        logger.warning("[voice_ws] could not list models: %s", exc)
        return ()

    found: list[str] = []
    for m in models:
        actions = (getattr(m, "supported_actions", None)
                   or getattr(m, "supported_generation_methods", None) or [])
        if "bidiGenerateContent" not in set(actions):
            continue
        name = str(getattr(m, "name", "") or "").removeprefix("models/")
        if name and not _NOT_A_CALL_RE.search(name):
            found.append(name)

    if found:
        logger.info("[voice_ws] models the API reports as live-capable: %s",
                    ", ".join(found))
    else:
        logger.warning("[voice_ws] the API listed no live-capable model")
    return tuple(found)


# اسم القناة لمكالمة التطبيق: بينحفظ مع كل جملة وبيفرّق مسار التطبيق عن الروبوت.
_APP_CHANNEL = "مكالمة التطبيق"
_ROBOT_CHANNEL = "الروبوت"
