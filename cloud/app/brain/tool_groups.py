"""Which of the chat's tools a turn sends the model: the everyday core, the groups the message
points at, and `more_tools` for the rest (Dec 2026 audit).

Why: every step of a chat turn sent all 88 tools, about 77k characters (~20k tokens), before
the model read a word of his message, and most turns use one or two everyday tools. Now a step
is sent `CORE` (the everyday tools, and those the model reaches for unasked: a person he
names, a rule he gives, a notebook to open, a stop), every group a word of the message points
at (`GROUPS`), every group this conversation used in the last `KEPT_S`, and `more_tools`,
which loads any other group for the rest of the turn. So no tool is out of reach: a missed
word costs one step, never the feature (`test_tool_groups` holds every offered tool to a
group).

The provider's prompt cache reuses a prompt only up to the first byte that changed, tools
first (H1, `test_prompt_cache_prefix`). So the core goes first, in a fixed order, and a turn that
points at no group sends the same bytes every time; a turn that adds a group reads the rest of
its prompt uncached once, and keeping the group for the conversation keeps its next turns the
same bytes as that one.

What is offered at all is still `tools.openai_tools` (the switches); this only picks from it.
A voice call and the robot keep the whole list: the live model's tools are fixed when its
session opens (`brain/voice.py`). A task's or a job's own run picks its tools by name
(`task_runner`, `job_runner`).
"""

from __future__ import annotations

import re
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

MORE = "more_tools"

# How long a group this conversation used stays sent: «وكمان صف» after a table turn needs the
# table tools without a word that says so.
KEPT_S = 15 * 60

CORE = frozenset({
    "remember", "recall", "list_add", "list_update", "list_delete", "log_update", "log_delete",
    "schedule", "schedule_update", "schedule_cancel", "undo", "summarize", "weather",
    "web_search", "image", "device_control", "device_state", "scene_apply", "day_brief",
    # Used unasked, so no word of his would point at them: a person he names, a remark that
    # becomes a rule, the notebook opened before the work it covers, a stop.
    "person_note", "person_recall", "person_forget", "rule_save", "skill_open", "skill_list",
    "stop_everything", "resume_everything",
})

