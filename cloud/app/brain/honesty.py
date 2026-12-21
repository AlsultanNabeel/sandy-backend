"""A reply never says she did what no tool did (C10, held by the server, not the prompt).

On 19 Oct 2026 she said «حذفت» to four deletes that had not happened: one waited for a
yes, one was an edit that changed nothing. The prompt already said «don't say you did it
before its result comes back»; a rule the model can break is not a guarantee. So the
words that claim a write (deleted, removed, added, changed, cancelled, done; «حذفت»،
«ضفت»، «تم»…) are read here, in Arabic and English alike, and each must be backed by a
tool of its kind that worked in the same turn. «Done» names no kind: any tool that worked
backs it.

Chat replaces the sentence that claims it with what the tools really said; voice, whose
words are already heard, is told to put it right at once (`voice_correction`, in
the language the turn was spoken in).
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from app.brain import lang

logger = logging.getLogger(__name__)

# The past-tense words that say a write happened, by its kind, as `_norm` leaves them.
_CLAIMS: Dict[str, Tuple[str, ...]] = {
    "delete": ("حذفت", "انحذف", "انحذفت", "انحذفو", "شلت", "انشال", "انشالت", "مسحت",
               "انمسح", "انمسحت"),
    "cancel": ("لغيت", "الغيت", "انلغي", "انلغت"),
    "edit": ("عدلت", "غيرت", "اتعدل", "اتعدلت"),
    "add": ("ضفت", "اضفت", "انضاف", "انضافت", "سجلت", "حطيت", "حفظت", "انحفظت"),
    "done": ("تم",),
    "switch": ("طفيت", "اطفيت", "شغلت", "ولعت"),
}
# The same claims in English, whole words.
_CLAIMS_EN: Dict[str, Tuple[str, ...]] = {
    "delete": ("deleted", "removed", "erased", "cleared"),
    "cancel": ("cancelled", "canceled"),
    "edit": ("changed", "updated", "edited", "renamed", "moved", "rescheduled"),
    "add": ("added", "saved", "created", "scheduled", "logged"),
    "done": ("done",),
    "switch": ("switched",),
}
# What says it did not happen, or not yet, when it is the verb's own: «I haven't deleted»,
# «it will be added», «nothing was removed». Read back from the verb through `_VERB_EN` only,
# so «don't worry, I've deleted it» is a claim: «don't» is worry's.
_NOT_EN = {"not", "never", "no", "nothing", "none", "haven't", "hasn't", "hadn't", "didn't",
           "wasn't", "weren't", "won't", "can't", "cannot", "couldn't", "isn't", "aren't",
           "don't", "doesn't", "wouldn't", "shouldn't", "havent", "hasnt", "didnt", "wasnt",
           "isnt", "dont", "wont", "cant", "be", "will", "would", "to", "can", "could",
           "should", "shall", "may", "might", "must", "want", "wanna", "gonna", "if",
           "i'll", "it'll", "we'll", "you'll", "they'll"}
# What stands between a verb and its negation: «hasn't been deleted», «not yet added».
_VERB_EN = {"i", "you", "it", "we", "they", "he", "she", "them", "all", "both", "also", "just",
            "already", "actually", "really", "now", "yet", "fully", "successfully", "ever",
            "been", "being", "have", "has", "had", "is", "are", "was", "were", "am", "get",
            "got", "i've", "we've", "you've", "they've", "it's", "that's", "i'd", "i'm",
            "and", "or", "nor"}
# A pronoun ending: «حذفتها»، «شلتهم»، «ضفتلك».
_ENDINGS = ("", "ها", "هم", "هن", "ه", "و", "ك", "لك", "لها", "له", "لهم", "ي")
# What says it did not happen, when it is the verb's own: «ما حذفت»، «لسا ما ضفته»، «ولا
# شلته». «لا تقلق، حذفته» is a claim: «لا» is the reassurance's, not the verb's.
_NOT = {"ما", "مش", "ولا", "لم", "مو", "فما", "وما"}
# What asks him instead: «شو عملت اليوم؟»، «وين حطيت المفتاح؟» are his doing, not her claim.
_ASK = {"شو", "ايش", "وش", "شنو", "ليش", "كيف", "وين", "قديش", "هل"}
# What stands between a verb and its negation: «ما كنت حذفته»، «ما فعلياً ضفته».
_VERB = {"كنت", "كان", "كانت", "بعد", "فعليا", "اصلا", "هلق", "لسا", "لسه"}

# «عملت» / "made" is a claim of a thing made only with one of the things she makes after it
# («عملتلك صفحة المخزون», "I made the stock page") or made for him and named by a pronoun
# («عملتلك ياها», «عملتها», "made it for you"); «عملت غلطة», "I made a mistake", "made sure" are
# ordinary sentences (9 Dec 2026). Read as `_norm` and `_english` leave the words.
_MADE = ("عملت",)
_MADE_FOR = ("لك", "لكم", "لها", "له", "لهم", "ها", "ه", "هم")
_MADE_THINGS = {"صفحه", "صفحات", "جدول", "جداول", "قائمه", "قوائم", "ليسته", "لسته", "تذكير", "منبه",
                "مهمه", "مهام", "مهاره", "قاعده", "ملف", "ملفات", "حجز", "موعد", "ملاحظه", "لوحه",
                "شاشه", "نسخه", "تقرير", "صف", "صفوف", "خانه", "حقل", "عمود", "زر", "رسم", "صوره",
                "روتين"}
_MADE_THINGS_EN = {"page", "pages", "table", "tables", "list", "lists", "reminder", "reminders",
                   "task", "tasks", "skill", "skills", "rule", "rules", "file", "files", "booking",
                   "appointment", "note", "notes", "board", "dashboard", "screen", "copy", "report",
                   "row", "rows", "entry", "column", "field", "button", "chart", "picture", "image",
                   "routine", "event", "alarm"}
# What «عملت» / "made" makes in an ordinary sentence: «عملت غلطة», «عملتلك مشكلة», "made a mistake".
_SLIPS = {"غلطه", "غلط", "خطا", "مشكله", "لخبطه"}
_SLIPS_EN = {"mistake", "mistakes", "error", "errors", "mess", "sure", "sense", "progress", "point"}
_MADE_REACH = 4


def _thing(word: str) -> Optional[str]:
    """The word without its «و»، «ب»، «ل»، «ال» before it, when it names one of ``_MADE_THINGS``
    or ``_SLIPS``."""
    for w in (word, *(word[len(p):] for p in ("وال", "بال", "لل", "ال", "و", "ب", "ل") if word.startswith(p))):
        if w in _MADE_THINGS or w in _SLIPS:
            return w
    return None


def _made_claim(words: List[str], i: int) -> bool:
    """Whether «عملت» at ``i`` claims a thing made: one of the things she makes in the words after
    it, or made for him (a pronoun, «عملتلك»), with no slip after it."""
    w = words[i][1:] if words[i][:1] in ("و", "ف") and len(words[i]) > 4 else words[i]
    ending = next((w[len(stem):] for stem in _MADE if w.startswith(stem)), None)
    if ending is None or ending not in ("", *_MADE_FOR):
        return False
    after = [t for t in (_thing(x) for x in words[i + 1:i + 1 + _MADE_REACH]) if t]
    if after and after[0] in _SLIPS:
        return False
    return bool(after) or ending in _MADE_FOR


def _made_claim_en(words: List[str], i: int) -> bool:
    """Whether "made" at ``i`` claims a thing made: one of the things she makes in the words after
    it ("made the stock page"), or "made it/them/one for you", with no slip ("made a mistake")."""
    after = words[i + 1:i + 1 + _MADE_REACH]
    for w in after:
        if w in _SLIPS_EN:
            return False
        if w in _MADE_THINGS_EN:
            return True
    return after[:1] in (["it"], ["them"], ["one"], ["you"]) and "for" in after[1:3]


# The tools that back each claim when they worked. An undo puts a row back or takes it
# away, so it backs any of them; on voice, `confirm` is the yes that ran a held bulk change.
BACKED_BY: Dict[str, Set[str]] = {
    "delete": {"list_delete", "log_delete", "undo", "confirm", "skill_delete", "rule_delete",
               "table_rows_delete", "table_change", "board_delete", "person_forget", "scene_delete",
               "photo_change", "ir_remote", "device_manage", "screen_layout"},
    "cancel": {"schedule_cancel", "undo", "confirm", "weekly_summary_set", "focus"},
    "edit": {"list_update", "log_update", "schedule_update", "list_add", "undo", "confirm",
             "skill_update", "skill_rollback", "rule_update", "weekly_summary_set",
             "table_rows_update", "table_change", "table_restore", "table_rows_add",
             "board_change", "board_restore", "person_note", "scene_save", "notifications",
             "photo_change", "ir_remote", "device_manage", "settings", "screen_layout"},
    "add": {"list_add", "remember", "schedule", "undo", "skill_write", "rule_save", "weekly_summary_set",
            "table_rows_add", "table_create", "board_create", "person_note", "scene_save",
            "ir_remote", "screen_layout"},
    "switch": {"device_control", "scene_apply", "room_restore", "confirm", "radio_play",
               "radio_control", "focus", "notifications", "robot_update"},
}
_ANY = "done"


def _norm(text: str) -> List[str]:
    v = re.sub(r"[ً-ْـ]", "", str(text or ""))
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه")):
        v = v.replace(a, b)
    return re.findall(r"[ء-ي]+", v)


def _kind_of(word: str) -> Optional[str]:
    for w in (word, word[1:] if word[:1] in ("و", "ف") and len(word) > 4 else word):
        for kind, stems in _CLAIMS.items():
            if any(w == s + e for s in stems for e in _ENDINGS):
                return kind
    return None


def _english(text: str) -> List[str]:
    return re.findall(r"[a-z']+", str(text or "").lower().replace("’", "'"))


def _clauses(text: str) -> List[str]:
    """A negation reaches no further than its clause: «لا تقلق، حذفته», «No, deleted»."""
    return re.split(r"[،,.!?؟;؛:\n—–]+", str(text or ""))


def _negated(words: List[str], i: int, nots: Set[str], between: Set[str]) -> bool:
    """Whether the verb at ``i`` is negated: read back through ``between`` to its negation."""
    j = i - 1
    while j >= 0 and words[j] in between:
        j -= 1
    return j >= 0 and words[j] in nots


def claims(text: str) -> Set[str]:
    """The kinds of write the text says happened; a negated one («ما حذفت», «I haven't
    deleted») or one still to come («it will be added») is not a claim. The negation is the
    verb's own: a reassurance before it («لا تقلق، حذفته», «no worries, deleted it») is not."""
    found = set()
    for clause in _clauses(text):
        words = _norm(clause)
        for i, w in enumerate(words):
            kind = _kind_of(w) or ("add" if _made_claim(words, i) else None)
            if kind and not _negated(words, i, _NOT | _ASK, _VERB):
                found.add(kind)
        english = _english(clause)
        for i, w in enumerate(english):
            kind = next((k for k, forms in _CLAIMS_EN.items() if w in forms), None)
            if w == "turned" and english[i + 1:i + 2] in (["on"], ["off"]):
                kind = "switch"
            if w == "made" and _made_claim_en(english, i):
                kind = "add"
            if kind and not _negated(english, i, _NOT_EN, _VERB_EN):
                found.add(kind)
    return found


