"""Held actions: only what cannot come back waits for the user's yes (a whole table dropped, a
list or a kind emptied, more than five rows deleted at once, a form sent, an offer), and two rows
that match wait for which one. Everything that can be undone is done at once.

The pending dict's lifecycle and store are `brain/pending.py`; yes/no is read by
one normalized resolver, below, on chat and voice alike.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from app.brain import pending as P
from app.brain import lang, tools
from app.brain.ctx import TurnCtx
from app.brain.matching import match_key
from app.utils.nlp_normalizer import normalize_user_message

logger = logging.getLogger(__name__)

PENDING_TYPE = "brain_confirm"



def hold(steps: List[Dict[str, Any]]) -> Dict[str, Any]:
    """One pending for every held action of a turn: one question, one yes runs them all.
    Each step is {tool, args, summary}."""
    return P.create({"type": PENDING_TYPE, "action": "execute", "steps": steps, "lang": lang.current(),
                     "summary": _together([s["summary"] for s in steps])})


def named(summary: str) -> str:
    """What a question asks, without the lines said before it (`question`)."""
    return str(summary).strip().split("\n")[0]


def _together(summaries: List[str]) -> str:
    """Several summaries as one: every action in the question itself, and the lines of each under
    its own name."""
    if len(summaries) == 1:
        return summaries[0]
    notes = [f"{named(s)}:\n{s.strip().split(chr(10), 1)[1]}" for s in summaries if "\n" in s.strip()]
    return "\n".join([lang.say("confirm_and").join(named(s) for s in summaries), *notes])


def with_step(held: Optional[Dict[str, Any]], name: str, args: Dict[str, Any],
              summary: str, ids: Optional[List[str]] = None, *, destructive: bool = True) -> Dict[str, Any]:
    """``held`` with one more action (the same call twice is held once, never run); what waits
    behind it still does. ``ids`` are the rows the question names, which a yes acts on."""
    steps = list((held or {}).get("steps") or [])
    if not any(s["tool"] == name and s["args"] == args for s in steps):
        steps.append({"tool": name, "args": args, "summary": summary, **({"ids": ids} if ids else {}),
                      **({} if destructive else {"destructive": False})})
    out = hold(steps)
    if (held or {}).get("then"):
        out["then"] = held["then"]
    return out


def question(summary: str) -> str:
    """«متأكد إنك بدك …؟ (اه/لأ)» of the summary's first line; its other lines (a fill's «I left
    this empty, tell me what to put») said before it, so the question is one sentence and last."""
    first, *notes = [line for line in str(summary).split("\n") if line.strip()] or [""]
    asked = lang.say("confirm_question", summary=first.strip().rstrip(".،,;:!؟? "))
    return "\n".join([*notes, asked])


# What the model says of a held step itself («…ناطرة موافقتك», «want me to delete it?»): the
# question is ours and says it once, so the model's own sentence about it goes.
_ASKING = re.compile(
    r"(ناطر|بستنى|بستناك|استنى|بانتظار|منتظر|موافقت|تأكيد|تاكيد|متأكد|متاكد|أكّد|اكد|بتأكد|"
    r"waiting for|wait for your|your (ok|okay|yes|go-ahead|approval|confirmation)|confirm|"
    r"are you sure|should i|shall i|want me to|do you want)", re.IGNORECASE)


def unasked(text: str) -> str:
    """The model's words with every sentence about waiting for his yes taken out."""
    kept = [t for t in re.split(r"(?<=[.!؟?\n])", str(text or "")) if t.strip() and not _ASKING.search(t)]
    return "".join(kept).strip()


# ── one question at a time ──────────────────────────────────────────────────
# A pending asks one question; anything else that waits rides behind it as `then`, and
# is asked once that question is answered or let go, so no hold drops another.

