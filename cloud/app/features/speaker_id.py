"""تمييز صوت المتكلّم: نموذج CAM++ عبر sherpa-onnx محلياً على السيرفر.

التسجيل بيطلّع بصمة (متّجه) ويخزّنها مشفّرة في sandy_voiceprints؛ التحقّق
بيقارن بالـ cosine. النموذج بيتنزّل أول استخدام. بدون SANDY_BIO_KEY ما بتنحفظ
ولا بصمة؛ الصفوف القديمة (base64) بتنقرا وبتنعاد كتابتها مشفّرة.
"""

from __future__ import annotations

import base64
import logging
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from pymongo.errors import PyMongoError

from app.db import configure, get_db
from app.brain import lang

logger = logging.getLogger(__name__)

_COLLECTION = "sandy_voiceprints"
_ENC_PREFIX = "enc:"

# درجة التطابق الدنيا (cosine، 0..1).
_MATCH_THRESHOLD = float(os.getenv("SANDY_SPEAKER_THRESHOLD", "0.5"))
# نصف ثانية عند 16kHz — أقصر ما بيطلّع بصمة موثوقة.
_MIN_SAMPLES = 8000
MIN_BYTES = 2 * _MIN_SAMPLES

# CAM++ (English VoxCeleb) — البصمة مستقلة عن اللغة.
_DEFAULT_MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
)
_DEFAULT_MODEL_PATH = "/tmp/sandy_speaker_campplus.onnx"  # nosec B108

_fernet = None
_fernet_init = False
_extractor = None
# A failed load is tried again after a wait that doubles (30 s up to 30 min),
# not kept for the life of the process.
_EXTRACTOR_RETRY_MIN_S = 30.0
_EXTRACTOR_RETRY_MAX_S = 1800.0
_extractor_retry_at = 0.0
_extractor_backoff_s = _EXTRACTOR_RETRY_MIN_S
_extractor_lock = threading.Lock()
_model_lock = threading.Lock()


def init_speaker_store(mongo_db) -> None:
    configure(mongo_db)
    if mongo_db is not None:
        try:
            mongo_db[_COLLECTION].create_index([("chat_id", 1)], background=True)
        except Exception as e:  # noqa: BLE001
            logger.debug("[speaker_id] index create skipped: %s", e)
    # The model is warmed in the background (one long-lived thread, C3b), and only when
    # verification is on: it is about 30 MB a worker, kept for nothing while it is paused.
    if is_available():
        threading.Thread(target=_warm_if_on, args=(mongo_db,), daemon=True).start()


def _verification_on(mongo_db) -> bool:
    """Whether any call can need the model: forced by SANDY_REQUIRE_SPEAKER_AUTH, or a
    voiceprint is on record (the gate's own rule, `voice_ws.speaker.speaker_gate`)."""
    if os.getenv("SANDY_REQUIRE_SPEAKER_AUTH", "0").strip().lower() in {"1", "true", "on", "yes"}:
        return True
    if mongo_db is None:
        return False
    try:
        return mongo_db[_COLLECTION].find_one({"profile": {"$exists": True}}, {"_id": 1}) is not None
    except PyMongoError as e:
        logger.debug("[speaker_id] voiceprint check skipped: %s", e)
        return True   # not knowing is not «off»: warm as before


def _warm_if_on(mongo_db) -> None:
    """Boot warm-up. Off, the model still loads on first use (`can_verify`, enrolment)."""
    if _verification_on(mongo_db):
        _get_extractor()


def is_available() -> bool:
    try:
        import sherpa_onnx  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _ensure_model() -> Optional[str]:
    """مسار ملف النموذج؛ بينزّله مرّة وحدة لو مش موجود."""
    path = os.getenv("SANDY_SPEAKER_MODEL_PATH", _DEFAULT_MODEL_PATH)
    if os.path.exists(path) and os.path.getsize(path) > 1_000_000:
        return path
    url = os.getenv("SANDY_SPEAKER_MODEL_URL", _DEFAULT_MODEL_URL)
    with _model_lock:
        if os.path.exists(path) and os.path.getsize(path) > 1_000_000:
            return path
        try:
            import requests
            logger.info("[speaker_id] downloading speaker model → %s", path)
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            tmp = path + ".part"
            with requests.get(url, stream=True, timeout=120) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(chunk_size=65536):
                        f.write(chunk)
            os.replace(tmp, path)
            logger.info("[speaker_id] speaker model ready (%d bytes)", os.path.getsize(path))
            return path
        except Exception as e:  # noqa: BLE001
            logger.warning("[speaker_id] model download failed: %s", e)
            return None