# name: (what it holds, for `more_tools`; its tools; the words that send it with the step).
# Words match at a word's start, so «جدول» finds «جدولي» and «بالجدول» does not: both spellings
# with the usual prefixes are listed where they matter.
GROUPS: Dict[str, Tuple[str, Tuple[str, ...], Tuple[str, ...]]] = {
    "tasks": ("مهام بتشتغل لحالها كل فترة («تابعي…»، «نبّهيني إذا…»)، وشغل طويل بالخلفية؛ مش schedule، هداك لوقت واحد", (
        "task_create", "task_update", "task_cancel", "task_list", "work_later", "job_stop"), (
        "مهم", "المهم", "تابع", "راقب", "نبه", "نبّه", "خبرين", "خبريني", "بالخلفية",
        "كل يوم", "كل ساعة", "كل اسبوع", "كل أسبوع", "task", "monitor", "watch", "notify",
        "remind me when", "keep an eye", "background", "job", "every day", "every hour", "track",
        "tell me if", "let me know if")),
    "home": ("تعليم زر ريموت، تسمية جهاز أو نقله لغرفة أو حذفه، حفظ مشهد أو حذفه؛ مش device_control، هداك للتشغيل والإطفاء", (
        "scene_save", "scene_delete", "room_restore", "ir_remote", "device_manage"), (
        "مشهد", "ريموت", "مكيف", "المكيف", "تكييف", "تلفزيون", "التلفزيون", "جهاز", "الجهاز",
        "اجهز", "أجهز", "غرف", "الغرف", "ضو", "الضو", "ضوء", "لمب", "مروح", "المروح", "زر", "زرار",
        "scene", "remote", "tv", "device", "room", "light", "lamp", "fan", "button")),
    "tables": ("جداوله (إشي إله أكتر من خانة: سعر، كمية، تاريخ): إنشاء وصفوف وبحث ومجاميع وتصدير؛ مش list_add ولا recall ولا summarize لجدول", (
        "table_create", "table_change", "table_rows_add", "table_rows_update", "table_rows_delete",
        "table_query", "table_export", "table_list", "table_restore"), (
        "جدول", "الجدول", "بالجدول", "للجدول", "صف", "صفوف", "عمود", "اعمد", "أعمد", "تصدير",
        "صدر", "اكسل", "إكسل", "table", "row", "column", "export", "csv", "excel", "sheet")),
    "pages": ("صفحاته بالتطبيق (لوحة، رسم، أرقام من جداوله): إنشاء وتعديل وحذف", (
        "board_create", "board_change", "board_delete", "board_list", "board_restore"), (
        "صفح", "الصفح", "بصفح", "لوح", "اللوح", "page", "board", "dashboard")),
    "browser": ("رابط يتقرا، أو شغل على موقع (حجز، طلب، تعبية)، ودخوله للمواقع؛ مش web_search، هداك بحث عام", (
        "page_read", "page_browse", "page_fill", "fill_change", "fill_status", "browser_logins"), (
        "http", "www", "رابط", "الرابط", "لينك", "موقع", "الموقع", "احجز", "حجز", "الحجز", "اطلب",
        "عبي", "عبّي", "استمار", "فندق", "جوميا", "بوكينج", "دخول", "link", "site", "book",
        "order", "fill", "form", "hotel", "jumia", "login", "sign in")),
    "services": ("خدماته الخارجية الموصولة (جيت هاب، تقويم جوجل، وغيرها): قراءة منها وعمل إشي فيها، وقائمة خدمات بتنربط بضغطة لطلب بدّه حساب برا", (
        "services", "service_read", "service_act"), (
        "خدم", "الخدم", "اربط", "ربط", "موصول", "افصل", "جيت", "كيت هاب", "جوجل", "قوقل", "غوغل", "تقويم", "التقويم",
        "كالندر", "كلندر", "ريبو", "مستودع", "فيسبوك", "انستغرام", "انستقرام", "بفر", "انشر",
        "facebook", "instagram", "buffer", "service", "connect", "disconnect", "github", "google", "calendar",
        "repo", "issue", "pull request", "commit")),
    "skills": ("دفتر طرقها: كتابة طريقة وتعديلها وحذفها ورجوعها", (
        "skill_write", "skill_update", "skill_delete", "skill_rollback"), (
        "دفتر", "الدفتر", "طريق", "خطوات", "notebook", "skill", "steps")),
    "rules": ("قواعده إلها (عرضها، تعديلها، حذفها) وملخصه الأسبوعي؛ قاعدة جديدة rule_save موجودة", (
        "rule_update", "rule_delete", "rule_list", "weekly_summary_set"), (
        "قاعد", "القاعد", "قواعد", "ملخص", "rule", "weekly", "summary")),
    "photos": ("فاتورة أو وصل بصورة بتتسجّل مصروف؛ وألبوم صوره: بحث بالصور وقصصها («شو صار بالرحلة؟»)، حفظ صور بعتها، مجموعات، تعديل؛ مش recall ولا remember للصور", (
        "photos_find", "photo_keep", "photo_look", "photo_change", "photo_group_save",
        "photo_group_delete", "receipt_save"), (
        "صور", "الصور", "صورة", "الصورة", "صوره", "ألبوم", "البوم", "فاتور", "الفاتور",
        "هالفاتور", "فواتير", "الفواتير", "photo", "picture", "album", "receipt")),
    "radio": ("الراديو: محطة تتشغّل، وقف، صوته، مؤقّته", ("radio_play", "radio_control"), (
        "راديو", "الراديو", "محط", "اذاع", "إذاع", "قرآن", "قران", "اغان", "أغان", "اغني", "أغني",
        "موسيق", "صوت", "الصوت", "radio", "station", "music", "song", "quran", "fm", "volume")),
    "listen": ("جلسات الاستماع (اجتماع، محاضرة سمعتها بالمكالمة): شو انحكى، حفظ، مهام منها، حذف؛ مش recall", (
        "listen_save", "listen_tasks_add", "listen_sessions", "listen_discard"), (
        "استماع", "الاستماع", "سمعت", "جلس", "الجلس", "اجتماع", "الاجتماع", "محاضر", "listen",
        "session", "meeting", "lecture")),
    "robot": ("الروبوت نفسه: تحديثه، وجهها وحركاتها وهي فاضية، شو صار عنده، ترحيبها لما يرجع، عيد ميلاده", (
        "robot_update", "robot_events", "idle_moves", "face_move", "coming_home", "birthday_set"), (
        "روبوت", "الروبوت", "تحديث", "التحديث", "فيرموير", "وجه", "وجهك", "حرك", "تحرك", "راس",
        "راسك", "رأس", "عيد ميلاد", "رجعت", "وصلت", "ارجع", "رحب", "robot", "update", "firmware", "face", "move",
        "head", "birthday", "came home", "back home")),
    "self": ("حالها هي: قنواتها وقطعها وشو شغّال منها، شو بتقدر تعمل، وهل زبط اللي عملته وليش", (
        "self_state",), (
        # Not «حالك» alone: «كيف حالك» is a greeting, and a greeting keeps the prompt's cache.
        "قطعك", "القطع", "مايك", "المايك", "سماعت", "السماعة", "شاشتك", "رقبتك", "حساس", "الحساس",
        "قدراتك", "ادواتك", "أدواتك", "ميزاتك", "بتقدري", "بتعرفي تعملي", "شو بتعملي", "عن حالك", "عنك",
        "مين انت", "مين إنت", "شغالة", "شغّالة", "خربان", "معطل", "عطل", "زبط", "ليش ما زبط",
        "ليش ما عمل", "ليش ما شغل", "ليش ما نفذ", "what can you", "yourself", "your parts", "your tools",
        "your mic", "your speaker", "your screen", "your neck", "sensor", "are you working", "broken",
        "did it work", "did that work", "why didn't", "why did it", "failed")),
    "app": ("إعداداتها (لهجتها، ميزانيته، عملته، أي موديل بيرد، طول ردودها)، ترتيب شاشات التطبيق، الإشعارات، وقت التركيز؛ مش remember لإعداد", (
        "settings", "screen_layout", "notifications", "focus"), (
        "اعداد", "إعداد", "الاعداد", "الإعداد", "لهج", "ميزاني", "عملتي", "العملة", "عملة", "currency", "شاش", "الشاش", "الرئيسي", "ترتيب",
        "رتب", "اشعار", "إشعار", "الاشعار", "الإشعار", "تركيز", "ازعاج", "إزعاج", "setting",
        "موديل", "الموديل", "model", "ردودك", "اختصر", "أطول", "اطول", "أقصر", "اقصر", "طوّل",
        "طول", "replies", "answers", "shorter", "longer", "brief", "dialect", "budget", "screen", "home screen", "layout", "notification", "focus",
        "disturb",
        # A page of the app is one of these or one of his (`pages`): «حطي الطقس على صفحة اليوم».
        "صفح", "الصفح", "بصفح", "page", "widget", "ودجت")),
}