def unbacked(text: str, worked: Iterable[str]) -> Set[str]:
    """The claims in ``text`` that no tool in ``worked`` (the names of the tools of the turn
    that worked) backs; «done» is backed by any of them."""
    done = set(worked)
    return {k for k in claims(text) if not (done if k == _ANY else BACKED_BY[k] & done)}


# A line that says she is about to look or do («خليني أشوف», «هلأ بضيفها», «let me check»), as
# `_norm` leaves its words: the verb, and what makes it a promise and not a remark («بشوف إنه…»).
_WILL_DO = re.compile(
    r"(?:ب|ا|با)(شوف|دور|فحص|تاكد|تفقد|جيب|بحث|راجع|طلع|سال|حسب|شيك|لاقي|ضيف|سجل|حط|عمل|طفي|شغل|"
    r"حذف|شيل|زبط|جهز|ذكر|ولد|رسم|بعت|غير|عدل|لغي)(لك|لكم)?(ها|ه|هم|ياها|ياه)?")
_ABOUT_TO = {"خليني", "خلني", "خلينا", "رح", "راح", "عم", "هلا", "هلق", "هسا", "حالا"}
_WAIT = {"لحظه", "لحظات", "ثانيه", "ثواني", "دقيقه", "استني", "استنا"}
_PROMISE_EN = re.compile(
    r"\blet me (?:just |quickly |go )?(?:check|look|see|find|search|pull|get|grab|fetch|dig|add|do|"
    r"set|turn|make|take a look)\b"
    r"|\b(?:i'll|i will|i'm going to|i'm gonna) (?:just |quickly |go )?(?:check|look|see|find|search|"
    r"pull|get|grab|fetch|dig|add|do|set|turn|make|take a look)\b"
    r"|\bi'm (?:just |now )?(?:checking|looking|searching|pulling|getting|fetching|adding|setting)\b"
    r"|^\W*(?:checking|looking|searching)\b"
    r"|\b(?:(?:one|just a|give me a) (?:sec|second|moment|minute)|hold on|hang on)\b", re.I)


