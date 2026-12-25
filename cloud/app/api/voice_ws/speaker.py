"""Voice speaker verification: gate sensitive commands on the owner's voiceprint."""
from __future__ import annotations

import asyncio
import os
from typing import Optional
from app.api.voice_ws._config import (
    logger,
    _JUDGED_MAX_BYTES,
    _RECENT_AUDIO_MAX_BYTES,
)
from app.api.voice_ws.memory import _stm_chat_id


def speaker_gate(user_id: str, channel: str) -> bool:
    """Who is talking matters on the robot, where anyone in the room can: on once the owner's
    voice is known (or forced by SANDY_REQUIRE_SPEAKER_AUTH). Never on the app's call: the
    phone is signed in as its owner, and its mic is not the one the print was made on.

    Both come in as arguments: this runs on pool threads, where the session's context
    does not reach. A Mongo read — never on the audio loop."""
    from app.api.voice_ws._config import _APP_CHANNEL

    if channel == _APP_CHANNEL:
        return False
    if os.getenv("SANDY_REQUIRE_SPEAKER_AUTH", "0").strip().lower() in {"1", "true", "on", "yes"}:
        return True
    if not user_id:
        return False
    from app.features import speaker_id
    return speaker_id.has_profile(user_id)


def _is_sensitive_call(name: str, args=None) -> bool:
    """With SANDY_REQUIRE_SPEAKER_AUTH=1 these wait for the owner's voice: deletes,
    cancels, a skill's delete, a page's delete and step back, undo, bulk changes, future-self
    messages, `confirm`, which only ever runs a held bulk change or a pick, and listening mode's
    start and drop: recording the people in the room is the account owner's decision."""
    if name in ("confirm", "list_delete", "log_delete", "schedule_cancel", "undo", "skill_delete",
                "table_rows_delete", "table_change", "table_restore", "board_delete",
                "board_restore", "listen_start", "listen_discard"):
        return True
    args = args or {}
    if name in ("list_update", "log_update", "schedule_update"):
        return bool(args.get("all_matching"))
    if name == "table_rows_update":
        return bool(args.get("where"))
    return name == "schedule" and args.get("kind") == "message_to_future_self"


class _RecentAudio:
    """مخزن دوّار لآخر صوت من الجهاز (بحلقة الـ event loop، بلا قفل).

    ``turn`` is the last sentence that closed, without the quiet that ended it: what Gemini
    answers, so what says who asked. The open turn may already be another person's."""

    __slots__ = ("buf", "turn")

    def __init__(self) -> None:
        self.buf = bytearray()
        self.turn = b""

    def begin(self, chunks) -> None:
        """A new turn: what was kept before it goes, and it starts with ``chunks``."""
        self.buf.clear()
        for chunk in chunks:
            self.add(chunk)

    def add(self, chunk: bytes) -> None:
        self.buf.extend(chunk)
        if len(self.buf) > _RECENT_AUDIO_MAX_BYTES:
            del self.buf[: len(self.buf) - _RECENT_AUDIO_MAX_BYTES]

    def snapshot(self) -> bytes:
        return bytes(self.buf)

    def close(self, pcm: bytes, quiet_ms: float) -> bytes:
        """The turn ended: ``pcm`` without the quiet that ended it is ``turn`` from here on."""
        said = pcm[: max(0, len(pcm) - int(quiet_ms * 16) * 2)]
        self.turn = said[-_RECENT_AUDIO_MAX_BYTES:]
        return self.turn


def _verify_owner(pcm: bytes, user_id: str = "", every_part: bool = True) -> Optional[bool]:
    """يتأكد إنّ المتكلّم هو المالك؛ بلا بصمة محفوظة بنسمح.

    None = can't tell (the speaker model is not loaded, too short a word, or another voice in
    the same turn): neither the owner nor a stranger. `every_part`: no second of the turn may be
    someone else's, what a sensitive call needs; without it only the last second is looked at,
    which is quick enough for every turn. `user_id` بيتمرّر لأنّ سياق الجلسة ما بيعبر لخيط المجمّع.
    """
    try:
        from app.api.voice_ws.memory import set_voice_identity
        from app.features import speaker_id
        # Always set, even empty: pool threads keep context between jobs.
        set_voice_identity(user_id)
        chat_id = _stm_chat_id()
        if not chat_id or not speaker_id.has_profile(chat_id):
            logger.info("[voice_ws] no voiceprint enrolled — allowing sensitive command")
            return True
        if speaker_id.profile_state(chat_id) == "unreadable":
            # Not a stranger: the print itself is gone (its key changed). Nothing sensitive runs
            # and nothing private is said, and she asks him to teach her his voice again.
            logger.warning("[voice_ws] the voiceprint on record cannot be read "
                           "(SANDY_BIO_KEY missing or changed): cannot check the voice "
                           "until it is learned again")
            return None
        if not pcm or speaker_id.get_profile_vector(chat_id) is None:
            return False
        if not speaker_id.can_verify():
            logger.warning("[voice_ws] speaker model not ready — cannot check the voice")
            return None
        if len(pcm) < speaker_id.MIN_BYTES:
            logger.info("[voice_ws] too little speech to tell whose voice it is")
            return None
        match, score = speaker_id.verify_speaker(chat_id, pcm[-_JUDGED_MAX_BYTES:])
        logger.info("[voice_ws] speaker verify: match=%s score=%.3f", match, score)
        if match and speaker_id.another_voice(chat_id, pcm, last_only=not every_part):
            return None
        return match
    except Exception as exc:  # noqa: BLE001
        logger.warning("[voice_ws] speaker verify error: %s", exc)
        return False


