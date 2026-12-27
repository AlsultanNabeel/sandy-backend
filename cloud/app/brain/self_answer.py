"""A question about herself is answered from the live reading, and the code sees to it.

On 25 Dec 2026 «شو قطعك وشغالين؟» was answered «كل القطع شغالة» with the robot off: the tool
that reads it (`tools_self`) was sent, and the light model answered without calling it. The
prompt already said to call it; a rule the model can break is not a guarantee. So:

- `about` tells such a question by its words, a typo in them included, and which reading it needs;
- `reading` runs that reading before the model is asked and puts it in front of it;
- `stood` checks the reply against the reading: parts said to work that the reading does not call
  working are taken out, and the reading is said in the code's own words;
- on a call, which the live model answers by ear, `voice_note` sends her back to the reading
  when she answered such a question without it.

What the words miss is still the model's to ask (`self_state` is one of its tools).
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Optional, Set

from app.brain import lang
from app.brain.ctx import TurnCtx
from app.features import self_state as S

# Past this a message is mostly pasted text or a story, and a word in it says little.
_CHARS = 300
_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ـ": ""})
_MARKS = re.compile("[\u064b-\u0652\u0670]")


def _plain(text: str) -> str:
    out = _MARKS.sub("", str(text or "").lower().replace("’", "'")).translate(_FOLD)
    return re.sub(r"(.)\1{2,}", r"\1", out)


def _tokens(text: str) -> List[str]:
    """Its words, a joined «و» or «ف» taken off a word long enough to hold one."""
    words = re.findall(r"[ء-ي]+|[a-z']+", _plain(text))
    return [w[1:] if w[0] in "وف" and (len(w) > 4 or w[1:] in _ASK) else w for w in words]


def _slip(a: str, b: str) -> bool:
    """Whether ``a`` is ``b`` with one letter wrong, missing, added, or two swapped."""
    if a == b:
        return True
    if abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] or a[i + 1:] == b[i:] or a[i:] == b[i + 1:] or \
        (a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:])


def _near(words: Iterable[str], known: Set[str], ending: str = "") -> bool:
    """A word of ``known`` among ``words``, one slip allowed in a long one that keeps ``ending``
    (its last two letters may be swapped)."""
    return any(w in known or (len(w) >= 4 and ending in w[-2:]
                              and any(len(k) >= 4 and _slip(w, k) for k in known)) for w in words)


_ASK = {"شو", "ايش", "وش", "شنو", "ليش", "ليه", "هل", "وين", "كيف", "قديش", "اي", "مين", "متي", "احكيلي",
        "احكي", "خبريني", "قوليلي"}
# What she did, said to her: «عملتي», «عملتيه», «حذفتيها». The same verb without its «ي» is his own
# doing («عملت», «ضفته») and is never taken for a slip of it.
_DID = ("عمل", "سوي", "نفذ", "ضف", "اضف", "حذف", "مسح", "شل", "شغل", "طفي", "سجل", "غير", "عدل", "لغي",
        "حفظ", "بعت", "حطي", "ذكر", "رجع", "تراجع", "انجز", "خلص", "زبط", "ضبط")
_DID_HER = {v + "تي" + e for v in _DID for e in ("", "ه", "ها", "هم", "لي", "لنا")}
_DID_HIS = {v + "ت" + e for v in _DID for e in ("", "ه", "ها", "هم", "لي", "لنا")}
# One letter from hers, and words of their own: my family, my party, my job.
_NOT_DID = {"عيلتي", "حفلتي", "شغلتي"}
# «شو آخر شي عملته؟»: the last thing done, asked of her; «آخر» with its middle letter wrong too.
_LAST = re.compile(r"(?<!\w)ا\wر\s+(?:شي|اشي|شغله|حاجه|مره)\s+(?:انت[يه]?\s+)?(?:" + "|".join(_DID) + r")ت")
_WORKED = {"زبط", "زبطت", "ظبط", "ظبطت", "ضبط", "ضبطت"}
_WORKED_WORDS = 6
# Her own parts, named to her; and a part or the robot named with how it is.
_PARTS_HER = {"قطعك", "مايكك", "ميكروفونك", "سماعتك", "سماعاتك", "شاشتك", "رقبتك", "حساسك", "حساساتك",
              "محركك", "محركاتك", "ريموتك", "نسختك", "اصدارك", "اشارتك"}
# Her version, her signal, her remote, and whether anything of hers is broken, asked in other words.
_PARTS_SAID = re.compile(
    r"(?<!\w)(?:(?:اي|شو|ايش|رقم) (?:ال)?(?:نسخه|اصدار|فيرم ?وير)(?: عندك| فيك| انتي?|$|\?|؟)|(?:ال)?(?:نسخه|اصدار|ريموت|واي ?فاي|اشاره)\w* (?:تبعك|تاعك|تبعتك|عندك)"
    r"|(?:قديش|كيف|شو) (?:قوه |اشاره |وضع |حال )?(?:ال)?واي ?فاي(?:\s*[?؟]|\s*$)|(?:في|عندك) (?:شي|اشي) (?:خربان|معطل|مش شغال)|"
    r"(?:ال)?ريموت (?:شغال|خربان|معطل))(?!\w)|\b(?:your|what) (?:firmware |software )?version\b|\byour (?:firmware|wi-?fi|signal|remote)\b")
_PARTS = {"الروبوت", "الربوت", "المايك", "الميكروفون", "السماعه", "الشاشه", "الرقبه", "القطع", "الحساس"}
_HOW = re.compile(r"^(?:شغال|خربان|معطل|عطلان|مطفي|متصل|موصول|واصل|شابك|سليم)(?:ه|ين|ات)?$")
_YOU = {"عندك", "فيك", "فيكي", "انت", "انتي", "حالك"}
_CAN = {"بتقدري", "بتقدر", "تقدري", "بتعرفي", "فيكي", "بتقدرو"}
_DO = {"تعملي", "تعمل", "تعمليه", "تعمليلي", "تسوي", "تساعديني", "تساعدي"}
_WHAT = {"شو", "ايش", "وش", "شنو"}
_ABILITIES = {"قدراتك", "ميزاتك", "ادواتك", "وظايفك", "وظائفك", "امكانياتك"}
_WITH_WHAT_WORDS = 8
_SELF = re.compile(r"(?:عن|علي|ع)\s+حالك(?!\w)|\babout yourself\b")

_PART_EN = r"(?:parts?|mic(?:rophone)?s?|speakers?|screen|neck|sensors?|motors?|robot)"
_HOW_EN = r"(?:work(?:ing)?|broken|connected|online|offline|ok|okay|fine|faulty)"
_PARTS_EN = re.compile(rf"\byour {_PART_EN}\b|\bthe robot\b.*\b{_HOW_EN}\b|\banything broken\b|\bare you (?:broken|working)\b")
_CAN_EN = re.compile(r"\bwhat (?:else )?(?:can|could) you do\b|\bwhat are you able to\b|\byour (?:abilities|features|tools)\b")
_DID_EN = re.compile(
    r"\blast thing you (?:did|made|added|deleted|changed)\b|\bwhat (?:did you (?:just |last )?do|have you done)\b"
    r"|\bdid (?:it|that|this) (?:work|go through)\b|\bwhy did(?:n't| not) (?:you|it|that) (?:work|do|add|delete|turn|send|save)\b"
    r"|\bdid you (?:just |really |actually )?(?:add|delete|remove|cancel|change|save|log|send|turn|do (?:it|that))\b"
    r"|\bwhy did (?:it|that) fail\b")


def _asked(message: str, words: List[str]) -> bool:
    return bool(re.search(r"[?؟]", message)) or bool(_ASK & set(words))


def about(message: str) -> Optional[str]:
    """Which reading of `tools_self` answers ``message``: parts, abilities, actions, overview for
    more than one of them; None when it does not ask about her. A question taken for one costs a
    read of her state, never a wrong answer: the model is told to use it only if it is asked."""
    message = str(message or "")
    if not message.strip() or len(message) > _CHARS:
        return None
    text, words = _plain(message), _tokens(message)
    asked = _asked(message, words)
    found = set()
    if _DID_EN.search(text) or _LAST.search(text) and asked or asked and (
            _near([w for w in words if w not in _DID_HIS | _NOT_DID], _DID_HER)
            or _WORKED & set(words) and (len(words) <= _WORKED_WORDS or "ليش" in words)):
        found.add("actions")
    how = any(_HOW.match(w) for w in words)
    if _PARTS_EN.search(text) or _PARTS_SAID.search(text) or asked and (_near(words, _PARTS_HER, "ك") or how and (
            _near(words, _PARTS, "") or _YOU & set(words))):
        found.add("parts")
    if _CAN_EN.search(text) or asked and (_near(words, _ABILITIES, "ك") or (
            _WHAT & set(words) and len(words) <= _WITH_WHAT_WORDS and _near(words, _CAN) and _near(words, _DO))):
        found.add("abilities")
    if len(found) == 1:
        return found.pop()
    return "overview" if found or _SELF.search(text) else None


_NOTE = """[قراءة حالتك الحية هلّق ({about}) من أداة self_state، انقرت لأنه يمكن عم يسأل عنك. إذا سؤاله عنك
(قطعك، قدراتك، شو عملتي وزبط ولا لأ) جاوبيه منها هي بس، مش من المحادثة ولا من تذكير قديم، وبلا تحية
جديدة: unreachable يعني الروبوت مش واصل وما بتعرفي حال القطعة، وunknown وunchecked يعني ما بتعرفي.
إذا مش متصل، قولي من إيمتى (last_seen).
«آخر إشي» هو أول واحد بالقائمة. إذا سؤاله عن إشي تاني، تجاهليها. Her live state, read now: a question
about her is answered from this alone, in his message's language; otherwise ignore it.
{state}]"""


def reading(message: str, ctx: TurnCtx) -> str:
    """The note that puts her live state before the model when ``message`` asks about her; empty
    when it does not. Read through `tools.execute`, so it is on the turn's trace as any tool."""
    from app.brain import tools

    which = about(message)
    if which is None:
        return ""
    result = tools.execute(S.TOOL, {"about": which}, ctx)
    shown = {k: v for k, v in result.items() if k != "did"}
    return _NOTE.format(about=which, state=json.dumps(shown, ensure_ascii=False, default=str))