# The words before a group's word that still make it the same word: «و» «ب» «ل» «ف» «ك» «ال».
_PREFIX = r"(?:^|(?<=[\s\W])|(?<=[\s\W][وبلفك])|(?<=[\s\W]ال)|(?<=[\s\W][وبلفك]ال))"
_WORDS = {g: re.compile(_PREFIX + "(?:" + "|".join(re.escape(w) for w in words) + ")",
                        re.IGNORECASE)
          for g, (_what, _names, words) in GROUPS.items()}

# Words that ask for something only a tool does, for `asks`. Her verbs as he says them to her
# («ضيفي», «تضيفيلي», «وذكّريني»), and what is never answered from talk (the weather, a price).
# Past tense («ضفت», "I added") and her plain-talk verbs («احكيلي», «اشرحيلي», «ترجمي») are not here.
_DO_AR = (
    "ضيفي", "زيدي", "حطي", "سجلي", "ا?حذفي", "شيلي", "ا?مسحي", "ا?لغي", "فضي", "عدلي", "غيري",
    "ذكري?ني", "فكريني", "نبهيني", "خبريني اذا", "تابعي", "راقبي", "اجلي", "شغلي", "طفي", "وقفي",
    "سكري", "ا?فتحي", "علي الصوت", "وطي", "ا?رسمي", "دوريلي", "دوري (?:على|علي|لي|عن)", "ا?بحثي", "لاقيلي", "ا?حجزي",
    "ا?طلبيلي", "عبي", "ا?قري هال", "جهزي", "طبقي", "رتبي", "حركي", "حدثي", "تراجعي", "رجعي",
    "ثبتي", "صدري", "ا?حفظي", "ا?نسي")