def _get_extractor():
    """The embedding extractor, or None while it cannot be loaded (retried later)."""
    global _extractor, _extractor_retry_at, _extractor_backoff_s
    if _extractor is not None:
        return _extractor
    # A load in progress (a download can take minutes) is not waited on: the caller
    # hears «cannot check right now» instead of a stalled call.
    lock = _extractor_lock   # released as acquired, whatever the global names by then
    if not lock.acquire(blocking=False):
        return None
    try:
        if _extractor is not None or time.monotonic() < _extractor_retry_at:
            return _extractor
        try:
            import sherpa_onnx
            model = _ensure_model()
            if model:
                config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                    model=model, num_threads=1, provider="cpu"
                )
                _extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
                _extractor_backoff_s = _EXTRACTOR_RETRY_MIN_S
                logger.info("[speaker_id] embedding extractor ready (dim=%d)", _extractor.dim)
                return _extractor
        except Exception as e:  # noqa: BLE001
            logger.warning("[speaker_id] extractor init failed: %s", e)
        _extractor_retry_at = time.monotonic() + _extractor_backoff_s
        logger.warning("[speaker_id] no speaker model; trying again in %.0fs",
                       _extractor_backoff_s)
        _extractor_backoff_s = min(_extractor_backoff_s * 2, _EXTRACTOR_RETRY_MAX_S)
        return None
    finally:
        lock.release()


def can_verify() -> bool:
    """Whether a voice can be checked right now (the engine and its model are there)."""
    return is_available() and _get_extractor() is not None


def _pcm_to_float(pcm_bytes: bytes):
    """PCM 16-bit little-endian (16 kHz من اللوح) → numpy float32 في [-1, 1]."""
    import numpy as np
    if len(pcm_bytes) % 2:
        pcm_bytes = pcm_bytes[:-1]
    return np.frombuffer(pcm_bytes, dtype="<i2").astype("float32") / 32768.0


def _embed(pcm_bytes: bytes):
    """بصمة صوت مُطبَّعة من مقطع PCM، أو None."""
    return _embed_samples(_pcm_to_float(pcm_bytes))


def _embed_samples(samples):
    ext = _get_extractor()
    if ext is None:
        return None
    import numpy as np
    if samples.size < _MIN_SAMPLES:
        return None
    try:
        stream = ext.create_stream()
        stream.accept_waveform(sample_rate=16000, waveform=samples)
        stream.input_finished()
        if not ext.is_ready(stream):
            return None
        emb = np.asarray(ext.compute(stream), dtype="float32")
    except Exception as e:  # noqa: BLE001
        logger.warning("[speaker_id] embed failed: %s", e)
        return None
    return _normalize(emb)


def _normalize(vec):
    import numpy as np
    n = float(np.linalg.norm(vec))
    return vec / n if n > 0 else None


def _cosine(a, b) -> float:
    import numpy as np
    return float(np.dot(a, b))


# Each clip held against the mean of the others: one person's clips agree well above this; a
# clip of someone else, the TV or her own voice from her speaker does not. A print built from
# such a mix matches no one, the owner included.
_CLIP_AGREE_MIN = float(os.getenv("SANDY_ENROLL_AGREE", "0.3"))


def _agreeing(embeddings: list) -> Optional[list]:
    """The clips that sound like one person, or None when fewer than three of them do. Fewer
    than three clips (the laptop script can send two) are taken as they are."""
    import numpy as np
    if len(embeddings) < 3:
        return embeddings
    scores = []
    for i, emb in enumerate(embeddings):
        rest = _normalize(np.mean([e for j, e in enumerate(embeddings) if j != i], axis=0))
        scores.append(_cosine(emb, rest) if rest is not None else 0.0)
    logger.info("[speaker_id] enrollment clips agree with the others: %s",
                ", ".join(f"{x:.2f}" for x in scores))
    keep = [e for e, x in zip(embeddings, scores) if x >= _CLIP_AGREE_MIN]
    return keep if len(keep) >= 3 else None