# ── the reply against the reading ────────────────────────────────────────────

_WORKS = re.compile(r"شغال|تمام|سليم|بخير|ما في(?:ها|هم)?\s+(?:و?لا\s+|اي\s+)?(?:مشكل|مشاكل|خلل|عطل)"
                    r"|\b(?:working|works?|fine|okay|ok|perfect|no (?:problems?|issues?|faults?))\b")
_NOT_WORKS = re.compile(r"(?<!\w)(?:مش|مو|ما\s+(?:ب|كان|عم|قدر|رح)\w*|اذا|لو|لما)(?!\w)"
                        r"|\b(?:not|n't|isn't|aren't|don't|can't|cannot|couldn't|if|whether|when|once|unknown)\b")
_NAMED = re.compile(r"قطع|مايك|ميكروفون|سماع|شاش|رقب|حساس|روبوت|\b" + _PART_EN + r"\b")
_ALL = re.compile(r"(?<!\w)(?:كل|كلها|كلهم|كلو|كله|جميع)(?!\w)|\b(?:all|every|everything)\b")
# A part of hers named as hers, when nothing in his message asked: «قطعي», «المايك عندي».
_MINE = re.compile(r"(?<!\w)(?:قطعي|مايكي|سماعتي|شاشتي|رقبتي|حساسي)(?!\w)|\bmy " + _PART_EN + r"\b")