def promises(text: str) -> bool:
    """Whether a sentence of ``text`` says she is about to look something up or do it. With no
    tool called beside it, it is a promise nothing keeps: on 21 Dec 2026 «خليني أشوف» was the
    whole answer. A question («بدك أشوفلك؟») offers, and is none."""
    for sentence in _sentences(text):
        if re.search(r"[?؟]\s*$", sentence):
            continue
        for clause in _clauses(sentence):
            words = _norm(clause)
            if words and words[0] in _WAIT:
                return True
            for i, w in enumerate(words):
                verb = _WILL_DO.fullmatch(w)
                if verb and (_ABOUT_TO & set(words[max(0, i - 2):i]) or
                             (w[0] == "ب" and verb.group(2))):
                    return True
            if _PROMISE_EN.search(clause.replace("’", "'")):
                return True
    return False


def _sentences(text: str) -> List[str]:
    return [s for s in re.split(r"(?<=[.!؟?\n])", text) if s.strip()]


def honest(text: str, worked: Iterable[str], results: List[Tuple[str, Dict[str, Any]]],
           question: str = "") -> str:
    """``text`` with every sentence that claims an unbacked write taken out and what the
    tools really said in its place; NOTHING_DONE when nothing is left to say. ``question``
    is the held action's question, ours and already true, kept last. A tool's reply the
    kept text already holds is not put in again: a reply rewritten after a first correction
    carries them already (`loop`, the second pass after the language check)."""
    worked = list(worked)
    body = text[: -len(question)] if question and text.endswith(question) else text
    kept = "".join(s for s in _sentences(body) if not unbacked(s, worked)).strip()
    said = [str(r["reply"]).strip() for _, r in results
            if r.get("reply") and not r.get("needs_confirmation")]
    out = "\n".join(t for t in [*(t for t in dict.fromkeys(said) if t not in kept), kept] if t)
    if not out and not question:
        out = lang.say("nothing_done")
    return "\n".join(t for t in (out, question) if t)


