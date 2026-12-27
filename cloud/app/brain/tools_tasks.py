"""The task tools: make one from talk, list, pause, resume, re-time and remove them.

A task is made at once and said as she understood it, with how to take it back («تراجعي»: it is a
schedule row, kept for undo); new words for one are put at once the same way. It may only read
and tell: its check is one of `tasks.READ_TOOLS`, its tools within `tasks.ALLOWED` (reads only:
that list is the guard). Words that ask for money, sending in his name, publishing or deleting
only make what she says add that a task never does them. The tools
are offered (`TASK_SCHEMAS`, `tools.openai_tools`) and answer only for an account with the
`tasks` switch on. Nothing here names a field of work: what to check and what is worth
telling are the user's own words.
"""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.blocks import tasks
from app.blocks.tasks import ALLOWED, READ_TOOLS, SWITCH
from app.brain import lang
from app.brain import when as W
from app.brain.ctx import TurnCtx, refused
from app.brain.matching import match_key, match_rows
from app.utils.time import USER_TZ

# Words that ask a task to act for him: pay, transfer, buy, send in his name, publish, delete.
# They are a question, not the guard: a task's tools only read (`tasks.ALLOWED`), so none of it
# can happen whatever it is told; with these words what she says of it says so. An Arabic one
# counts as a word's start («سدّديلي»), an English one whole, and a phrase as it is.
_ACTS_AR = ("ادفعي", "سددي", "حولي", "اشتري", "انشري", "احذفي", "امسحي", "شيلي", "باسمي",
            "نيابه عني", "ابعتي ايميل", "ابعتي رساله")
_ACTS_EN = ("pay", "pays", "paying", "buy", "purchase", "transfer", "transfers", "publish",
            "tweet", "delete", "remove", "send money", "on my behalf", "in my name", "post on",
            "post to", "post it", "send an email", "send email")

_S = {"type": "string"}
# How his results are emailed: set only from his words, never guessed (`tasks.clean_delivery`).
_HOW = {
    "notify_how": {"type": "string", "enum": [tasks.INSTANT, tasks.DAILY, tasks.EVERY],
                   "description": ("بس إذا هو حكاها: «فوراً كل ما يتغيّر» instant، «ملخص مرة باليوم "
                                   "الساعة…» daily، «بالكتير مرة كل كذا ساعة» every. ما حكى؟ خلّيها فاضية "
                                   "(only if he said it; leave it out otherwise)")},
    "notify_hours": {"type": "integer", "description": "لـ every: كل قديش ساعة"},
    "notify_at": {**_S, "description": "لـ daily: الساعة HH:MM بتوقيته"}}
_CHANGES = {"changes": {"type": "string", "enum": list(tasks.CHANGES), "description": (
    "شو التغيير المهم: كلامه أول؛ «إذا انضاف إشي»، «لما يزيد إشي جديد» new حتى لقائمة. ما حكى؟ new "
    "لأخبار وخلاصات (بلّغي عن الجديد بس)، all لقوائم وأسعار وحالات (إضافة وإزالة وتغيير). بدّه يوصله كل "
    "مرة («كل يوم ابعتيلي الطقس»، «خبريني قديش المجموع كل أسبوع») report، حتى لو ما تغيّر إشي (his words "
    "first: «if something is added» is new, even for a list; else new for news and feeds, all for "
    "lists, prices and states; report when he wants it sent every time, changed or not)")}}
_HOUR = {"at": {**_S, "description": ("لمهمة كل يوم أو أكتر: الساعة اللي بتشتغل وبتوصل فيها، HH:MM بتوقيته "
                                      "(«كل يوم الساعة ٨» = 08:00، «كل يوم الصبح» = 08:00)؛ أكتر من ساعة باليوم "
                                      "بمهمة وحدة وبينهم فاصلة («الساعة ٩ و٥ العصر» = 09:00,17:00): one task, "
                                      "never one per hour, so it never tells the same thing twice")}}
_ARGS = {"type": "object", "description": (
    "مدخلات check_tool، ثابتة. لـ page_read: {url}، أو {urls: […]} لأكتر من صفحة بنفس الطلب: "
    "one task reads them all, never one task per page")}
