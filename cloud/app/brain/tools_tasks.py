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
from typing import Any, Dict, List, Optional

from app.blocks import tasks
from app.blocks.tasks import ALLOWED, READ_TOOLS, SWITCH
from app.brain import lang
from app.brain import when as W
from app.brain.ctx import TurnCtx, refused
from app.brain.matching import match_key, match_rows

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
    "لأخبار وخلاصات (بلّغي عن الجديد بس)، all لقوائم وأسعار وحالات (إضافة وإزالة وتغيير) (his words "
    "first: «if something is added» is new, even for a list; else new for news and feeds, all for "
    "lists, prices and states)")}}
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
         "check_tool": {"type": "string", "enum": list(READ_TOOLS),
                        "description": "شو بيفحص الكود كل مرة"},
         "check_args": {"type": "object", "description": "مدخلات check_tool، ثابتة"},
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
                     "«خلّيها كل ساعتين»، «بلّغيني فوراً»، «ابعتيلي ملخص الساعة تسعة»، «خلّيها تتابع "
                     "الفضة بدل الدهب»: instructions بكلامه، ومعها check_tool و check_args الجداد)؛ "
                     "كل تغيير بينعمل هلّق. خدي الـ id من task_list، والاسم بس لو مش ظاهر."),
     "parameters": {"type": "object", "properties": {
         "id": _S, "match_text": {**_S, "description": "اسم المهمة كما سمّاها"},
         "pause": {"type": "boolean"}, "resume": {"type": "boolean"},
         "every_minutes": {"type": "integer"},
         "title": {**_S, "description": "اسم جديد، بس إذا غيّره"},
         "instructions": {**_S, "description": ("بس إذا غيّر شو بتعمل المهمة، بكلامه الجديد؛ "
                                                  "للتوقيت أو التوقيف أو التبليغ لا تحطيها "
                                                  "(only when he changes what it does)")},
         "check_tool": {"type": "string", "enum": list(READ_TOOLS),
                        "description": "الفحص الجديد مع instructions الجديدة"},
         "check_args": {"type": "object", "description": "مدخلات check_tool الجديد، ثابتة"},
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
    every hour tells at most once an hour anyway («كل ساعة … بالكتير مرة بالساعة»)."""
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
_AT = re.compile(r"(?:الساعه|at)\s+" + _N + r"(?:[:.](\d{2}))?\s*(am|pm|الصبح|الصباح|صباحا|المسا|مسا|مساء|"
                 r"بالليل|الليل|العصر|الضهر|الظهر)?")
_HOURS_ONLY = re.compile(r"(?:بالكتير|على الاكتر|at most|no more than)[^.؟?]*?(?:كل|every)\s+"
                         r"(?:" + _N + r"\s+)?(ساعتين|ساعات|ساعه|hours?)")
_PM = ("pm", "المسا", "مسا", "مساء", "بالليل", "الليل", "العصر")


def _number(word: str) -> int:
    return int(word) if word.isdigit() else _NUMBERS[word]


def said_delivery(words: str) -> Optional[Dict[str, Any]]:
    """The way his words ask for, or None when they ask none (then the default holds)."""
    text = " ".join(re.sub(r"[ًٌٍَُِّْـ]", "", str(words or "").lower()).split())
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ة", "ه"), ("ى", "ي")):
        text = text.replace(a, b)
    every = _HOURS_ONLY.search(text)
    if every:
        n = 2 if every[2] == "ساعتين" else _number(every[1]) if every[1] else 1
        return {"mode": tasks.EVERY, "hours": n}
    if _SUMMARY.search(text):
        at = _AT.search(text)
        if at:
            hour, minute = _number(at[1]), int(at[2] or 0)
            if at[3] in _PM and hour < 12:
                hour += 12
            elif at[3] in ("am", "الصبح", "الصباح", "صباحا") and hour == 12:
                hour = 0
            if hour < 24:
                return {"mode": tasks.DAILY, "at": f"{hour:02d}:{minute:02d}"}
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
    return lang.say("task_edit_confirm_reads_only" if acts else "task_edit_confirm", title=title,
                    every=_every(every), instructions=instructions, how=_how(delivery))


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
    `_table_check`), or None when its tool is not his to use or its table or a field is not his."""
    if _check_allowed(tool, user_id):
        return None
    checked = _table_check(tool, {"check_args": args}, TurnCtx(user_id=user_id))
    return None if "refused" in checked else {"tool": tool, "args": checked["args"]}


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
    from app.blocks.tables import TableError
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
_NEWS = re.compile(r"(اخبار|خبر|جديد|منشورات|مقالات|خلاصه|news|newest|latest|new posts|posts|stories|"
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


def _changes(args: Dict[str, Any]) -> str:
    """His words first: «إذا انضاف إشي» is new whatever the call said (9 Dec 2026: the model set
    all for a list watched for additions); else the call's, else a guess from his words."""
    words = f"{args.get('instructions') or ''} {args.get('notify_when') or ''}"
    if asks_added_only(words):
        return tasks.NEW
    given = args.get("changes")
    return given if given in tasks.CHANGES else said_changes(words)


def task_create(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("tasks are not on for this account")
    title = str(args.get("title") or "").strip()
    instructions = str(args.get("instructions") or "").strip()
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
    except ValueError as exc:
        return refused(f"notify_how: {exc}; leave it out if he did not say how")
    changes = _changes(args)
    skill = _skill(args, ctx.user_id)
    checked = _table_check(check, args, ctx)
    if "refused" in checked:
        return checked["refused"]
    spec = {"instructions": instructions, "notify_when": without_way(str(args.get("notify_when") or "")),
            "probe": {"tool": check, "args": checked["args"]},
            "tools": list(dict.fromkeys([check, *allowed])), "lang": lang.current(),
            "urgent": bool(args.get("urgent")), "delivery": delivery, "changes": changes}
    if skill:
        # Read when it runs, not now: the skill and its yes may be in this same turn.
        spec["skill_key"] = match_key(skill)
    # It runs once now (`task_runner.start`), so its next run is a whole interval away.
    first = _minutes(args.get("first_in_minutes"))
    tid = tasks.add(title, spec, every_minutes=every,
                    first_at=W.now_utc() + timedelta(minutes=first or every))
    if not tid:
        return refused("not saved")
    from app.brain import task_diff, task_runner, tools_skills
    found = task_runner.start(tid, ctx.user_id)
    # Said as she understood it: how often, which changes, and how he is told.
    said = {"title": title, "every": _every(every), "what": _what(changes, check),
            "how": _how_after(delivery, every)}
    if found is None:
        reply = lang.say("task_started_blind", **said)
    else:
        reply = lang.say("task_started", state=task_diff.describe(found, lines=True), **said)
    # What it will not do, said with what it does: his words asked it to act, or a skill's steps
    # a task never takes.
    if _asks_to_act(f"{instructions} {args.get('notify_when') or ''}"):
        reply += " " + lang.say("task_reads_only")
    reply += tools_skills.task_cannot(skill, {"tools": allowed, "probe": {"tool": check}}, ctx.user_id)
    return {"ok": True, "id": tid, "reply": lang.with_undo(reply)}


def _skill(args: Dict[str, Any], user_id: str) -> str:
    """The skill a task works by, by name, for an account with skills on; "" otherwise."""
    from app.brain import tools_skills
    named = str(args.get("skill") or "").strip()
    return named if named and tools_skills.offered(user_id) else ""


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
                             "at": r["at"].isoformat() if hasattr(r.get("at"), "isoformat") else ""}
                            for r in found]}
    rows = _rows()
    if not rows:
        return {"ok": True, "tasks": [], "reply": lang.say("task_none")}
    listed = [{"id": r["id"], "title": r.get("text", ""), "every_minutes": tasks.every_minutes(r),
               "paused": r.get("status") == "paused", "delivery": tasks.how(r)} for r in rows]
    lines = [lang.say("task_row_paused" if t["paused"] else "task_row", title=t["title"],
                      every=_every(t["every_minutes"] or 1),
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
    return refused("no task you run on your own by that name; a to-do item on his lists is "
                   "list_update or list_delete", reply=lang.say("task_not_found"))


def task_update(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("tasks are not on for this account")
    found = _one(args)
    if "row" not in found:
        return found
    row, said = found["row"], []
    skill = _skill(args, ctx.user_id)
    rewords = any(args.get(k) for k in ("instructions", "title", "check_tool")) or bool(skill)
    if rewords:
        # What it does changes: done at once, said, and undone by «تراجعي».
        check = str(args.get("check_tool") or "")
        if check and check not in READ_TOOLS:
            return refused(f"check_tool must read: one of {list(READ_TOOLS)}")
        if check and _check_allowed(check, ctx.user_id):
            return refused(_check_allowed(check, ctx.user_id))
        payload = row.get("payload") or {}
        title = str(args.get("title") or row.get("text") or "").strip()
        instructions = str(args.get("instructions") or payload.get("instructions") or "").strip()
        checked = _table_check(check, args, ctx)
        if "refused" in checked:
            return checked["refused"]
        from app.brain import tools_skills
        probe = {"tool": check, "args": checked["args"]} if check else None
        tasks.edit(row["id"], title=title, instructions=instructions, probe=probe,
                   skill_key=match_key(skill) if skill else None)
        acts = _asks_to_act(f"{instructions} {payload.get('notify_when') or ''}")
        said.append(lang.say("task_edited", title=title, instructions=instructions)
                    + (" " + lang.say("task_reads_only") if acts else "")
                    + tools_skills.task_cannot(skill, payload, ctx.user_id))
    if args.get("pause"):
        tasks.pause(row["id"])
        said.append(lang.say("task_paused", title=row.get("text", "")))
    if args.get("resume"):
        tasks.resume(row["id"])
        said.append(lang.say("task_resumed", title=row.get("text", "")))
    every = _minutes(args.get("every_minutes"))
    if every:
        tasks.set_every(row["id"], every)
        said.append(lang.say("task_every", title=row.get("text", ""), every=_every(every)))
    if args.get("language") in (lang.AR, lang.EN):
        tasks.edit(row["id"], language=args["language"])
        said.append(lang.say("task_language", title=row.get("text", ""),
                             language=lang.say(f"language_{args['language']}")))
    if args.get("notify_how"):
        try:
            delivery = _delivery(args)
        except ValueError as exc:
            return refused(f"notify_how: {exc}")
        tasks.set_delivery(row["id"], delivery)
        said.append(lang.say("task_delivery", title=row.get("text", ""), how=_how(delivery)))
    if args.get("changes") in tasks.CHANGES:
        tasks.edit(row["id"], changes=args["changes"])
        said.append(lang.say("task_changes", title=row.get("text", ""),
                             what=lang.say(f"task_changes_{args['changes']}")))
    if not said:
        return refused("say pause, resume, every_minutes, notify_how, changes, language or instructions",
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