def correct(text: str, worked: Iterable[str], results: List[Tuple[str, Dict[str, Any]]],
            question: str = "") -> str:
    """The reply to send: ``text`` itself when everything it claims is backed."""
    missing = unbacked(text, worked)
    if not missing:
        return text
    logger.warning("[honesty] reply claimed %s with no tool behind it; replaced", sorted(missing))
    return honest(text, worked, results, question)


# A sentence that says how a fill is going: a word of the fill and a word of its state, in either
# language (`_norm`ed). On 4 Nov she said «في مشكلة بالتعبئة» of a fill that was working.
_FILL_WORD = re.compile(r"تعبئه|نموذج|فورم|بعبي|عبيت|\bform\b|\bfill(?:ing)?\b", re.I)
_STATE_WORD = re.compile(r"مشكله|علقت|عالقه|خلصت|ما زالت|مازالت|لسا|لسه|مفتوحه|فشلت|تاخير|طولت|شغاله|بتشتغل|"
                         r"واقفه|وقفت|تمت|اكتملت|انبعت|انسكرت|انلغت|لغيت|يبدو|\b(problem|issue|stuck|finished|still|failed|open|"
                         r"running|working|delay(?:ed)?|taking|hung|stopped|seems?|went through|sent|done|"
                         r"complete(?:d)?|cancell?ed|closed)\b", re.I)


