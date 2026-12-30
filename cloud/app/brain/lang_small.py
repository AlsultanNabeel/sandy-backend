"""Phrases of `lang` said when something asked for cannot be, with what to do about it; and counted
words, as they are said with their number (`counted`)."""

from typing import Optional, Sequence

PHRASES = {
    "nudge_no_question": {"ar": "ما في سؤال اليوم لتتخطّاه.", "en": "There's no question today to skip."},
    "rewind_kept_old": {"ar": "انتبه: الرسالة قديمة، فاللي ضفته أو غيّرته بالردود اللي انمسحت يمكن ضل بعضه زي ما هو. راجعه إذا بهمّك.",
                        "en": "Heads up: that message is old, so some of what I added or changed in the replies that are gone may still be there. Check it if it matters."},
    "table_name_taken": {"ar": "عندك جدول تاني اسمه «{name}». غيّر اسمه، وبعدها رجّع هاد.",
                         "en": "Another table is called «{name}» now. Rename it, then bring this one back."},
    "table_gone_for_good": {"ar": "هالجدول انمسح خالص، ما عاد بيرجع.", "en": "That table is gone for good."},
    "table_deleted_none": {"ar": "ما في جداول محذوفة.", "en": "There are no deleted tables."},
    "board_deleted_none": {"ar": "ما في صفحات محذوفة.", "en": "There are no deleted pages."},
    "board_name_taken": {"ar": "عندك صفحة تانية اسمها «{title}». غيّر اسمها، وبعدها رجّع هاي.",
                         "en": "Another page is called «{title}» now. Rename it, then bring this one back."},
    "board_gone_for_good": {"ar": "هالصفحة انمسحت خالص، ما عادت بترجع.", "en": "That page is gone for good."},
    "no_answer_now": {"ar": "ما قدرت أجاوبك هلّق: الخدمة اللي بفكّر فيها ما عم ترد، والخلل مش من عندك. جرّب كمان شوي.",
                      "en": "I can't answer right now: the service I think with isn't responding. It's not you. Try again in a bit."},
    "answering_several": {"ar": "عم جاوبك على كذا إشي سوا. استنى يخلص واحد منهم وجرّب كمان مرة.",
                          "en": "I'm already answering several things for you. Wait for one to finish, then try again."},
    "server_full": {"ar": "عندي ضغط هلّق، جرّب كمان مرة بعد شوي.",
                    "en": "I have a lot on my hands right now. Try again in a moment."},
    "read_aloud_failed": {"ar": "ما قدرت أقراها بصوت هلّق. جرّب كمان شوي.",
                          "en": "I couldn't read that aloud just now. Try again in a bit."},
    "quiet_needs_both": {"ar": "ساعات الهدوء بدها بداية ونهاية. من أي ساعة لأي ساعة؟",
                         "en": "Quiet hours need a start and an end. From when to when?"},
    "bad_switch": {"ar": "لازم يكون شغّال أو مطفي.", "en": "It has to be on or off."},
    "chat_needs_name": {"ar": "اكتب اسم للمحادثة.", "en": "Give the conversation a name."},
    "chat_missing": {"ar": "ما لقيت هالمحادثة.", "en": "I couldn't find that conversation."},
    "focus_bad_minutes": {"ar": "جلسة التركيز من دقيقة لـ٢٤٠ دقيقة. كم دقيقة بدك؟",
                          "en": "A focus session is 1 to 240 minutes. How many do you want?"},
    "scene_unknown": {"ar": "ما عرفت هاد المشهد. اللي عندك: {names}.", "en": "I don't know that scene. Yours are: {names}."},
    "scene_none": {"ar": "ما عندك مشاهد محفوظة لسا. قلّي شو بدك يصير فيه وبعمله.",
                   "en": "You have no saved scenes yet. Tell me what one should do and I'll make it."},
    "browse_busy": {"ar": "لسا عم بشتغل بالمتصفح على اللي طلبته قبل. بس يخلص ببلّش بهاد، أو قلّي أوقّفه.",
                    "en": "I'm still in the browser on what you asked for before. I can start this one when it's done, or tell me to stop that."},
    "fault_timeout": {"ar": "الصفحة طوّلت وما ردّت", "en": "the page took too long to answer"},
    "fault_browser": {"ar": "انقطع المتصفح", "en": "the browser dropped"},
    "fault_no_browser": {"ar": "المتصفح ما اشتغل", "en": "the browser did not start"},
    "skill_needs_name": {"ar": "المهارة بدها اسم. شو نسمّيها؟", "en": "The skill needs a name. What shall we call it?"},
    "skill_needs_description": {"ar": "المهارة بدها وصف بجملة: شو بتعمل؟", "en": "The skill needs a line that says what it does. What is it?"},
    "skill_needs_steps": {"ar": "المهارة بدها خطوة وحدة عالأقل. شو أعمل فيها بالترتيب؟",
                          "en": "The skill needs at least one step. What should I do in it, in order?"},
    "skill_long_name": {"ar": "اسم المهارة طويل، أكتر إشي {most} حرف. شو اسم أقصر؟",
                        "en": "The skill's name is too long: {most} letters at most. What's a shorter one?"},
    "skill_long_description": {"ar": "وصف المهارة طويل، أكتر إشي {most} حرف. احكيه بجملة أقصر؟",
                               "en": "The skill's description is too long: {most} letters at most. Can you say it shorter?"},
    "skill_long_steps": {"ar": "المهارة بتوسع {most} خطوة. بقسمها لمهارتين؟",
                         "en": "A skill holds {most} steps. Shall I split it into two?"},
    "skill_no_version": {"ar": "ما في نسخة {v}. الحالية هي نسخة {current}.", "en": "There's no version {v}. The current one is {current}."},
}

# One, two, a few (3 to 10), many (from 11 on), as Arabic counts; one and more, as English does.
_FORMS = {
    "task": (("مهمة وحدة", "مهمتين", "مهام", "مهمة"), ("task", "tasks")),
    "minute": (("دقيقة وحدة", "دقيقتين", "دقايق", "دقيقة"), ("minute", "minutes")),
}


def counted(n: int, word: str, arabic: bool, shown: str, forms: Optional[Sequence[str]] = None) -> str:
    """«مهمة وحدة», «مهمتين», «٣ مهام», «١١ مهمة»; "1 task", "3 tasks". ``shown`` is the number as it is
    written, ``forms`` the Arabic words of a dialect that counts otherwise."""
    (one, two, few, many), (single, several) = forms or _FORMS[word][0], _FORMS[word][1]
    if not arabic:
        return f"{shown} {single if n == 1 else several}"
    if n in (1, 2):
        return one if n == 1 else two
    return f"{shown} {few if 3 <= n % 100 <= 10 else many}"