TASK_SCHEMAS: List[Dict[str, Any]] = [
    {"name": "task_create",
     "description": ("اعملي مهمة بتشتغل لحالها كل فترة («كل ساعة شوفي…»، «تابعي… وقلّيلي إذا…»، "
                     "«every hour check…», «track… and tell me if…»). check_tool أداة قراءة "
                     "بمدخلات ثابتة، الكود بيقارن نتيجتها كل مرة، وإنتِ بتشتغلي بس لما تتغيّر. "
                     "بتنحفظ هلّق وبتنقال؛ instructions و notify_when بكلامه هو وبلغته. "
                     "المهمة بتقرا وبتبلّغ بس: «ذكّريني قبل يومين» بمهمة هو رسالتها، مش تذكير "
                     "(«remind me» in a task is its message, never a reminder). "
                     "ما تسألي قبل: خمّني وهو بيصحّح (never ask first: guess, he corrects)."),
     "parameters": {"type": "object", "properties": {
         "title": {**_S, "description": "اسم قصير للمهمة بكلامه"},
         "instructions": {**_S, "description": "طلبه زي ما حكاه"},
         "every_minutes": {"type": "integer", "description": "كل قديش دقيقة («كل ساعة» = 60)"},
         **_HOUR,
         "check_tool": {"type": "string", "enum": list(READ_TOOLS),
                        "description": "شو بيفحص الكود كل مرة"},
         "check_args": _ARGS,
         "notify_when": {**_S, "description": ("شو بيستاهل تبليغ، بكلامه؛ مش امتى بيوصله: «فوراً» "
                                               "مكانها notify_how (what is worth telling, not how "
                                               "soon: «right away» is notify_how=instant)")},
         "tools": {"type": "array", "items": {"type": "string", "enum": list(ALLOWED)},
                   "description": "الأدوات اللي بتحتاجيها بالمهمة"},
         "urgent": {"type": "boolean", "description": "مستعجلة (ما بتستنى)"},
         **_HOW, **_CHANGES,
         "first_in_minutes": {"type": "integer", "description": "بعد قديش أول مرة (اختياري)"}},
         "required": ["title", "instructions", "every_minutes", "check_tool"]}},
    {"name": "task_list",
     "description": ("المهام اللي شغّالة أو موقّفة («شو المهام الشغّالة؟»)؛ مع id أو match_text: شو لقت هالمهمة "
                     "آخر مرات («شو لقت مهمة مستقل آخر مرة؟»)."),
     "parameters": {"type": "object", "properties": {
         "id": {"type": "string", "description": "id المهمة لنتايجها"},
         "match_text": {"type": "string", "description": "اسم المهمة بكلامه لنتايجها"}},
         "required": []}},
    {"name": "task_update",
     "description": ("وقّفي أو رجّعي أو غيّري وقت مهمة أو طريقة تبليغها أو شو بتعمل («وقّفيها»، "
                     "«خلّيها كل ساعتين»، «خلّيها الساعة ٨» (at)، «سمّيها…» (title)، «بلّغيني فوراً»، «ابعتيلي ملخص الساعة تسعة»، «خلّيها تتابع "
                     "الفضة بدل الدهب»: instructions بكلامه، ومعها check_tool و check_args الجداد)؛ "
                     "كل تغيير بينعمل هلّق. خدي الـ id من task_list، والاسم بس لو مش ظاهر."),
     "parameters": {"type": "object", "properties": {
         "id": _S, "match_text": {**_S, "description": "اسم المهمة كما سمّاها"},
         "pause": {"type": "boolean"}, "resume": {"type": "boolean"},
         "every_minutes": {"type": "integer"}, **_HOUR,
         "notify_when": {**_S, "description": "شو بيستاهل تبليغ، إذا تغيّر"},
         "title": {**_S, "description": "اسم جديد، بس إذا غيّره"},
         "instructions": {**_S, "description": ("بس إذا غيّر شو بتعمل المهمة، بكلامه الجديد؛ "
                                                  "للتوقيت أو التوقيف أو التبليغ لا تحطيها "
                                                  "(only when he changes what it does)")},
         "check_tool": {"type": "string", "enum": list(READ_TOOLS),
                        "description": "الفحص الجديد مع instructions الجديدة"},
         "check_args": _ARGS,
         "language": {"type": "string", "enum": [lang.AR, lang.EN],
                      "description": "لغة إيميلاتها ونتائجها، بس إذا طلب يغيّرها («خلّي إيميلاتها بالإنجليزي»)"},
         **_HOW, **_CHANGES}, "required": []}},
    {"name": "task_cancel", "description": ("احذفي مهمة من اللي بتشتغلي فيها لحالك (بتطلع بـ task_list) نهائياً، "
                                            "بس إذا قال احذف أو الغي («الغي مهمة مستقل»). عنصر بقائمة مهامه "
                                            "(«احذفي مهمة الجيم») هو list_delete، مش هون. «وقّفيها»، «pause it» "
                                            "مش حذف: هاد task_update مع pause. (Only a task you run on your "
                                            "own; a to-do item is list_delete.)"),
     "parameters": {"type": "object", "properties": {
         "id": _S, "match_text": {**_S, "description": "اسم المهمة كما سمّاها"}}, "required": []}},
]


def offered(user_id: str) -> bool:
    from app.utils import flags
    return flags.on(SWITCH, user_id)


def _span(n: int, unit: str) -> str:
    """«دقيقة»، «ساعتين»، «3 ساعات»، «12 ساعة»; «hour», «2 hours»."""
    size = "one" if n == 1 else "two" if n == 2 else "few" if n <= 10 else "many"
    return lang.say(f"span_{size}_{unit}", n=n)