# Asked of her, but plain talk as often («اعمليلي خطة»): these count beside a group's word.
_MAYBE_AR = ("ا?عملي", "ا?كتبي", "شوفي", "فرجيني", "ا?قري", "ا?عطيني", "هاتي", "خلي", "بدي", "كم", "وين")
_LOOK_AR = ("طقس", "الطقس", "سعر", "اسعار", "الاسعار", "صرفت", "تذكير", "جدول", "بجدول", "الجدول", "بالجدول", "للجدول",
            "راديو", "الراديو")
_DO_EN = (
    "add", "remind me", "delete", "remove", "cancel", "schedule", "undo", "turn (?:on|off|up|down|the)",
    "switch (?:on|off)", "search", "look up", "google", "draw", "play", "stop the", "track", "watch the",
    "notify me", "tell me (?:if|when)", "let me know (?:if|when)", "book me", "order me", "fill",
    "log", "rename", "move my", "clear", "empty", "restore")
_LOOK_EN = ("weather", "forecast", "price of", "prices?", "https?", "how much did i spend", "i spent")
_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ـ": ""})
_MARKS = re.compile("[\u064b-\u0652\u0670]")
# Past this a message is mostly pasted text or a story, and a word in it says little.
_ASKS_CHARS = 300
_ASKS = re.compile(
    # «ضيفي» with what is written onto it: «وضيفي», «تضيفيلي», «ضيفيها»; never inside a word.
    r"(?<!\w)[وف]?ت?(?:" + "|".join(_DO_AR) + r")(?:ي?ل(?:ي|نا|و|ها|هم))?(?:ها|ه|هم|ياه|ياها)?(?!\w)"
    r"|(?<!\w)(?:" + "|".join(_LOOK_AR) + r")(?!\w)"
    # An English verb opens the sentence, or follows how a request is put.
    r"|(?:^|[.!?,;\n]|\b(?:please|can you|could you|and|then|to|sandy))\s*(?:" + "|".join(_DO_EN) + r")\b"
    r"|\b(?:" + "|".join(_LOOK_EN) + r")\b", re.IGNORECASE)
_MAYBE = re.compile(
    r"(?<!\w)[وف]?ت?(?:" + "|".join(_MAYBE_AR) + r")(?:ي?ل(?:ي|نا))?(?!\w)"
    r"|(?:^|\b(?:please|can you|could you))\s*(?:make|show|find|save|set|change|what|which|how many)\b", re.IGNORECASE)

_kept: Dict[str, Tuple[float, Set[str]]] = {}
_kept_lock = threading.Lock()


def group_of(name: str) -> Optional[str]:
    for g, (_what, names, _words) in GROUPS.items():
        if name in names:
            return g
    return None


def pointed_at(message: str) -> Set[str]:
    """The groups a word of the message points at."""
    text = " " + (message or "") + " "
    return {g for g, rx in _WORDS.items() if rx.search(text)}