def _wrong(text: str, state: Dict[str, Any]) -> bool:
    """Whether ``text`` calls working what the reading does not: any part of a robot that is not
    there, every part when one is not, or the very part that is not."""
    rows = state.get("parts") or []
    there = (state.get("robot") or {}).get("state") == S.OK
    down = [_plain(p["name"]).split() for p in rows if p["state"] != S.OK]
    for clause in re.split(r"[.!؟?\n،,؛;]|(?<!\w)بس(?!\w)|\bbut\b", _plain(text)):
        if not _WORKS.search(clause) or _NOT_WORKS.search(clause):
            continue
        if _NAMED.search(clause) and (not there or (down and _ALL.search(clause))):
            return True
        if any(name and all(w in clause for w in name) for name in down):
            return True
    return False


def _names(rows: List[Dict[str, Any]], why: bool = False) -> str:
    return lang.say("sep").join(r["name"] + (f" ({r['why']})" if why and r.get("why") else "") for r in rows)


def parts_said(state: Dict[str, Any]) -> str:
    """Her parts as the reading has them, in the code's own words."""
    robot, rows = state.get("robot") or {}, state.get("parts") or []
    how = robot.get("state")
    if how in ("not_paired", S.UNKNOWN):
        return lang.say(f"self_robot_{how}")
    if how != S.OK:
        seen = robot.get("last_seen")
        return lang.say("self_robot_away" if how == "offline" else "self_robot_safe", parts=_names(rows)) + (
            " " + lang.say("self_last_seen", at=seen) if seen and seen != "never" else "")
    lines = []
    for s in (S.OK, S.FAULT, S.SWITCHED_OFF, S.UNCHECKED, S.UNKNOWN):
        of = [r for r in rows if r["state"] == s]
        if of:
            lines.append(lang.say(f"self_parts_{s}", parts=_names(of, why=s == S.FAULT)))
    return "\n".join(lines) or lang.say("self_robot_unknown")