def _every(minutes: int) -> str:
    """«كل دقيقة»، «كل ساعتين»، «كل يوم»; «every minute», «every 2 hours»."""
    minutes = max(int(minutes or 1), 1)
    if minutes % 1440 == 0:
        return lang.say("every_span", span=_span(minutes // 1440, "day"))
    if minutes % 60 == 0:
        return lang.say("every_span", span=_span(minutes // 60, "hour"))
    return lang.say("every_span", span=_span(minutes, "minute"))


def _when(every: int, at: str = "") -> str:
    """How often, and at what hour for one of whole days: «كل يوم الساعة ٨ الصبح»."""
    said = _every(every)
    if not at:
        return said
    hours = [lang.clock(*(int(x) for x in one.split(":"))) for one in at.split(",")]
    first = lang.say("sep").join(hours[:-1])
    return lang.say("every_at", every=said, at=lang.say("names_last", names=first, last=hours[-1]) if first else hours[0])


def _how(delivery: Dict[str, Any]) -> str:
    if delivery["mode"] == tasks.INSTANT:
        return lang.say("delivery_instant")
    if delivery["mode"] == tasks.DAILY:
        return lang.say("delivery_daily", at=delivery["at"])
    if delivery["hours"] == 1:
        return lang.say("delivery_hourly")
    return lang.say("delivery_hours", span=_span(delivery["hours"], "hour"))


def _what(changes: str, check: str) -> str:
    """Which changes it tells: what is new on a page or in a search (not what drops off it),
    what is added to a list or a table."""
    if changes == tasks.NEW and check not in ("page_read", "web_search"):
        return lang.say("task_changes_added")
    return lang.say(f"task_changes_{changes}")


def _how_after(delivery: Dict[str, Any], every: int, phrase: str = "task_how") -> str:
    """How he is told, after the line's «how often»; nothing when it says that again: a check
    every hour tells at most once an hour anyway («كل ساعة … بالكتير مرة بالساعة»), and one of
    whole days tells at its hour."""
    if delivery["mode"] == tasks.DAILY and every % tasks.DAY == 0:
        return ""
    if delivery["mode"] == tasks.EVERY and delivery["hours"] * 60 <= every:
        return ""
    return lang.say(phrase, how=_how(delivery))


# The way, read from his own words when the model left the field out: only what he said.
_NUMBERS = {"واحد": 1, "وحده": 1, "اتنين": 2, "تنتين": 2, "تلات": 3, "تلاته": 3, "ثلاث": 3,
            "ثلاثه": 3, "اربع": 4, "اربعه": 4, "خمس": 5, "خمسه": 5, "ست": 6, "سته": 6, "سبع": 7,
            "سبعه": 7, "تمن": 8, "تمانيه": 8, "ثمانيه": 8, "تسع": 9, "تسعه": 9, "عشر": 10, "عشره": 10,
            "حدعش": 11, "احدعش": 11, "اطنعش": 12, "اتنعش": 12,
            "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8,
            "nine": 9, "ten": 10, "eleven": 11, "twelve": 12}
# Longest first, so «تسعه» is not read as «تسع».
_N = r"(\d{1,2}|" + "|".join(sorted(_NUMBERS, key=len, reverse=True)) + r")"
_INSTANT = re.compile(r"\b(فورا|فورن|اول ما|right away|straight away|immediately|instantly|as soon as)\b")
_SUMMARY = re.compile(r"(ملخص|summary|digest|once a day|مره باليوم|مره كل يوم)")
_AT = re.compile(r"(?:الساعه|at)\s+" + _N + r"(?:[:.](\d{2}))?\s*(ونص|و نص|وربع|و ربع|الا ربع)?\s*"
                 r"(am|pm|الصبح|الصباح|صباحا|المسا|مسا|مساء|بالليل|الليل|العصر|الضهر|الظهر)?")
# Another hour said after it («و٥ العصر», «والساعة ٥», "and 5pm"): never «و١٠ دقايق».
_AND_AT = re.compile(r"\s*(?:[,،]\s*)?(?:و|and\s|(?<=[,،]))\s*(?=(?:الساعه|at)\s|" + _N + r"\S*\s*(?:ونص|وربع|الا ربع)?\s*"
                     r"(?:am|pm|ال?صب|صبا|ال?مسا|بالليل|الليل|العصر|ال?ضهر|الظهر))(?:(?:الساعه|at)\s+)?")
_PAST = {"ونص": 30, "وربع": 15, "الاربع": -15}
# Every day, and close after it the hour or the part of the day.
_EACH_DAY = re.compile(r"(كل يوم|يوميا|كل صبح|كل ليله|every day|daily|each day|every (?:morning|evening|night))"
                       r"(.*)", re.DOTALL)
# How far after «كل يوم» its hour is still its own.
NEAR = 25
_PART_HOURS = ((re.compile(r"(صبح|صباح|morning)"), "08:00"), (re.compile(r"(ضهر|ظهر|noon)"), "12:00"),
               (re.compile(r"(عصر|afternoon)"), "16:00"), (re.compile(r"(مسا|evening)"), "19:00"),
               (re.compile(r"(ليل|night)"), "21:00"))
_HOURS_ONLY = re.compile(r"(?:بالكتير|على الاكتر|at most|no more than)[^.؟?]*?(?:كل|every)\s+"
                         r"(?:" + _N + r"\s+)?(ساعتين|ساعات|ساعه|hours?)")


def _number(word: str) -> int:
    return int(word) if word.isdigit() else _NUMBERS[word]


def _bare(words: str) -> str:
    """His words with their marks and the letters written two ways taken off, as these read them."""
    text = " ".join(re.sub(r"[ًٌٍَُِّْـ]", "", str(words or "").lower()).split())
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي")):
        text = text.replace(a, b)
    return text


def _clock_in(text: str) -> str:
    """The hour bare words name («الساعه ٩ ونص المسا»), HH:MM, or ""."""
    return _clock_of(_AT.search(text))


def _clocks_in(text: str) -> str:
    """Every hour bare words name together («الساعه ٩ الصبح و٥ العصر»), as `tasks.clean_hours`
    writes them; "" when none, or the first is not near the start."""
    at = _AT.search(text)
    if not at or at.start() > NEAR:
        return ""
    hours, end = [_clock_of(at)], at.end()
    while True:
        more = _AND_AT.match(text, end)
        at = _AT.match("at " + text[more.end():]) if more else None
        if not at:
            return tasks.clean_hours([h for h in hours if h])
        hours.append(_clock_of(at))
        end = more.end() + at.end() - len("at ")


def _clock_of(at: Optional[re.Match]) -> str:
    if not at:
        return ""
    minutes = W.on_the_clock(_number(at[1]), at[4] or "") * 60 + int(at[2] or 0)
    minutes += _PAST.get((at[3] or "").replace(" ", ""), 0)
    return f"{minutes // 60:02d}:{minutes % 60:02d}" if 0 <= minutes < tasks.DAY else ""


def said_hour(words: str) -> str:
    """The hour «every day» comes with in his words, or its hours (`tasks.clean_hours`): said, or its
    part of the day; "" with neither."""
    found = _EACH_DAY.search(_bare(words))
    if not found:
        return ""
    near = found[1] + found[2][:NEAR]
    return _clocks_in(found[2]) or next((at for part, at in _PART_HOURS if part.search(near)), "")


def said_delivery(words: str) -> Optional[Dict[str, Any]]:
    """The way his words ask for, or None when they ask none (then the default holds)."""
    text = _bare(words)
    every = _HOURS_ONLY.search(text)
    if every:
        n = 2 if every[2] == "ساعتين" else _number(every[1]) if every[1] else 1
        return {"mode": tasks.EVERY, "hours": n}
    if _SUMMARY.search(text):
        at = _clock_in(text)
        if at:
            return {"mode": tasks.DAILY, "at": at}
    if _INSTANT.search(text):
        return {"mode": tasks.INSTANT}
    return None


# The words of the way he is told, taken out of what the task tells (they are its delivery).
_WAY_WORDS = re.compile(r"(?:\b(?:و?بلغيني|و?قليلي|و?نبهيني|tell me|notify me|let me know)\s+)?"
                        r"(?:\bفورا\b|\bفورن\b|right away|straight away|immediately|instantly)",
                        re.IGNORECASE)


def without_way(words: str) -> str:
    """``words`` without how he is told («وبلّغيني فوراً», «right away»)."""
    text = re.sub(r"[ًٌٍَُِّْـ]", "", str(words or ""))
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا")):
        text = text.replace(a, b)
    return " ".join(_WAY_WORDS.sub(" ", text).split()).strip(" ،,.")


def _delivery(args: Dict[str, Any]) -> Dict[str, Any]:
    """His way: the call's, else what his own words in the task ask for, else the default.
    ValueError when the call's cannot be read."""
    if args.get("notify_how"):
        return tasks.clean_delivery(args.get("notify_how"), args.get("notify_hours"), args.get("notify_at"))
    said = said_delivery(f"{args.get('instructions') or ''} . {args.get('notify_when') or ''}") or {}
    return tasks.clean_delivery(said.get("mode"), said.get("hours"), said.get("at"))


def edit_summary(row: Dict[str, Any], *, title: str, instructions: str, every: int,
                 delivery: Dict[str, Any]) -> str:
    """What a change of what a task does will be, shown by the Tasks screen before his button."""
    acts = _asks_to_act(f"{instructions} {(row.get('payload') or {}).get('notify_when') or ''}")
    at = delivery["at"] if delivery["mode"] == tasks.DAILY else tasks.hour_of(row)
    return lang.say("task_edit_confirm_reads_only" if acts else "task_edit_confirm", title=title,
                    every=_when(every, at if every % tasks.DAY == 0 else ""), instructions=instructions, how=_how(delivery))


_CHECK = (
    "A task Sandy runs on her own is checked by one read tool with fixed arguments, run by code "
    "each time and compared with the last run. Given the task's words, answer only JSON "
    '{"tool": ..., "args": {...}} with tool one of: web_search {"query"} for anything on the web; '
    'recall {"list", "project", "kind", "query"} for his own lists, notes and reminders; '
    'summarize {"period": "month", "focus": "expense"} for his spending; weather {"city"}; device_state {}. '
    "Keep his words for the query.")


def derive_check(instructions: str, user_id: str) -> Optional[Dict[str, Any]]:
    """The check new words need (the Tasks screen has no model of its own): one read tool and
    its arguments, or None when none could be read from the answer."""
    import json

    from app.brain import background
    try:
        resp = background.call("task_check", [{"role": "system", "content": _CHECK},
                                              {"role": "user", "content": instructions}],
                               priority=background.DIRECT, user_id=user_id, max_tokens=150,
                               temperature=0, response_format={"type": "json_object"})
        found = json.loads(resp.choices[0].message.content or "")
    except (ValueError, OSError, RuntimeError, AttributeError, IndexError):
        return None
    tool, args = (found.get("tool"), found.get("args")) if isinstance(found, dict) else (None, None)
    if tool not in READ_TOOLS or not isinstance(args, dict):
        return None
    return kept_check(tool, args, user_id)


def kept_check(tool: str, args: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
    """A check from the Tasks screen as a task keeps it: a table's by its ids (as by talk,
    `_table_check`), or None when its tool is not his to use or it could read nothing (`checked`)."""
    if _check_allowed(tool, user_id):
        return None
    found = checked(tool, {"check_args": args}, TurnCtx(user_id=user_id))
    return None if "refused" in found else {"tool": tool, "args": found["args"]}


def _check_allowed(tool: str, user_id: str) -> Optional[str]:
    """Why this account may not check with ``tool``; None when it may (a page read needs the
    browser's switch)."""
    from app.brain import tools_browser, tools_tables
    if tool == "page_read" and not tools_browser.offered(user_id):
        return "page_read needs the browser, which is not on for this account: use web_search"
    if tool == "table_query" and not tools_tables.offered(user_id):
        return "table_query needs his tables, which are not on for this account: use recall"
    return None


def _table_check(check: str, args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """A check on a table as it is kept (`tools_tables.task_check`: its id, its fields' ids), or
    {"refused": …} when the table is not his (nor waiting for the same yes)."""
    if check != "table_query":
        return {"args": dict(args.get("check_args") or {})}
    from app.blocks.table_fields import TableError
    from app.brain import tools_tables
    try:
        return {"args": tools_tables.task_check(args.get("check_args"), ctx)}
    except TableError as exc:
        return {"refused": refused(f"{exc.code}: a table to check must exist, or be made by "
                                   "table_create in this same turn first", reply=exc.message())}


def _minutes(value: Any) -> Optional[int]:
    try:
        minutes = int(value)
    except (TypeError, ValueError):
        return None
    return minutes if minutes > 0 else None


def _asks_to_act(words: str) -> bool:
    tokens = match_key(words).split()
    joined = f" {' '.join(tokens)} "
    for word in (*_ACTS_AR, *_ACTS_EN):
        key = match_key(word)
        if " " in key:
            if f" {key} " in joined:
                return True
        elif any(t == key or (word in _ACTS_AR and t.startswith(key)) for t in tokens):
            return True
    return False


# His words that watch for what is new (news, a feed, posts), not for every change.
_NEWS = re.compile(r"(اخبار|(?<!\w)(?:ال)?خبر(?!\w)|جديد|منشورات|مقالات|خلاصه|news|newest|latest|new posts|posts|stories|"
                   r"articles|feed|headlines|\bnew\b)", re.IGNORECASE)


# His words that ask for what is added only («بلّغيني إذا انضاف إشي»), and those that ask for
# more than that (taken away, changed): with only the first, a task tells what is new.
_ADDED = re.compile(r"(انضاف|ينضاف|بينضاف|تنضاف|بتنضاف|اضافه|اضافات|ضافو|"
                    r"\badded\b|\banything new\b|\bsomething new\b)", re.IGNORECASE)
_MORE = re.compile(r"(انشال|بينشال|ينشال|انحذف|انمسح|ازاله|حذف|شال|تغير|تغيير|نقص|خلص|"
                   r"remov|delet|\bgone\b|chang|\bdrops?\b|\bless\b|\bruns? (?:out|low))", re.IGNORECASE)


def _plain(words: str) -> str:
    return re.sub(r"[ًٌٍَُِّْـ]", "", words or "").replace("أ", "ا").replace("إ", "ا").replace("ة", "ه")


def said_changes(words: str) -> str:
    """The kind of change his words watch for, when Sandy left it out: new for news and feeds,
    else every change."""
    return tasks.NEW if _NEWS.search(_plain(words)) else tasks.ALL


def asks_added_only(words: str) -> bool:
    """His words ask to be told what is added, and nothing about what is taken away or changed."""
    plain = _plain(words)
    return bool(_ADDED.search(plain)) and not _MORE.search(plain)


# His words that ask for how things are, sent every day or week, with no condition on it.
_SENDS = re.compile(r"(ابع[تث]ي?لي|خبريني|ا?قو?ليلي|احكيلي|لخصي|اعطيني|عطيني|ملخص|تقرير|"
                    r"\b(?:send|tell|give|email) me\b|\bsummary\b|\breport\b)")
_REGULAR = re.compile(r"(كل (?:يوم|اسبوع|صبح|صباح|ليله|شهر)|يوميا|اسبوعيا|"
                      r"\bevery (?:day|week|morning|evening|night|month)\b|\bdaily\b|\bweekly\b)")
_ONLY_IF = re.compile(r"(?:\b(?:و?اذا|لما|لو|اول ما|كل ما|if|when|whenever|once)\b|تغير|يتغير|"
                      r"\bchang)")


def asks_report(words: str) -> bool:
    """His words ask for how things are, regularly, whether anything changed or not."""
    bare = _bare(words)
    return bool(_SENDS.search(bare) and _REGULAR.search(bare)) and not (
        _ONLY_IF.search(bare) or _NEWS.search(bare))


def _changes(args: Dict[str, Any]) -> str:
    """His words first: «إذا انضاف إشي» is new whatever the call said (9 Dec 2026: the model set
    all for a list watched for additions), «كل يوم ابعتيلي …» is a report; else the call's, else a
    guess from his words."""
    words = f"{args.get('instructions') or ''} {args.get('notify_when') or ''}"
    if asks_added_only(words):
        return tasks.NEW
    given = args.get("changes")
    whole_days = (_minutes(args.get("every_minutes")) or 1) % tasks.DAY == 0
    if given != tasks.NEW and whole_days and asks_report(words):
        return tasks.REPORT
    return given if given in tasks.CHANGES else said_changes(words)


def _said(args: Dict[str, Any], key: str) -> str:
    """A field of words; a list or an object is none."""
    value = args.get(key)
    return str(value).strip() if isinstance(value, (str, int, float)) else ""


def _yes(args: Dict[str, Any], key: str) -> bool:
    """A yes that is one: «no» or «maybe» sent as words is not."""
    return args.get(key) is True or str(args.get(key)).strip().lower() in ("true", "1", "yes")


def _hour(args: Dict[str, Any], every: int, delivery: Dict[str, Any]) -> str:
    """The hour a new task of whole days runs at, or its hours: the call's, its daily summary's, else
    what his words name; "" for none, and for one that runs more often. ValueError when unreadable."""
    if every % tasks.DAY:
        return ""
    at = tasks.clean_hours(args.get("at")) or (delivery["at"] if delivery["mode"] == tasks.DAILY else "")
    said = "" if args.get("first_in_minutes") else said_hour(_said(args, "instructions"))
    if at and not (tasks.several(said) and set(at.split(",")) <= set(said.split(","))):
        return at
    # None in the call, or one of the several he named: all of his are one task.
    return said


def _named_list(check: str, args: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Why a check on one of his lists, projects or kinds could read nothing: there is none by
    that name; None when it can. A project named as a list is put where it belongs."""
    if check != "recall":
        return None
    from app.blocks import items, kinds
    from app.brain.tools_recall import _route
    named, kind = str(args.get("list") or ""), str(args.get("kind") or "")
    if named and named != "project":
        if _route(None, named) != (None, named) or kinds.get_kind(kinds.LIST, named):
            return None
        args.update(list="project", project=named)
        named = "project"
        missing = "task_no_such_list"
    else:
        missing = "task_no_such_project"
    if named == "project":
        project = str(args.get("project") or "")
        his = {match_key(n.partition(":")[2]): n.partition(":")[2]
               for n in items.list_names() if n.startswith("project:")}
        if match_key(project) not in his:
            return refused("nothing of his has that name; his projects are listed, use one by its "
                           "name, or ask him where he keeps it", projects=list(his.values()),
                           reply=lang.say(missing, name=project))
        args["project"] = his[match_key(project)]
    elif kind and _route(kind, None) == (kind, None) and not any(
            kinds.get_kind(block, kind) for block in (kinds.LOG, kinds.LIST, kinds.SCHEDULE)):
        return refused("no such kind of record", reply=lang.say("task_no_such_kind", name=kind))
    return None


# Each run opens them all, one after another.
MAX_PAGES = 5


def checked(check: str, args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """A check as it is kept, {"args", "found": what it read now (`task_runner.first_read`)}, or {"refused": …} when
    it could read nothing, now or later: no such list, device or room, a bad address."""
    from app.brain import task_runner
    kept = _table_check(check, args, ctx)
    if "refused" in kept:
        return kept
    why = _named_list(check, kept["args"])
    if why:
        return {"refused": why}
    if check == "page_read":
        pages = tasks.pages_of(kept["args"])
        if len(pages) > MAX_PAGES:
            return {"refused": refused(f"one task reads at most {MAX_PAGES} pages",
                                       reply=lang.say("task_pages_at_most", n=lang.number(MAX_PAGES)))}
        kept["args"] = {"urls": pages} if len(pages) > 1 else {"url": "".join(pages)}
    try:
        return {**kept, "found": task_runner.first_read(check, kept["args"], ctx.user_id)}
    except task_runner.Unreadable as exc:
        return {"refused": refused(f"the check could read nothing, so it was not saved: {exc}",
                                   reply=exc.reply)}


def _twin(probe: Dict[str, Any], every: int, at: str, changes: str) -> Optional[Dict[str, Any]]:
    """The task he has that is this one: the same check, as often, at the same hour."""
    return next((r for r in _rows() if (r.get("payload") or {}).get("probe") == probe
                 and tasks.every_minutes(r) == every and tasks.changes_of(r) == changes
                 and (not at or tasks.hour_of(r) == at)), None)


def task_create(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("tasks are not on for this account")
    title, instructions = _said(args, "title"), _said(args, "instructions")
    every = _minutes(args.get("every_minutes"))
    check = str(args.get("check_tool") or "")
    allowed = [str(t) for t in args.get("tools") or [check]]
    if not title or not instructions or every is None:
        return refused("title, instructions and every_minutes (above zero) are needed")
    if check not in READ_TOOLS:
        return refused(f"check_tool must read: one of {list(READ_TOOLS)}")
    why = next(filter(None, (_check_allowed(t, ctx.user_id) for t in [check, *allowed])), None)
    if why:
        return refused(why)
    if any(t not in ALLOWED for t in allowed):
        return refused(f"a task only reads and tells: its tools are within {list(ALLOWED)}; "
                       "«remind me» in a task is its own message, not a reminder")
    try:
        delivery = _delivery(args)
        at = _hour(args, every, delivery)
    except ValueError as exc:
        return refused(f"notify_how: {exc}; leave it out if he did not say how")
    if at and delivery["mode"] == tasks.DAILY:
        delivery = tasks.at_its_hours(at)
    changes = _changes(args)
    skill, stop = _skill(args, ctx.user_id)
    if stop:
        return stop
    found = checked(check, args, ctx)
    if "refused" in found:
        return found["refused"]
    spec = {"instructions": instructions, "notify_when": without_way(_said(args, "notify_when")),
            "probe": {"tool": check, "args": found["args"]},
            "tools": list(dict.fromkeys([check, *allowed])), "lang": lang.current(),
            "urgent": _yes(args, "urgent"), "delivery": delivery, "changes": changes,
            **_worked_by(skill)}
    twin = _twin(spec["probe"], every, at, changes)
    if twin:
        return refused("he already has this task: to rename or change it call task_update with this "
                       "id", id=twin["id"], title=twin.get("text", ""),
                       reply=lang.say("task_same", title=twin.get("text", "")))
    # It was read once now (`checked`), so its next run is a whole interval away, or at its hour.
    first = _minutes(args.get("first_in_minutes"))
    first_at = W.now_utc() + timedelta(minutes=first) if first else tasks.first_run(every, at)
    if first and at:
        # The day it is to start, at its hour.
        day = first_at.astimezone(USER_TZ).replace(hour=0, minute=0, second=0, microsecond=0)
        first_at = tasks.first_run(tasks.DAY, at, max(day - timedelta(seconds=1), W.now_utc()))
    tid = tasks.add(title, spec, every_minutes=every, first_at=first_at, at=at)
    if not tid:
        return refused("not saved")
    from app.brain import task_diff, task_runner, tools_skills
    seen = task_runner.start(tid, ctx.user_id, found["found"])
    # Said as she understood it: how often, which changes, and how he is told.
    said = {"title": title, "every": _when(every, tasks.hour_of(tasks.get(tid) or {})),
            "what": _what(changes, check), "how": _how_after(delivery, every)}
    if seen is None:
        reply = lang.say("task_started_blind", **said)
    else:
        reply = lang.say("task_started", state=task_diff.describe(seen, lines=True), **said)
    # What it will not do, said with what it does: his words asked it to act, or a skill's steps
    # a task never takes.
    if _asks_to_act(f"{instructions} {_said(args, 'notify_when')}"):
        reply += " " + lang.say("task_reads_only")
    reply += tools_skills.task_cannot(skill, {"tools": allowed, "probe": {"tool": check}}, ctx.user_id)
    return {"ok": True, "id": tid, "reply": lang.with_undo(reply)}


def _skill(args: Dict[str, Any], user_id: str) -> Tuple[str, Optional[Dict[str, Any]]]:
    """(the skill a task works by, by name, "" for none or with skills off; the refusal when he
    has none by that name)."""
    from app.brain import tools_skills
    from app.features import skill_store
    named = _said(args, "skill")
    if not named or not tools_skills.offered(user_id):
        return "", None
    if skill_store.by_key(match_key(named)) is None:
        return "", refused("no skill has that name: skill_list says his; a new one is written with "
                           "skill_write first", reply=lang.say("task_skill_missing", name=named))
    return named, None


def _worked_by(skill: str) -> Dict[str, str]:
    """The skill as a task keeps it: its row, so it is still the one after it is renamed (what it
    says is read when the task runs); {} for none."""
    from app.features import skill_store
    return {"skill_key": match_key(skill),
            "skill_id": skill_store.by_key(match_key(skill))["_id"]} if skill else {}


def _rows() -> List[Dict[str, Any]]:
    return tasks.running()


# Results read back for one task: its newest, as the Tasks screen opens them.
MAX_RESULTS = 5


def task_list(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("tasks are not on for this account")
    if args.get("id") or args.get("match_text"):
        from app import notify
        one = _one(args)
        if "row" not in one:
            return one
        found = notify.of_task(one["row"]["id"], limit=MAX_RESULTS)
        return {"ok": True, "task": one["row"].get("text", ""),
                "results": [{"title": r.get("title", ""), "body": r.get("body", ""),
                             "at": W.local_text(r.get("at"))}
                            for r in found]}
    rows = _rows()
    if not rows:
        return {"ok": True, "tasks": [], "reply": lang.say("task_none")}
    listed = [{"id": r["id"], "title": r.get("text", ""), "every_minutes": tasks.every_minutes(r),
               "paused": r.get("status") == "paused", "delivery": tasks.how(r),
               **({"at": tasks.hour_of(r)} if tasks.hour_of(r) else {})} for r in rows]
    lines = [lang.say("task_row_paused" if t["paused"] else "task_row", title=t["title"],
                      every=_when(t["every_minutes"] or 1, t.get("at", "")),
                      how=_how_after(t["delivery"], t["every_minutes"] or 1, "task_row_how"))
             for t in listed]
    return {"ok": True, "tasks": listed, "reply": "\n".join(lines)}


def _one(args: Dict[str, Any]) -> Dict[str, Any]:
    rows = _rows()
    if args.get("id"):
        row = next((r for r in rows if r["id"] == str(args["id"])), None)
        return {"row": row} if row else refused("no task has that id", reply=lang.say("task_not_found"))
    picked = match_rows(str(args.get("match_text") or ""), [{**r, "text": r.get("text", "")} for r in rows])
    if picked["status"] == "matched" and picked.get("tier") != "fuzzy":
        return {"row": picked["row"]}
    if picked["status"] == "ambiguous":
        return refused("more than one task matches; ask which", matches=[
            {"id": r["id"], "title": r.get("text", "")} for r in picked["matches"]])
    return refused("no task you run on your own by that name; those you run are listed; a to-do item "
                   "on his lists is list_update or list_delete", running=[
                       {"id": r["id"], "title": r.get("text", "")} for r in rows], reply=lang.say("task_not_found"))


def _edits(row: Dict[str, Any], args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """The change his call asks for, read and checked whole before any of it is saved: the values
    `tasks.edit` takes, or {"refused": …}."""
    out: Dict[str, Any] = {}
    check = str(args.get("check_tool") or "")
    if check and check not in READ_TOOLS:
        return {"refused": refused(f"check_tool must read: one of {list(READ_TOOLS)}")}
    if check and _check_allowed(check, ctx.user_id):
        return {"refused": refused(_check_allowed(check, ctx.user_id))}
    if check:
        found = checked(check, args, ctx)
        if "refused" in found:
            return found
        out["probe"] = {"tool": check, "args": found["args"]}
    for field in ("title", "instructions"):
        if _said(args, field):
            out[field] = _said(args, field)
    if _said(args, "notify_when"):
        out["notify_when"] = without_way(_said(args, "notify_when"))
    skill, stop = _skill(args, ctx.user_id)
    if stop:
        return {"refused": stop}
    out.update(_worked_by(skill))
    every = _minutes(args.get("every_minutes"))
    if every:
        out["every"] = every
    try:
        if args.get("notify_how"):
            out["delivery"] = _delivery(args)
        at = tasks.clean_hours(args.get("at") or ("" if args.get("notify_how") else args.get("notify_at")))
    except ValueError as exc:
        return {"refused": refused(f"notify_how, at: {exc}")}
    if at and (every or tasks.every_minutes(row)) % tasks.DAY == 0:
        out["at"] = at
    elif at and "delivery" not in out:
        # One that checks more often than once a day has no hour: his summary does.
        out["delivery"] = tasks.at_its_hours(at)
    if args.get("language") in (lang.AR, lang.EN):
        out["language"] = args["language"]
    if args.get("changes") in tasks.CHANGES:
        out["changes"] = args["changes"]
    return out


def task_update(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("tasks are not on for this account")
    found = _one(args)
    if "row" not in found:
        return found
    row, said = found["row"], []
    change = _edits(row, args, ctx)
    if "refused" in change:
        return change["refused"]
    rewords = any(k in change for k in ("instructions", "title", "probe", "skill_key", "notify_when"))
    if change:
        tasks.edit(row["id"], **change)
    now = tasks.get(row["id"]) or row
    payload, title = now.get("payload") or {}, now.get("text", "")
    if rewords:
        # What it does changes: done at once, said, and undone by «تراجعي».
        from app.brain import tools_skills
        acts = _asks_to_act(f"{payload.get('instructions')} {payload.get('notify_when') or ''}")
        said.append(lang.say("task_edited", title=title, instructions=payload.get("instructions", ""))
                    + (" " + lang.say("task_reads_only") if acts else "")
                    + tools_skills.task_cannot(_said(args, "skill"), payload, ctx.user_id))
    if _yes(args, "pause"):
        tasks.pause(row["id"])
        said.append(lang.say("task_paused", title=title))
    if _yes(args, "resume"):
        tasks.resume(row["id"])
        said.append(lang.say("task_resumed", title=title))
    if "every" in change or "at" in change:
        said.append(lang.say("task_every", title=title,
                             every=_when(tasks.every_minutes(now), tasks.hour_of(now))))
    if "language" in change:
        said.append(lang.say("task_language", title=title,
                             language=lang.say(f"language_{change['language']}")))
    if "delivery" in change:
        said.append(lang.say("task_delivery", title=title, how=_how(tasks.how(now))))
    if "changes" in change:
        said.append(lang.say("task_changes", title=title, what=lang.say(f"task_changes_{change['changes']}")))
    if not said:
        return refused("say pause, resume, every_minutes, at, notify_how, changes, language or instructions",
                       reply=lang.say("nothing_changed"))
    reply = "\n".join(said)
    return {"ok": True, "changed": 1, "reply": lang.with_undo(reply) if rewords else reply}


# The words that ask for a task to be deleted; «وقّفيها», «pause it» are not among them.
_DELETE = re.compile(r"(احذف|امسح|الغي|شيل|بطل|delete|remove|cancel|get rid|drop)", re.IGNORECASE)


def task_cancel(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("tasks are not on for this account")
    words = re.sub(r"[ًٌٍَُِّْـ]", "", ctx.message or ctx.heard).replace("أ", "ا").replace("إ", "ا")
    if not _DELETE.search(words):
        # It deletes for good: only on his own words asking it (on the call, those heard),
        # never with none to go by.
        return refused("not deleted: he did not ask to delete it; to pause it call task_update "
                       "with pause")
    found = _one(args)
    if "row" not in found:
        return found
    if not tasks.remove(found["row"]["id"]):
        return refused("not removed")
    return {"ok": True, "changed": 1,
            "reply": lang.say("task_removed", title=found["row"].get("text", ""))}