def asks(message: str) -> bool:
    """Whether the words of the message ask for what only a tool does, so the big model is
    asked at once (`router`). It names no tool and runs none: a word in a story costs the big
    model's answer to plain talk, a missed one costs the light step as before."""
    text = _MARKS.sub("", str(message or "")).translate(_FOLD).strip()
    if len(text) > _ASKS_CHARS:
        return False
    # About herself: an answer from the light model's head would stand («كل القطع شغالة», 25 Dec 2026).
    groups = pointed_at(message)
    return bool(_ASKS.search(text) or "self" in groups or (_MAYBE.search(text) and groups))


def _kept_for(thread_id: str) -> Set[str]:
    if not thread_id:
        return set()
    with _kept_lock:
        at, groups = _kept.get(thread_id, (0.0, set()))
        return set(groups) if time.monotonic() - at < KEPT_S else set()


def _keep(thread_id: str, groups: Iterable[str]) -> None:
    if not thread_id:
        return
    now = time.monotonic()
    with _kept_lock:
        for t in [t for t, (at, _g) in _kept.items() if now - at >= KEPT_S]:
            del _kept[t]
        _kept[thread_id] = (now, set(groups))


class Turn:
    """One chat turn's tools: `specs` for the next step, wider after `load`."""

    def __init__(self, offered: List[Dict[str, Any]], message: str, *, thread_id: str = "",
                 with_image: bool = False) -> None:
        self._offered = offered
        self._thread_id = thread_id
        self.groups = pointed_at(message) | _kept_for(thread_id) | ({"photos"} if with_image else set())

    def _name(self, spec: Dict[str, Any]) -> str:
        return spec["function"]["name"]

    def _left(self) -> List[str]:
        """The groups with an offered tool not sent yet, in `GROUPS` order."""
        have = {group_of(self._name(s)) for s in self._offered}
        return [g for g in GROUPS if g in have and g not in self.groups]

    @property
    def specs(self) -> List[Dict[str, Any]]:
        core = [s for s in self._offered if self._name(s) in CORE]
        more = [s for s in self._offered if group_of(self._name(s)) in self.groups]
        left = self._left()
        names = {self._name(s) for s in self._offered}
        return core + ([_more_spec(left, names)] if left else []) + more

    def load(self, group: Any) -> Dict[str, Any]:
        """`more_tools`'s answer: the group's tools are sent from the next step on."""
        if group not in GROUPS:
            return {"ok": False, "error": f"no group {group!r}", "groups": self._left()}
        self.groups.add(group)
        added = [self._name(s) for s in self._offered if group_of(self._name(s)) == group]
        return {"ok": True, "tools": added}

    def used(self, names: Iterable[str]) -> None:
        """Keep this turn's groups, and those of the tools it ran, for the conversation's next
        turns."""
        self.groups |= {g for g in (group_of(n) for n in names) if g}
        _keep(self._thread_id, self.groups)


def _more_spec(left: List[str], offered: Set[str]) -> Dict[str, Any]:
    """Every group not sent, by what it does, what near tool it is not, and its tools by name:
    with nothing but the core in front of it the model reached for the nearest core tool (a
    list for a table, a reminder for a check) instead of the one that does it."""
    listed = "\n".join(f"- {g}: {GROUPS[g][0]} ({', '.join(n for n in GROUPS[g][1] if n in offered)})"
                       for g in left)
    return {"type": "function", "function": {
        "name": MORE,
        "description": ("أدوات كمان مش مبعوتة هالمرة. قبل ما تستعملي أداة قريبة من طلبه، شوفي "
                        "إذا وحدة من هدول هي اللي بتعمله؛ إذا آه حمّلي مجموعتها هون، وبتوصلك "
                        f"بالخطوة الجاية:\n{listed}"),
        "parameters": {"type": "object", "properties": {
            "group": {"type": "string", "enum": left}}, "required": ["group"]}}}