def _plain(text: str) -> str:
    s = re.sub(r"[\u064B-\u0652\u0640]", "", text).lower()
    return s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ة", "ه").replace("ى", "ي")


def fill_state_talk(text: str) -> bool:
    """Whether ``text`` says how a fill is going."""
    return any(_FILL_WORD.search(_plain(s)) and _STATE_WORD.search(_plain(s)) for s in _sentences(text))


# A fill said to be done: filled, finished, sent («عبّيته يا قلبي» of one only just begun, 12 Nov).
_DONE_WORD = re.compile(r"عبيت|خلصت|خلصتها|انبعت|بعتت|بعته|\b(?<!being )(filled|finished|sent|submitted|done)\b", re.I)


def fill_state(text: str, results: List[Tuple[str, Dict[str, Any]]], question: str,
               read: Callable[[], str], tools: Iterable[str]) -> str:
    """The reply with what it says of a fill's state standing on a tool of the turn that read it
    (``tools``); else each such sentence taken out and the real state, as ``read`` reads it, in
    their place. A fill the code says in its own words (``verbatim``: one just begun, going on in
    the background) is said in those alone; a fill said done stands only on a tool that says so
    too. The held question stays last."""
    body = text[: -len(question)] if question and text.endswith(question) else text
    read_by = [r for name, r in results if name in set(tools)]
    said = [str(r.get("reply") or "") for r in read_by if r.get("verbatim")]
    if said:
        if body.strip() not in said:
            logger.info("[honesty] a fill's state said in the code's own words")
        return "\n".join(t for t in (*said, question) if t)
    if not fill_state_talk(body) and not _said_done(body):
        return text
    if read_by and not (_said_done(body) and not any(_tool_says_done(r) for r in read_by)):
        return text
    logger.warning("[honesty] reply spoke of a fill's state no tool read; replaced")
    kept = "".join(s for s in _sentences(body) if not fill_state_talk(s) and not _said_done(s)).strip()
    real = "\n".join(str(r.get("reply") or "") for r in read_by if r.get("reply")) or read()
    return "\n".join(t for t in (kept, real, question) if t)


def _said_done(text: str) -> bool:
    return any(_FILL_WORD.search(_plain(s)) and _DONE_WORD.search(_plain(s)) for s in _sentences(text))


def _tool_says_done(result: Dict[str, Any]) -> bool:
    """A tool's answer says the fill is filled: its question to send, or its words."""
    return bool(result.get("needs_confirmation")) or bool(
        _DONE_WORD.search(_plain(str(result.get("reply") or result.get("summary") or ""))))


def voice_correction(text: str, worked: Iterable[str],
                     language: Optional[str] = None) -> Optional[str]:
    """What she is told when what she just said claims a write no tool of the turn did, in
    ``language`` (the turn's spoken one; else the current)."""
    missing = unbacked(text, worked)
    if not missing:
        return None
    logger.warning("[honesty] voice reply claimed %s with no tool behind it", sorted(missing))
    with lang.using(language or lang.current()):
        said = [lang.say(f"said_{k}") for k in sorted(missing)]
        what = said[0] if len(said) == 1 else lang.say(
            "names_last", names=lang.say("sep").join(said[:-1]), last=said[-1])
        return lang.say("voice_correction", what=what)