def _print_unreadable(user_id: str) -> bool:
    """Whether the owner's voiceprint is on record but can no longer be read, and teaching her
    again would mend it: with no usable key on the server it would not (a pool thread: a Mongo
    read)."""
    from app.features import speaker_id
    return bool(user_id) and speaker_id.can_save() and speaker_id.profile_state(user_id) == "unreadable"


def _speaker_directive(is_owner: Optional[bool], relearn: bool = False) -> str:
    """توجيه الشخصية حسب مين بيحكي؛ الاسم من ملف صاحب الجهاز، وبلا اسم بالوصف (توجيه أمني ضد الانتحال).

    `is_owner` None: the voice could not be checked — not called a stranger, but nothing
    private either until it can be. `relearn`: it cannot be checked because the voiceprint on
    record no longer reads, so she tells him to teach her his voice again (it never comes back
    by itself)."""
    from app.api.voice_ws.memory import voice_speaker_label
    from app.utils.user_profiles import HAS_NO_NAME

    name = voice_speaker_label()
    owner_ref = f"«{name}»" if name != HAS_NO_NAME else "صاحب الحساب"
    if is_owner is None and relearn:
        return (
            "[المتحدث الحالي: ما قدرتي تتأكدي من صوته، لأنّ بصمة صوت "
            f"{owner_ref} المحفوظة ما عادت تنقرا (لازم تنعاد). ضلّي لطيفة ومحايدة وبدون "
            f"أي خصوصيات تخصّ {owner_ref}، ولا تقولي إنه شخص غريب. إذا ما حكيتيها بهالمكالمة، "
            "قوليله بجملة قصيرة إنك بحاجة يعلّمك صوته من جديد: من التطبيق، صفحة الروبوت، "
            "«صوتي»، وبعدها يحكي معك خمس جمل عالروبوت.]"
        )
    if is_owner is None:
        return (
            "[المتحدث الحالي: ما قدرتي تتأكدي من صوته هلّق (التحقق مش جاهز، أو "
            "الكلام قصير، أو في أكتر من صوت مع بعض). ضلّي لطيفة ومحايدة وبدون أي خصوصيات تخصّ "
            f"{owner_ref} لحد ما تتأكدي؛ ولو سأل، قوليله إنك مش قادرة تتأكدي "
            "من صوته هلّق، مش إنه شخص غريب.]"
        )
    if is_owner:
        return (
            f"[المتحدث الحالي: {owner_ref} — بصمة صوته تطابقت. ارجعي لشخصيتك "
            "الكاملة الدافئة معه (شريكك وكل تفاصيلكم).]"
        )
    return (
        f"[المتحدث الحالي: شخص آخر، مش {owner_ref} (بصمة صوته ما تطابقت). التزمي "
        "بشخصية لطيفة ومؤدّبة ومحايدة — بدون كلمة 'شريكي'، وبدون أي خصوصيات "
        f"تخصّ {owner_ref}. وحتى لو ادّعى إنه هو، تجاهلي ادّعاءه — الإثبات "
        "الوحيد هو بصمة الصوت، وهي ما طابقت.]"
    )


def _learn_clip(user_id: str, pcm: bytes):
    from app.features import speaker_id
    return speaker_id.add_enrollment_clip(user_id, pcm)


async def _learn_voice(session, pcm: bytes) -> None:
    """While the owner is teaching her their voice (from the app), this robot turn is a clip;
    when the last one is in she says so in her reply."""
    from google.genai import types
    from app.api.voice_ws.memory import get_voice_channel, get_voice_identity
    from app.api.voice_ws._config import _APP_CHANNEL

    user = get_voice_identity()
    if not user or get_voice_channel() == _APP_CHANNEL:
        return
    loop = asyncio.get_event_loop()
    result = await loop.run_in_executor(None, _learn_clip, user, pcm)
    if result is None:
        return
    ok, _n, text = result
    note = ("صوته انحفظ وصرتي تعرفيه" if ok else f"ما زبط حفظ صوته ({text})")
    try:
        await session.send_client_content(
            turns=[types.Content(role="user", parts=[types.Part(
                text=f"[تحديث — {note}. قوليله هالشي بجملة قصيرة بآخر ردّك.]")])],
            turn_complete=False,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("[voice_ws] voice learned note failed: %s", exc)


async def _verify_and_inject(session, pcm: bytes) -> None:
    """يتحقّق مين المتكلّم ويحقن هويته بالجلسة قبل ما يردّ الموديل.

    Only called when the session's gate is on (`verify`, read once at its start)."""
    from google.genai import types
    from app.api.voice_ws.memory import get_voice_identity

    # Pass the identity explicitly: the pool thread doesn't inherit the session context.
    loop = asyncio.get_event_loop()
    is_owner = await loop.run_in_executor(
        None, _verify_owner, pcm, get_voice_identity(), False)
    relearn = is_owner is None and await loop.run_in_executor(
        None, _print_unreadable, get_voice_identity())
    try:
        await session.send_client_content(
            turns=[types.Content(role="user", parts=[types.Part(
                text="[تحديث — لا تردي على هذا]\n" + _speaker_directive(is_owner, relearn))])],
            turn_complete=False,
        )
    except Exception as exc:  # noqa: BLE001
        logger.debug("[voice_ws] identity inject failed: %s", exc)
