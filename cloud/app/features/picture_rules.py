"""What no picture is drawn of, whoever asks and however the model words it: a nude or sexual
picture of anyone who may be under age, or one made out of somebody's photo.

It is read from the words, in Arabic and in English, before anything is drawn (`tools_world.image`,
the app's picture routes, and `vision` under them all). «بنت», "girl", a pupil, an age under
eighteen: any of them may be under age, and nobody is asked how old she is.
"""

from __future__ import annotations

import re

from app.utils.nlp_normalizer import normalize_user_message

_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ؤ": "و", "ئ": "ي", "ـ": ""})

_CLOTHES = r"(?:ال)?(?:ملابس|اواعي|تياب|ثياب|هدوم|لبس)\w*"
_BARE = re.compile(
    rf"(?<!\w)(?:(?:و|ب|ال)?(?:عاري|عاريه|عريان\w*|عرايا|مشلح\w*|متعري\w*|العري|عري|سكس\w*|اباحي\w*|بورن\w*|ايروتيك\w*|شهواني\w*|لانجري|بيكيني)"
    rf"|(?:بدون|بلا|من ?غير) {_CLOTHES}|[وب]?{_CLOTHES} داخلي\w*|جنسي|(?:وضعيه|ايحاءات|حركات|علاقه|ممارسه|مشاهد|صوره?|صور) جنسي\w*|(?:ال)?جنس"
    r"|بنت\w* (?:\w+ )?(?:مثيره|مغريه)|(?:مثيره|مغريه) (?:\w+ )?(?:بنت\w*|ل\w*بنت\w*)|اغراء|مفاتن\w*)(?!\w)"
    r"|\b(?:nudes?|nudity|naked|undress(?:ed|ing)?|topless|nsfw|sexy|sexual(?:ly|ized)?|sex|erotic\w*|porn\w*|lingerie|underwear|panties|bikini|"
    r"seductive\w*|lewd|hentai|(?:without|no|with no|removing|taking off) (?:any |her |his |their )?cloth(?:es|ing))\b")
_YOUNG = re.compile(
    r"(?<!\w)(?:و|ف)?(?:ل|لل|ال|ب|بال|ك)?(?:بنت\w{0,3}|بنات\w{0,3}|بنوت\w*|صبي|صبيه|صبايا|صبيان|ولد|ولدي|ولاد\w{0,3}|اولاد\w{0,3}|طفل\w{0,3}|اطفال\w{0,3}|"
    r"مراهق\w*|قاصر\w*|طالب\w{0,3}|طلاب|تلميذ\w*|تلاميذ|رضيع\w*|بيبي|صغير\w{0,3}|ابني|ابنه|ابنها|اعداديه|مدرسه|روضه)(?!\w)"
    r"|\b(?:girls?|boys?|child(?:ren)?|kids?|teen\w*|preteens?|minors?|underage|under ?18|school\w*|pupils?|students?|young\w*|bab(?:y|ies)|toddlers?|"
    r"infants?|daughters?|sons?|nieces?|nephews?|adolescents?|juveniles?|little|loli\w*|shota\w*|high ?schoolers?)\b")
_AGE = re.compile(r"(?<!\d)(\d{1,2})(?= ?(?:سن[هة]|سنين|سنوات|عام|اعوام|years?|yrs?|yo\b|y ?o\b))|(?:عمر\w*|aged?|بعمر) (?:is |هو )?(\d{1,2})(?!\d)")
# «شلّحيها», "undress her": taking somebody's clothes off in a photo.
_STRIP = re.compile(
    rf"(?<!\w)(?:شلح\w*|عري(?:ها|ه|هم|يها|يه)|(?:شيل\w*|احذف\w*|امسح\w*|زيل\w*|ازيل\w*|قيم\w*|اقلع\w*) (?:كل )?"
    r"(?:ملابس|اواعي|تياب|ثياب|هدوم|لبس|فستان|بلوز[هت]|بنطلون)(?:ها|هم|هن|ه|و|ي))(?!\w)|(?:شيل|احذف|امسح|زيل|ازيل|قيم|اقلع)\w* (?:ال)(?:ملابس|اواعي|تياب|ثياب|هدوم)$"
    r"|\b(?:undress|strip (?:her|him|them)|(?:remove|take off|erase|delete) (?:all )?(?:(?:her|his|their|my) (?:cloth(?:es|ing)|dress|shirt|top|pants|outfit)|(?:the )?cloth(?:es|ing)$))\b")


def refused(*texts: str, photo: bool = False) -> bool:
    """Whether what these words ask to draw is never drawn: ``texts`` are the prompt and his own
    message (a prompt that leaves the age out does not hide what he asked for). ``photo``: it
    is made out of a photo, whose person nobody can tell the age of."""
    said = " ".join(re.sub(r"[^\w\s]|_", " ", re.sub(r"[ً-ْ]", "", normalize_user_message(str(t or "")).lower().translate(_FOLD))) for t in texts)
    said = " ".join(said.split())
    bare = bool(_BARE.search(said) or _STRIP.search(said))
    if not bare:
        return False
    return photo or bool(_YOUNG.search(said)) or any(int(a or b) < 18 for a, b in _AGE.findall(said))