def enroll_speaker(chat_id: int, pcm_samples: List[bytes]) -> Tuple[bool, int, str]:
    """يبني بصمة من متوسّط المقاطع ويخزّنها؛ يرجّع (تمّ؟، عدد المقاطع المقبولة، رسالة للمستخدم)."""
    if not is_available():
        return False, 0, lang.say("enroll_unavailable")
    if not pcm_samples:
        return False, 0, lang.say("enroll_nothing")
    if _get_extractor() is None:
        return False, 0, lang.say("enroll_no_model")

    import numpy as np
    embeddings = []
    for blob in pcm_samples:
        emb = _embed(blob)
        if emb is not None:
            embeddings.append(emb)

    if not embeddings:
        return False, 0, lang.say("enroll_unclear")
    embeddings = _agreeing(embeddings)
    if embeddings is None:
        return False, 0, lang.say("enroll_mixed")

    mean = _normalize(np.mean(embeddings, axis=0))
    if mean is None:
        return False, 0, lang.say("enroll_broken")
    if not _save_profile(chat_id, mean.astype("float32").tobytes(), len(embeddings)):
        return False, 0, lang.say("enroll_not_saved")
    return True, len(embeddings), lang.say("enroll_done", n=len(embeddings))


# ── Learning the owner's voice from the robot itself ─────────────────────────
# The print must come from the mic it will be checked against: one made on a laptop
# never matched the robot. The app starts it; the next robot turns are the clips.
_ENROLL_COLL = "sandy_voice_enroll"
ENROLL_CLIPS = 5
_ENROLL_WINDOW = timedelta(minutes=15)
# A clip shorter than three seconds (16 kHz, 16-bit: 32000 bytes a second) is too little voice
# to learn from. It was a second and a half until 20 Dec 2026, though the app tells him three.
_ENROLL_MIN_BYTES = 32000 * 3


# What a robot's call reads at every turn is kept this long in this process (the app runs one
# worker, `Procfile`); each write here drops it at once.
_KEPT_S = 60.0
_prints: Dict[str, Tuple[Any, float, Dict[str, Any]]] = {}      # user: (database, until, row)
_not_learning: Dict[str, Tuple[Any, float]] = {}


def _print_row(chat_id) -> Dict[str, Any]:
    """The owner's voiceprint row ({} when there is none). PyMongoError passes through."""
    db, key, now = get_db(), str(chat_id), time.monotonic()
    kept = _prints.get(key)
    if kept is None or kept[0] is not db or now >= kept[1]:
        kept = (db, now + _KEPT_S, db[_COLLECTION].find_one({"_id": key}, {"profile": 1}) or {})
        _prints[key] = kept
    return kept[2]


def start_enrollment(chat_id: str) -> bool:
    """The owner asked (from the app): the robot's next turns teach her their voice. False, and
    nothing is collected, when it could not be kept: with a broken key five clips were taken and
    only then refused."""
    db = get_db()
    if db is None or not chat_id or not can_save():
        return False
    db[_ENROLL_COLL].replace_one(
        {"_id": str(chat_id)},
        {"_id": str(chat_id), "until": datetime.now(timezone.utc) + _ENROLL_WINDOW, "clips": []},
        upsert=True)
    _not_learning.pop(str(chat_id), None)
    return True


def enrollment_progress(chat_id: str) -> Optional[int]:
    """Clips collected so far while learning is on, else None."""
    db = get_db()
    if db is None or not chat_id:
        return None
    doc = db[_ENROLL_COLL].find_one({"_id": str(chat_id)}, {"until": 1, "clips": 1})
    if not doc:
        return None
    until = doc.get("until")
    if until is not None and until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    if until is None or until < datetime.now(timezone.utc):
        db[_ENROLL_COLL].delete_one({"_id": str(chat_id)})   # raw voice is not kept
        return None
    return len(doc.get("clips") or [])