def last_said(state: Dict[str, Any]) -> str:
    """The last thing she did and how it ended, in the code's own words."""
    rows = state.get("actions", state.get("last_actions"))
    if rows == S.UNKNOWN or rows is None:
        return lang.say("self_did_unknown")
    if not rows:
        return lang.say("self_did_nothing")
    r = rows[0]
    if r["outcome"] == "done":
        return lang.say("self_did_done", what=r["what"], at=r["at"], said=f": {r['said']}" if r.get("said") else "")
    if r["outcome"] == "waiting_for_him":
        return lang.say("self_did_waiting", what=r["what"], at=r["at"])
    why = r.get("why")
    return lang.say("self_did_not", what=r["what"], at=r["at"],
                    why=f": {why}" if why and why != S.UNKNOWN else "")


def _read_of(results: Iterable[Any]) -> List[Dict[str, Any]]:
    return [r for name, r in results if name == S.TOOL and r.get("ok")]


def fallback(results: Iterable[Any]) -> str:
    """What is said when every sentence of a reply about what she did was taken out (`honesty`):
    the last thing the reading has; empty when the turn read none."""
    read = next((r for r in _read_of(results) if "actions" in r or "last_actions" in r), None)
    return last_said(read) if read else ""


def stood(text: str, ctx: TurnCtx, question: str = "") -> str:
    """The reply, its word on her parts standing on the reading: one that calls working what the
    reading does not is replaced by the reading, the held question kept last. A turn that read
    nothing and still speaks of her own parts reads them here."""
    from app.brain import tools

    read = [r for r in _read_of(ctx.results) if "robot" in r]
    if not read:
        if not _MINE.search(_plain(text)) or not _WORKS.search(_plain(text)):
            return text
        read = [tools.execute(S.TOOL, {"about": "parts"}, ctx)]
        if not read[0].get("ok"):
            return text
    if not _wrong(text, read[-1]):
        return text
    return "\n".join(t for t in (parts_said(read[-1]), question) if t)


def voice_note(heard: str, worked: Iterable[str], said: str, language: Optional[str] = None) -> Optional[str]:
    """What she is told on a call when she answered a question about herself (``heard``) and the
    turn did not read her state; None otherwise."""
    which = about(heard) if said else None
    if which is None or S.TOOL in set(worked):
        return None
    with lang.using(language or lang.current()):
        return lang.say("voice_self_unread", about=which)


# ── the greeting by his clock ────────────────────────────────────────────────

_MORNING = re.compile(r"^(\W*)(?:صباح (الخير|النور)|good (morning))", re.I)
_MORNING_HIS = re.compile(r"صباح|morning", re.I)


def greeting(text: str, message: str, hour: Optional[int] = None) -> str:
    """``text`` with a «good morning» said past noon turned to the evening's, unless he said it
    first. The clock is in the prompt, and the light model still opened with one at 16:57."""
    from app.utils.time import USER_TZ
    from datetime import datetime

    hour = datetime.now(USER_TZ).hour if hour is None else hour
    if hour < 12 or _MORNING_HIS.search(message or ""):
        return text
    return _MORNING.sub(lambda m: m.group(1) + (f"مسا {m.group(2)}" if m.group(2) else
                                                "Good evening" if hour >= 17 else "Good afternoon"), text, count=1)
