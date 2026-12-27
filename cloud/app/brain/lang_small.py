"""Phrases of `lang` said when something asked for cannot be, with what to do about it; and counted
words, as they are said with their number (`counted`)."""

PHRASES = {
    "no_answer_now": {"ar": "ما قدرت أجاوبك هلّق: الخدمة اللي بفكّر فيها ما عم ترد، والخلل مش من عندك. جرّب كمان شوي.",
                      "en": "I can't answer right now: the service I think with isn't responding. It's not you. Try again in a bit."},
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
}

# One, two, a few (3 to 10), many (from 11 on), as Arabic counts; one and more, as English does.
_FORMS = {
    "task": (("مهمة وحدة", "مهمتين", "مهام", "مهمة"), ("task", "tasks")),
    "minute": (("دقيقة وحدة", "دقيقتين", "دقايق", "دقيقة"), ("minute", "minutes")),
}


def counted(n: int, word: str, arabic: bool, shown: str) -> str:
    """«مهمة وحدة», «مهمتين», «٣ مهام», «١١ مهمة»; "1 task", "3 tasks". ``shown`` is the number as it is written."""
    (one, two, few, many), (single, several) = _FORMS[word]
    if not arabic:
        return f"{shown} {single if n == 1 else several}"
    if n in (1, 2):
        return one if n == 1 else two
    return f"{shown} {few if 3 <= n % 100 <= 10 else many}"