def add_enrollment_clip(chat_id: str, pcm: bytes) -> Optional[Tuple[bool, int, str]]:
    """One turn of the owner's voice. The result once the last clip is in, else None.
    The clips are deleted either way once the print is built."""
    db, now = get_db(), time.monotonic()
    kept = _not_learning.get(str(chat_id))
    if kept is not None and kept[0] is db and now < kept[1]:
        return None
    if enrollment_progress(chat_id) is None:
        _not_learning[str(chat_id)] = (db, now + _KEPT_S)
        return None
    if len(pcm) < _ENROLL_MIN_BYTES:
        return None
    from bson import Binary

    doc = db[_ENROLL_COLL].find_one_and_update(
        {"_id": str(chat_id)}, {"$push": {"clips": Binary(pcm)}},
        projection={"clips": 1}, return_document=True)
    clips = [bytes(c) for c in (doc or {}).get("clips") or []]
    if len(clips) < ENROLL_CLIPS:
        return None
    db[_ENROLL_COLL].delete_one({"_id": str(chat_id)})
    result = enroll_speaker(chat_id, clips)
    if result[0]:
        from app.utils.tenant_version import bump_for
        bump_for(str(chat_id))   # her instruction changes once she knows who is who
    return result


def verify_speaker(chat_id: int, pcm_bytes: bytes) -> Tuple[bool, float]:
    """(تطابق؟، درجة 0..1) مقابل البصمة المخزّنة."""
    if not is_available():
        return False, 0.0
    stored = get_profile_vector(chat_id)
    if stored is None:
        return False, 0.0
    emb = _embed(pcm_bytes)
    if emb is None:
        return False, 0.0
    score = _cosine(stored, emb)
    return score >= _MATCH_THRESHOLD, score


# Two people inside one turn sound, taken as a whole, like the one who talked more. So each
# second of it is held to the print as well. Measured on the real model with eight synthetic
# voices, clean and with noise: the owner's own seconds stayed above this nearly always, a
# guest's second under it unless the two voices are near twins.
_PART_THRESHOLD = float(os.getenv("SANDY_SPEAKER_PART", "0.28"))
_PART_SAMPLES = 16000
_FRAME = 320                       # 20 ms
_PAUSE_FRAMES = 10                 # a pause is cut to this: a second of quiet is no one's voice


def _without_pauses(samples):
    """The sound with its long pauses cut short. Quiet = near the turn's own quietest
    moments (the room's noise), and never as much as half its loud ones."""
    import numpy as np
    n = samples.size // _FRAME
    if n < 2:
        return samples
    frames = samples[: n * _FRAME].reshape(n, _FRAME)
    level = np.sqrt(np.mean(frames ** 2, axis=1))
    floor, loud = np.quantile(level, (0.05, 0.95))
    quiet = level < min(max(1.6 * floor, 0.1 * loud), 0.5 * loud)
    keep, run = [], 0
    for i, q in enumerate(quiet):
        run = run + 1 if q else 0
        if run <= _PAUSE_FRAMES:
            keep.append(i)
    return frames[keep].reshape(-1)


