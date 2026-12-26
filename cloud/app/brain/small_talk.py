"""Whether a message is small talk and nothing more: a greeting, how are you, thanks, a laugh, a word
of praise, a goodbye, a bare emoji. Only such a message is the light model's to answer (`router`).

The whole message has to be made of these phrases and what hangs on them (her name, «يا قلبي»), so a
word that is not known, a digit or a link makes it no small talk, and the big model answers. A
missed greeting costs a slower hello; a request taken for one would cost a wrong answer.
"""

from __future__ import annotations

import re
import unicodedata

# Past this it says more than hello.
_CHARS = 60
_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي", "ـ": "", "’": "'"})

# He opens or closes a talk: said after a question of hers too, it answers nothing.
_HELLO = (
    "مرحب[اه]?", "مرحبتين", "مراحب", "هلو", "هالو", "هاي", "ا?هلا", "ا?هلين", "اهلا وسهلا",
    r"(?:ال)?سلام(?: ?عليكم?)?(?: و?رحمه الله)?(?: و?بركاته)?", "و?عليكم? السلام",
    "صباحو?", "(?:صباح|مسا|مساء) ?(?:ال)?(?:خير|نور|ورد|فل|ياسمين|خيرات)", "يسعد (?:صباحك|مساك|مساكي)",
    "كيفكم?", "كيفيك", "كيف ?حالك", "كيف ?الحال", "كيف صحتك", "كيف امورك", "كيف الامور", "كيف يومك", "كيف كان يومك",
    "شلونك", "شلون(?:ج|كم)", "شو ?ا?خبارك", "شو الا?خبار", "ا?ش ?خبارك", "ازيك", "عامل[هي] ايه", "لاباس عليك", "كيف ?داير[هي]?",
    "تصبحي? ?(?:علي|ع) ?خير", "و?انتي? من اهل[هو]", "باي", "سلامات", "مع السلام[ها]", "الله معك", "نوم العوافي",
    "ليله سعيده", "بشوفك(?: بعدين| بكرا)?", "بنحكي(?: بعدين| بكرا)",
    "hi+", "hello+", "hey+", "hiya", "howdy", "yo", "sup", "good (?:morning|afternoon|evening|night)", "morning",
    "how are (?:you|u|things)(?: doing)?", "how r u", "how'?s it going", "how have you been", "how'?s your day", "what'?s up", "whats ?up", "wass?up",
    "(?:good)?bye(?: bye)?", "good ?night", "see (?:you|ya)(?: later| soon| tomorrow)?", "take care", "sleep well", "nice to meet you",
)
# Said back to something: after a question of hers it may be the answer to it.
_BACK = (
    "ش?كر[اه](?: ?جزيلا)?", "شكرا? ?(?:الك|لك|الكي|لكي)", "يسلم[وك](?: ?ا?ا?يديك[ي]?| ?دياتك)?", "تسلمي?(?: ايديكي?)?", "مشكور[هي]", "ممنونك", "متشكر",
    "(?:الله )?يعطي?كي? ?العافي[ها]", "الله يخليكي?", "الله يسعدكي?", "ولو", "العفو", "عفوا",
    "ه{2,}", "(?:ها){2,}ه?", "خ{3,}", "لول", "موتتيني ضحك",
    "ممتاز[ه]?", "رايع[ه]?", "برافو", "عفارم", "ا?حسنتي?", "حلو[ه]?", "جميل[ه]?", "عظيم", "كفو", "شاطر[هي]", "قمر", "عسل",
    "(?:و?الله )?(?:انك|انتي?) (?:رايعه|شاطره|احلي|قمر|عسل|جميله|كتير حلوه|بتجنني)", "بتجنني", "بحبك", "ا?شتقتلك", "و?انا كمان",
    "تمام", "ماشي", "او?ك", "اوكي", "اوكيه", "(?:انا )?(?:منيح[هي]?|بخير|كويس[ه]?|تمام)", "الحمد ?لله",
    "و?انتي?", "و?كيفك انتي?",
    "thanks+", "thank (?:you|u)", "thx", "ty", "tysm", "much appreciated", "(?:ha){2,}h?", "(?:he){2,}", "l(?:ol)+", "lmao", "rofl",
    "nice", "great", "awesome", "cool", "perfect", "amazing", "wow", "lovely", "good (?:job|girl)", "well done", "bravo",
    "you'?re (?:the best|great|awesome|amazing|sweet|funny)", "(?:i )?love (?:you|it|that)", "ok(?:ay)?", "k+",
    "(?:i'?m )?(?:good|fine|well|great|ok|okay)", "and you", "you'?re welcome", "you too",
)
# What hangs on either and says nothing of its own.
_WITH = (
    "يا", "ساندي", "سندي", "حبيبتي", "حبيبي", "قلبي", "عمري", "روحي", "حياتي", "غاليه", "حلوه", "كتير", "كثير", "جدا", "اليوم", "هلق",
    "و?الله", "يلا", "عنجد", "sandy", "so", "very", "much", "a lot", "today", "there", "again", "my (?:dear|love|friend)", "dear", "everyone",
    "and", "then", "really", "just",
)


def _made_of(*phrases) -> re.Pattern:
    one = "|".join(sorted((p for group in phrases for p in group), key=len, reverse=True))
    return re.compile(rf"(?:(?:{one})(?: |$))+")


_ANY = _made_of(_HELLO, _BACK, _WITH)
_ALONE = _made_of(_HELLO, _WITH)
_FILLERS = _made_of(_WITH)
# Her line before it asked or offered him something, which a «تمام» would take up.
_ASKED = re.compile(r"[?؟]|\b(?:let me know|tell me|if you(?:'d)? (?:want|like)|want me to)\b"
                    r"|(?<!\w)(?:اذا (?:بدك|حابب|حاب|بتحب)|احكيلي|خبرني|خبريني|قولي?لي|بدك|بتحب)(?!\w)", re.I)


def _plain(text: str) -> str:
    """Its words: letters folded, a letter drawn out («مرحبااا») said once, marks and emoji gone."""
    text = "".join(c for c in unicodedata.normalize("NFKC", text).lower() if not unicodedata.combining(c))
    text = re.sub(r"([^\Wه])\1{2,}", r"\1", text.translate(_FOLD))
    return " ".join(re.sub(r"[^\w\s']|_", " ", text).split())


def only(message: str, before: str = "") -> bool:
    """Whether ``message`` is small talk alone. ``before`` is what she said last: when it asked
    him something, words that may answer it («تمام», «شكرا», «👍») are not small talk."""
    message = str(message or "").strip()
    if not message or len(message) > _CHARS:
        return False
    said = _plain(message)
    asked = bool(_ASKED.search(before.translate(_FOLD)))
    if not said:   # an emoji alone, or marks alone
        return not asked and any(unicodedata.category(c) in ("So", "Sk") for c in message)
    known = _ALONE if asked else _ANY
    return bool(known.fullmatch(said)) and not _FILLERS.fullmatch(said)