def then(first: Optional[Dict[str, Any]],
         nxt: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """``first`` with ``nxt`` waiting at the end of what already waits behind it."""
    if first is None or nxt is None:
        return first or nxt
    return {**first, "then": then(first.get("then"), nxt)}


def following(held: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """What waits behind ``held``, as a pending of its own from now, or None."""
    nxt = (held or {}).get("then")
    if not nxt:
        return None
    return P.create({k: v for k, v in nxt.items() if k != "asked_again"})


def ask(pending: Dict[str, Any]) -> str:
    """The question ``pending`` asks (what waits behind it is asked later)."""
    if pending.get("action") == CHOOSE:
        return choice_question(pending["candidates"])
    if pending.get("asked"):
        # A question in its own words (a suggestion's offer), said as it is.
        return str(pending["asked"])
    with lang.using(pending.get("lang") or lang.current()):
        return question(pending["summary"])         # one language: the one its summary is in


def live(pending: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The pending if it is ours and not expired/consumed, else None."""
    if not isinstance(pending, dict) or pending.get("type") != PENDING_TYPE:
        return None
    return pending if P.live(pending) else None


def asked_once(held: Dict[str, Any]) -> bool:
    """A fill's question: said once, and it waits for his yes until its own time is up
    (`browser_ask.HOLD_S`), whatever he says meanwhile that is no answer."""
    steps = held.get("steps") or []
    return bool(steps) and all(s.get("tool") == "page_fill" for s in steps)


def instead(held: Optional[Dict[str, Any]], asked: Optional[Dict[str, Any]]) -> bool:
    """Whether ``asked``, what a later message of his now waits for, takes the place of ``held``,
    asked before it: he was asked about a delete and said to move it instead, and the yes after
    that is the move's. A fill's question alone keeps its place until its own time is up."""
    return bool(held and asked) and not asked_once(held)


def gone_line(held: Dict[str, Any], asked: Dict[str, Any]) -> str:
    """What he is told of the question whose place ``asked`` took; nothing for a «which one?», nor
    for the very same action asked again."""
    calls = [[(s["tool"], s["args"]) for s in p.get("steps") or []] for p in (held, asked)]
    return dropped(held["summary"]) if held.get("summary") and calls[0] != calls[1] else ""


def asked_again(held: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """An answer that is neither yes nor no: the question is asked once more, on chat and
    voice alike. A second unclear answer lets it go (None), so an old yes cannot fire later."""
    return None if held.get("asked_again") else {**held, "asked_again": True}


# ── reading the answer ───────────────────────────────────────────────────────
# The answer is the opening of the reply: yes/no words, the held action's own verb
# («احذفيها»), and filler («متأكد»، «يا ساندي»). What follows is a new request
# («اه وضيفي خبز»), handed to the model. A trigger word buried later in a story is
# never read as an answer.

_AFFIRM = {
    "اه", "نعم", "ايوه", "ايوا", "اكيد", "تمام", "تمم", "ماشي", "اوك", "اوكي", "حسنا",
    "صح", "طبعا", "yes", "ok", "okay", "sure", "yep", "yup", "confirmed", "yeah", "yea",
    "alright", "absolutely", "definitely", "correct", "right", "fine", "proceed", "واخا", "وخا", "زين",
}
# Only as the whole reply: «اي واحدة؟» is a question, not a yes. Where «إيه» asks nothing (`_YES_FIRST`)
# it opens a longer one too.
_AFFIRM_ALONE = {"اي", "ايه", "y", "يلا", "يلا يلا", "طيب يلا"}
_YES_FIRST = {"gulf", "levantine"}
_CANCEL = {"لا", "لاء", "الغاء", "مش", "بطل", "بلاش", "انسي", "انسيها", "انساها",
           "وقف", "وقفي", "no", "cancel", "nope", "dont", "don", "stop", "nah", "n", "wait",
           "nevermind"}
# «خلص» alone is «drop it»; next to a yes or the action's verb («خلص احذفيها») it is «go on».
_SOFT_CANCEL = {"خلص", "خلاص"}
_NEGATORS = {"لا", "ما", "مش", "dont", "t", "not", "never"}
_FILLER = {"متاكد", "متاكده", "ساندي", "يا", "يلا", "طيب", "طب", "بس", "لو", "سمحت", "دلوقتي", "الحين", "دابا", "عافاك",
           "please", "هلا", "هلق", "الان", "حبيبتي", "والله", "sandy", "hey", "just", "it",
           "them", "that", "this", "those", "these", "thanks", "thank", "you", "then",
           # What people hang on a yes and mean nothing more by.
           "شكرا", "كتير", "ياه", "ياها", "ياهم", "يسلمو", "مشكوره", "سمحتي", "فضلك", "من", "رجاء", "انا", "وبس", "كلهم", "كلها", "كلهن",
           "بالزبط", "بالضبط", "i", "m", "am", "s", "100", "all", "of", "everything", "certain", "positive",
           "exactly", "perfect", "great", "good"}
# Whole phrases that are a yes («مش مشكلة احذفي»), read before the words.
_YES_PHRASES = ("مش مشكله", "ما في مشكله", "مافي مشكله", "لا مشكله", "ولا يهمك", "عادي",
                "go ahead", "go on", "do it", "please do", "of course", "sounds good",
                "sure thing", "why not")
# Whole phrases that are a no («never mind»), read before the words as well.
_NO_PHRASES = ("never mind", "no thanks", "no thank you", "leave it", "forget it", "keep it",
               "hold on")
# What else his yes may say for the verb the question opens with, beside that verb itself (`_own`).
_VERBS = {"تحذف": ("احذف", "امسح", "شيل", "حيد", "مسحها", "مسحو", "مسحهم"), "تلغي": ("الغ", "احذف", "امسح", "شيل", "وقف"),
          "delete": ("delete", "remove", "erase", "clear"), "cancel": ("cancel", "delete", "remove", "stop"),
          "remove": ("delete", "remove", "erase", "clear"), "ضيف": ("ضيف", "حط"), "add": ("add",),
          # A form's own (`lang` «fill_summary»).
          "احذف": ("احذف", "امسح", "شيل"), "اضيف": ("ضيف", "حط"), "افصل": ("افصل",), "disconnect": ("disconnect",),
          "ابعت": ("ابعت", "ارسل", "احجز", "اطلب"), "ارسل": ("ابعت", "ارسل", "احجز", "اطلب"),
          "نصيفط": ("صيفط", "ابعت", "ارسل", "حجز", "طلب"), "send": ("send", "submit", "book", "order")}
# After a yes, only these carry it on to something new («اه وضيفي خبز», "yes and add bread"): a word
# joined with «و» does too, unless it only begins with one.
_JOINERS = {"و", "كمان", "بعدين", "بعدها", "ثم", "and", "then", "also", "plus"}
_NOT_JOINED = {"وين", "وقت", "وقتيش", "واحد", "واحده", "وحده", "وسط", "ورا", "ورق", "والا"}
# After a yes, these hold it back or change what it was for («تمام بس غيري الإيميل قبل»).
_HOLD_BACK = {"قبل", "بس", "لكن", "الا", "والا", "عدا", "لسا", "لسه", "استني", "بدل", "but", "not", "before",
              "first", "wait", "except", "only", "unless", "until", "yet", "instead"}
_CHANGES = ("غير", "عدل", "بدل", "صلح", "change", "edit", "update", "replace", "correct", "fix")
# What the action's verb may be said with beside the names in the question («احذفي القائمة كلها»).
_THINGS = {"قائمه", "جدول", "كل", "نموذج", "طلب", "مهمه", "list", "table", "form", "the", "now", "items", "my"}
_ANY_VERB = ("نفذ", "اعمل", "كمل", "امش", "proceed", "continue")


def _norm_answer(text: str) -> str:
    """Fold digits, punctuation, diacritics, emoji and Arabic letter variants, so
    «آه»، «اه.»، «اه 👍» and «اه صح» reduce to comparable tokens."""
    v = normalize_user_message(str(text or "")).lower()
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ٱ", "ا"),
                 ("ة", "ه"), ("ى", "ي"), ("ؤ", "و"), ("ئ", "ي")):
        v = v.replace(a, b)
    v = re.sub(r"[ً-ْ]", "", v)
    return " ".join(re.sub(r"[^\w\s]", " ", v).split())


def _verbs(held: Optional[Dict[str, Any]]) -> Tuple[str, ...]:
    """Roots that mean «do it» for this held action; a delete's when none is given."""
    summary = _norm_answer(str((held or {}).get("summary") or "تحذف"))
    first = summary.split()[0] if summary else ""
    return _VERBS.get(first, ()) + _ANY_VERB


def _own(held: Optional[Dict[str, Any]]) -> Optional["re.Pattern[str]"]:
    """The verb a question opens with, as he says it back: «أسجّل فاتورة» takes «سجليها» and
    «اسجليها», «أنشر» «انشريه», "log it" "log". What it may carry is an ending of the order, never
    any word that only begins alike («نشرة الأخبار»)."""
    summary = _norm_answer(str((held or {}).get("summary") or ""))
    first = summary.split()[0] if summary else ""
    if len(first) < 3:
        return None
    if first.isascii():
        return re.compile(re.escape(first) + r"\Z")
    root = re.escape(first[1:] if first[0] in "اتن" and len(first) > 3 else first)
    return re.compile(rf"[ات]?{root}[يو]?ا?(?:ل(?:ي|ك|ه|ها|هم|نا))?(?:يا)?(?:ه|ها|هم|هن|ني)?\Z")


def _is_verb(word: str, roots: Tuple[str, ...], own: Optional["re.Pattern[str]"] = None) -> bool:
    """«احذفيها»، «امسحهم», and «تحذفها» as in «لا تحذفها»."""
    w = word[1:] if word.startswith("و") and len(word) > 3 else word
    return any(w.startswith(r) or w.startswith("ت" + r[1:]) for r in roots) or bool(own and own.match(w))


def _bare(word: str) -> str:
    w = word[1:] if word.startswith("و") and len(word) > 3 and word not in _NOT_JOINED else word
    return w[2:] if w.startswith("ال") and len(w) > 4 else w


def _carries_on(text: str, words: List[str], end: int, verb: bool, held: Optional[Dict[str, Any]]) -> bool:
    """Whether what follows a yes (``words`` from ``end``) leaves it a yes: a new request joined to
    it, or the action's own object. A question, a «but», a «before», a change to what is held, or
    words of any other kind do not: he is answered, and asked again."""
    rest = words[end:]
    if re.search(r"[?؟]", str(text or "")) or any(
            _bare(w) in _HOLD_BACK or w in _HOLD_BACK or _bare(w).startswith(_CHANGES) for w in rest):
        return False
    if verb:
        named = {_bare(w) for w in _norm_answer(str((held or {}).get("summary") or "")).split()} | _THINGS
        while rest and rest[0] not in _JOINERS and _bare(rest[0]) in named:
            rest = rest[1:]
        if not rest:
            return True
    return (words[end - 1] in _JOINERS or rest[0] in _JOINERS
            or (rest[0].startswith("و") and len(rest[0]) > 2 and rest[0] not in _NOT_JOINED))


def read(text: str, held: Optional[Dict[str, Any]] = None) -> Tuple[str, bool]:
    """(yes | no | drop | other, whether a new request follows the answer). Cancellation
    wins a mixed answer («اه بس لا»): it is the safe side of a destructive hold. A verb is
    a yes only with nothing after it: «احذفيها» is, «اعملي تذكير بكرا» is a new request,
    so the hold is dropped (`drop`) and the message goes to the model. A yes with more after it
    is one only when the rest leaves it so (`_carries_on`)."""
    v = _norm_answer(text)
    if v in _AFFIRM_ALONE:
        return "yes", False
    for phrase in _NO_PHRASES:
        v = re.sub(rf"(^| ){phrase}(?= |$)", r"\1لا", v)
    for phrase in _YES_PHRASES:
        v = re.sub(rf"(^| ){phrase}(?= |$)", r"\1اه", v)
    words, roots, own = v.split(), _verbs(held), _own(held)
    yes = no = soft = affirmed = verb = False
    end = len(words)
    for i, w in enumerate(words):
        if _is_verb(w, roots, own):
            negated = i > 0 and words[i - 1] in _NEGATORS
            no, yes, verb = no or negated, yes or not negated, True
        elif w in _AFFIRM or (i == 0 and w in ("ايه", "اي") and lang.dialect() in _YES_FIRST):
            yes = affirmed = True
        elif w in _CANCEL or w.startswith("الغ"):
            no = True
        elif w in _SOFT_CANCEL:
            soft = True
        elif w not in _FILLER:
            end = i
            break
    rest = end < len(words)
    if no or (soft and not yes):
        return "no", rest
    if yes and rest and not affirmed:
        # «ابعتي رسالة لأمي» is no answer to a form's question, and does not close its page either.
        return "other" if asked_once(held or {}) and not _is_verb(words[0], _ANY_VERB) else "drop", True
    if yes and rest and (words[end - 1] == "بس" or not _carries_on(text, words, end, verb, held)):
        # «اه بس خليني أفكر», "ok what will be deleted?": not a yes yet.
        return "other", rest
    return ("yes", rest) if yes else ("other", rest)


def answer(text: str, held: Optional[Dict[str, Any]] = None) -> str:
    """yes | no | drop | other."""
    return read(text, held)[0]


def dropped(summary: str) -> str:
    """What is said when a new request took the place of the answer."""
    return lang.say("dropped", summary=named(summary))


# A held step whose answer is words for her to work by, not a reply to him: a skill opened on his
# yes (`tools_skills.skill_open`). The yes hands them back to the model and the turn goes on.
OPENS = ("skill_open",)


def run_held(pending: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """Runs every held action; ok only when all of them were. The yes covers these steps
    only: whatever the same message asks next («اه واحذفي كمان…») asks again. What a step
    of `OPENS` opened is `opened`, for the model to go on with. A step that needs one more yes to
    go through (an outside service asking about it itself) is `again`, a hold with the answer in
    its ``args``."""
    ctx.confirmed = True
    results, opened, again = [], [], None
    try:
        for s in pending.get("steps") or []:
            ctx.held_ids = s.get("ids")
            result = tools.execute(s["tool"], s.get("args") or {}, ctx)
            if result.get("needs_confirmation"):
                again = with_step(again, s["tool"], result.get("args") or s.get("args") or {}, result["summary"])
                continue
            results.append(result)
            if s["tool"] in OPENS and results[-1].get("ok"):
                opened.append(results[-1])
    finally:
        ctx.confirmed, ctx.held_ids = False, None
    out: Dict[str, Any] = {"ok": bool(results) and all(r.get("ok") for r in results),
                           "reply": "\n".join(r["reply"] for r in results if r.get("reply"))}
    if opened:
        out["opened"] = opened
    if again:
        out["again"] = again
    if any(r.get("broke") for r in results):
        out["broke"] = True
    return out


def refused(held: Optional[Dict[str, Any]], message: str) -> None:
    """His «no» to the held steps, for those that keep it (`tools.REFUSED`: an offer counts it)."""
    for s in (held or {}).get("steps") or []:
        keep = tools.REFUSED.get(s.get("tool", ""))
        if keep is None:
            continue
        try:
            keep(s, message)
        except (RuntimeError, OSError, ValueError, KeyError):  # the answer stands whatever this does
            logger.exception("[confirm] could not keep the no to %s", s.get("tool"))


def let_go(held: Optional[Dict[str, Any]]) -> None:
    """His «no», a new request instead of an answer, or a second unclear one: what the held
    steps keep open is closed now (`tools.LET_GO`: a fill's browser session)."""
    for s in (held or {}).get("steps") or []:
        closer = tools.LET_GO.get(s.get("tool", ""))
        if closer is None:
            continue
        try:
            closer(s)
        except (RuntimeError, OSError, ValueError, KeyError):  # the answer stands whatever this does
            logger.exception("[confirm] could not close what %s held", s.get("tool"))


# ── "which one?" — two rows match and the user picks by number ──────────────

CHOOSE = "choose"
# Words with a leading «ال» and «و» already taken off.
_ORDINALS = {"اول": 0, "اولي": 0, "تاني": 1, "تانيه": 1, "ثاني": 1, "ثانيه": 1,
             "تالت": 2, "تالته": 2, "ثالث": 2, "ثالثه": 2, "رابع": 3, "رابعه": 3,
             "خامس": 4, "خامسه": 4, "اخير": -1, "اخيره": -1, "اخر": -1,
             # A bare number word is that one: «اتنين» is the second, not both.
             "واحد": 0, "وحده": 0, "اتنين": 1, "اثنين": 1, "تنتين": 1, "ثنتين": 1,
             "تلاته": 2, "ثلاثه": 2, "اربعه": 3, "خمسه": 4,
             # «the first one»: «one» is the noun there, never a position.
             "first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4, "last": -1,
             "two": 1, "three": 2, "four": 3, "five": 4}
_ALL = {"كلهم", "كل", "كلهن", "كلها", "all", "everything"}
# «الاتنين» / «التنتين» with the article is «both».
_BOTH = {"الاتنين", "الاثنين", "التنتين", "الثنتين", "both"}
_ARABIC_NUMS = "١٢٣٤٥٦٧٨٩"


def picked_call(pending: Dict[str, Any], ids: List[str]) -> Tuple[str, Dict[str, Any]]:
    """The held tool, called again on the rows the user chose by id."""
    base = {k: v for k, v in (pending.get("args") or {}).items()
            if k not in ("match_text", "all_matching", "id", "ids")}
    return pending.get("tool", ""), {**base, "ids": list(ids)}


def hold_choice(name: str, args: Dict[str, Any],
                candidates: List[Dict[str, Any]]) -> Dict[str, Any]:
    return P.create({"type": PENDING_TYPE, "action": CHOOSE, "tool": name,
                     "args": args, "candidates": candidates})


def add(held: Optional[Dict[str, Any]], name: str, args: Dict[str, Any],
        result: Dict[str, Any]) -> Dict[str, Any]:
    """``held`` with one more action waiting (``result`` asked for a yes or a choice). A yes
    joins the first question that asks for one, so one yes runs them all; a «which one?»
    waits behind whatever is already asked."""
    if result.get("needs_confirmation"):
        if held is None or held.get("action") != CHOOSE:
            return with_step(held, name, args, result["summary"], result.get("ids"),
                             destructive=result.get("destructive", True))
    elif held is None:
        return hold_choice(name, args, result["candidates"])
    return {**held, "then": add(held.get("then"), name, args, result)}


def choice_question(candidates: List[Dict[str, Any]]) -> str:
    arabic = lang.current() == lang.AR
    lines = []
    for n, c in enumerate(candidates):
        due = f" ({c['due'][:10]})" if c.get("due") else ""
        lines.append(f"{_ARABIC_NUMS[n] if arabic and n < 9 else n + 1}. {c['text']}{due}")
    return lang.say("choice_question", rows="\n".join(lines))


def _position(word: str) -> Optional[int]:
    """The index a word names («التالتة»، «و3»، «اتنين»), or None."""
    for w in (word, word[1:] if word.startswith("و") else word):
        if w.isdigit():
            return int(w) - 1
        bare = w[2:] if w.startswith("ال") and len(w) > 3 else w
        if bare in _ORDINALS:
            return _ORDINALS[bare]
    return None


# Words a pick may open with that choose nothing: «اه التانية»، «رقم 2 يا ساندي».
_PICK_FILLER = _FILLER | _AFFIRM | {"رقم", "هي", "هاي", "اللي", "يعني", "و",
                                    "the", "one", "ones", "number", "and", "of", "no"}


def pick(text: str, candidates: List[Dict[str, Any]]) -> Tuple[Optional[List[str]], bool]:
    """(the chosen ids, whether a new request follows the choice). The choice is read from
    the opening only, as a yes is: one or several («الأولى والتالتة»), all of them for
    «كلهم»; whatever follows is the rest, for the model. A number further on («ضيفي ٢
    حليب») or «كل» before more words («كل شي تمام») is not a choice: (None, False)."""
    ids = [c["id"] for c in candidates]
    words = _norm_answer(text).split()
    if not words:
        return None, False
    chosen: List[str] = []
    end = len(words)
    for i, w in enumerate(words):
        bare = w[1:] if w.startswith("و") and len(w) > 2 else w
        if w in _BOTH or bare in _ALL - {"كل"} or (bare == "كل" and i == len(words) - 1):
            chosen = list(ids)
            continue
        n = _position(w)
        if n is not None and -len(ids) <= n < len(ids):
            if ids[n] not in chosen:
                chosen.append(ids[n])
        elif w not in _PICK_FILLER:
            end = i
            break
    if chosen:
        return chosen, end < len(words)
    # They named it instead: the whole line, a unique text match among the candidates.
    key = match_key(text)
    named = [c["id"] for c in candidates if key and key in match_key(c.get("text", ""))]
    return (named, False) if len(named) == 1 else (None, False)