def another_voice(chat_id: int, pcm_bytes: bytes, last_only: bool = False) -> bool:
    """Whether some second of this turn is clearly not the owner's (``last_only``: its last
    second alone, the one who is talking now). For a turn that matched as a whole."""
    stored = get_profile_vector(chat_id)
    if stored is None:
        return False
    voice = _without_pauses(_pcm_to_float(pcm_bytes))
    last = max(0, voice.size - _PART_SAMPLES)
    starts = [last] if last_only else [last, *range(0, last, _PART_SAMPLES // 2)]
    for at in starts:
        emb = _embed_samples(voice[at: at + _PART_SAMPLES])
        if emb is not None and _cosine(stored, emb) < _PART_THRESHOLD:
            logger.info("[speaker_id] another voice in the turn, at %.1fs of %.1fs (%.2f)",
                        at / 16000, voice.size / 16000, _cosine(stored, emb))
            return True
    return False


def _get_fernet():
    global _fernet, _fernet_init
    if _fernet_init:
        return _fernet
    _fernet_init = True
    key = os.getenv("SANDY_BIO_KEY", "").strip()
    if not key:
        logger.warning("[speaker_id] SANDY_BIO_KEY غير مضبوط — بصمات الصوت غير مشفّرة")
        return None
    try:
        from cryptography.fernet import Fernet
        _fernet = Fernet(key.encode())
        logger.info("[speaker_id] voiceprint encryption enabled")
    except Exception as e:  # noqa: BLE001
        logger.error("[speaker_id] SANDY_BIO_KEY غير صالح — ما في حفظ ولا قراءة لبصمات الصوت: %s", e)
        _fernet = None
    return _fernet


def can_save() -> bool:
    """Whether a voiceprint can be stored and read: `SANDY_BIO_KEY` is there and is a key."""
    return _get_fernet() is not None


def _encode_profile(profile_bytes: bytes) -> Optional[str]:
    """Encrypted blob, or None: fails closed (base64 is not encryption, and a voiceprint is biometric)."""
    f = _get_fernet()
    if f is None:
        logger.error(
            "[speaker_id] SANDY_BIO_KEY مش متاح — رفضت أحفظ بصمة صوت بدون تشفير"
        )
        return None
    return _ENC_PREFIX + f.encrypt(profile_bytes).decode("ascii")


def _decode_profile(stored: str) -> Optional[bytes]:
    if not stored:
        return None
    try:
        if stored.startswith(_ENC_PREFIX):
            f = _get_fernet()
            if f is None:
                logger.warning("[speaker_id] بصمة مشفّرة بدون مفتاح متاح")
                return None
            return f.decrypt(stored[len(_ENC_PREFIX):].encode("ascii"))
        return base64.b64decode(stored.encode("ascii"))
    except Exception as e:  # noqa: BLE001
        logger.warning("[speaker_id] فشل فكّ بصمة الصوت: %s", e)
        return None


def _save_profile(chat_id: int, vector_bytes: bytes, n_samples: int) -> bool:
    """Store the voiceprint; returns whether it was actually stored (C10)."""
    if get_db() is None:
        logger.warning("[speaker_id] Mongo غير متاح — لم تُحفظ البصمة")
        return False
    blob = _encode_profile(vector_bytes)
    if blob is None:
        return False
    doc = {
        "_id": str(chat_id),
        "chat_id": chat_id,
        "profile": blob,
        "n_samples": n_samples,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    get_db()[_COLLECTION].replace_one({"_id": str(chat_id)}, doc, upsert=True)
    _prints.pop(str(chat_id), None)
    return True


def get_profile_vector(chat_id: int):
    """بصمة المالك كمتّجه numpy مُطبَّع، أو None."""
    if get_db() is None:
        return None
    try:
        doc = _print_row(chat_id)
    except Exception as e:  # noqa: BLE001
        logger.warning("[speaker_id] Mongo find failed: %s", e)
        return None
    if not doc or not doc.get("profile"):
        return None
    raw = _decode_profile(doc["profile"])
    if not raw:
        return None
    # Legacy plaintext row: re-encrypt it now that we have both halves.
    if not str(doc["profile"]).startswith(_ENC_PREFIX):
        upgraded = _encode_profile(raw)
        if upgraded:
            try:
                get_db()[_COLLECTION].update_one(
                    {"_id": str(chat_id)}, {"$set": {"profile": upgraded}}
                )
                _prints.pop(str(chat_id), None)
                logger.info("[speaker_id] voiceprint re-encrypted for %s", chat_id)
            except Exception as e:  # noqa: BLE001 — must not break the verification
                logger.warning("[speaker_id] voiceprint re-encrypt failed: %s", e)
    import numpy as np
    return np.frombuffer(raw, dtype="float32").copy()


def profile_state(chat_id) -> str:
    """What is on record for this owner, in one read: "none"; "ok" (a voiceprint that reads);
    "unreadable" (one is on record but cannot be decrypted or decoded, SANDY_BIO_KEY missing or
    changed since it was made: only teaching her the voice again replaces it); "error" (the
    lookup failed, so nothing is known: `has_profile` counts it as on record)."""
    if not chat_id or get_db() is None:
        return "none"
    try:
        doc = _print_row(chat_id)
    except PyMongoError as e:
        logger.warning("[speaker_id] voiceprint lookup failed: %s", e)
        return "error"
    if not doc or not doc.get("profile"):
        return "none"
    return "ok" if _decode_profile(doc["profile"]) else "unreadable"


def has_profile(chat_id: int) -> bool:
    """A voiceprint is on record, readable or not.

    A row this server cannot decrypt (SANDY_BIO_KEY missing or changed) or a read
    that failed still counts: the gate stays on and `verify_speaker` says no. Answering
    «none» there would switch the gate off and let anyone act as the owner."""
    if not chat_id or get_db() is None:
        return False
    try:
        doc = _print_row(chat_id)
    except PyMongoError as e:  # fail closed
        logger.warning("[speaker_id] voiceprint lookup failed, keeping the gate on: %s", e)
        return True
    return bool(doc and doc.get("profile"))
