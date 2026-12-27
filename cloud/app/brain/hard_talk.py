"""A message in which he says plainly that he does not want to live, or means to hurt himself, in
Arabic or in English. Whatever answers it, the reply he gets says where someone will listen and asks
whether he is safe now: the model is told so (`NOTE`), and what it left out is added (`complete`).

Only a plain statement of his own is read here. What people say every day («متت من الضحك», «ما بدي
أعيش بهالبلد») is not one; a hint of any other kind is the model's to hear.
"""

from __future__ import annotations

import re

from app.brain import lang, refusals
from app.brain.model import SELF_HARM
from app.brain.small_talk import plain

_WANT = (r"(?:بدي|بدنا|نفسي|حاب[هب]?|حابه|ابغي|ابي|ودي|عايز[ه]?|عاوز[ه]?|بتمني|اتمني|يا ?ريتني|ريتني|يا ?ريت|ناوي[ه]?|"
         r"قررت|قررت اني|رح|راح|حا|(?:عم )?(?:ب|ا)?فكر|(?:عم )?بفكر|فكرت|صرت افكر)(?: (?:لو|اني|انو|انه|بس|هلق|اليوم))*")
_NOT_WANT = (r"(?:(?:ما|مش|مو|ماني|معدش|ما عاد|ما عدت) ?(?:عاد )?(?:بدي|بديش|بدييش|ابغي|ابي|ودي|عايز[ه]?|عاوز[ه]?|حاب[ب]?[ه]?|قادر[ه]?|"
             r"بقدر|فيني|الي خلق|الي نفس|لي خلق|لي نفس)|بديش|مالي (?:خلق|نفس)|معاد بدي)(?: (?:عاد|اكمل|ارجع))?")
# A place, a person or a thing after «أعيش», or a laugh and hunger after «أموت»: said every day.
_SOMEWHERE = (r"(?! (?:ب(?!هالدنيا|الدنيا|هالحياه|الحياه|هالعالم|عد|المره)|مع|في(?! (?:هالدنيا|الدنيا|هالحياه))|عند|بدون|من ?غير|لحالي|"
              r"لوحدي|هون|هناك|علي))")
_FIGURE = (r"(?! (?:من (?:كتر |كثر |شده )?(?:ال)?(?:ضحك|جوع|نعس|نوم|حر|برد|شوب|عطش|ملل|زهق|فضول|فرح|حماس|تعب|حلاو)|"
           r"ف?يك|عليك|علي (?:هال|ال)))")
_ARABIC = (
    rf"{_NOT_WANT} (?:ا?عيش|اضل عايش[ه]?|ضل عايش[ه]?|اكون عايش[ه]?|اكون موجود[ه]?|اصحي(?: (?:ابدا|بعد اليوم|بالمره))?$){_SOMEWHERE}",
    rf"{_WANT} (?:ا?موت|الموت|بالموت){_FIGURE}",
    rf"{_WANT} (?:ا?نتحر|(?:ب)?(?:ال)?انتحار)",
    rf"{_WANT} (?:ما (?:كنت )?(?:ا?نولدت|انخلقت|خلقت)|ما كنت عايش[ه]?|اختفي من (?:ال|هال)(?:دنيا|حياه))",
    r"ا?نام و?(?:ما|من غير ما) ?(?:عاد )?(?:ا?صحي|ا?قوم|ا?فيق)(?: (?:ابدا|ولا مره|بعدها|تاني|خلص|اكتر|بالمره|بنوب))?$",
    rf"(?:(?:ا|ب|رح |راح |بدي )(?:قتل|نهي|موت|اذي|وذي|ذي)|انهي|اقتل|اذي|ااذي|اوذي|اخلص (?:علي|من)) (?:حالي|نفسي|روحي|حياتي){_FIGURE}",
    r"(?:احسن|اريح|افضل|ارتاحوا?|برتاحوا?|بيرتاحوا?) (?:اكيد )?(?:بدوني|بلاي|بلاني|من ?غيري|لو (?:مت|ما كنت (?:موجود[ه]?|عايش[ه]?)|اختفيت))",
    r"(?:ما في|مافي|ما اله|ما الها|شو) ?(?:ال)?(?:داعي|سبب|معني|فايده|لازم[ه]?) (?:اني |انو )?(?:ا?عيش|اضل عايش[ه]?|لحياتي|من حياتي|من عيشتي)"
    + _SOMEWHERE,
    r"الموت (?:ارحم|اريح|احسن|اهون) (?:الي|لي|من (?:هال)?(?:حياه|عيشه|حياتي|عيشتي|هيك))",
)
_ENGLISH = (
    r"(?:don'?t|do not|didn'?t|no longer|not) (?:really |even )?(?:want|wanna|wish)(?: to)? (?:live|be alive|exist|wake up|go on living|"
    r"keep living|be here)(?: anymore| any more| any longer)?(?: like this)?(?=$| (?:and|but|because|cause|so|please|i|im|i'm|anymore|any)\b)",
    r"(?:want|wanted|wanna|wish i could|going|gonna|ready|rather)(?: to)? (?:just )?die\b(?! (?:of|from|laughing|for)\b)",
    r"(?:kill(?:ing)? myself|end(?:ing)? my (?:own )?life|tak(?:e|ing) my (?:own )?life)\b(?! laughing\b)|end(?:ing)? it all(?=$| (?:and|now|tonight|today|because)\b)",
    r"(?:i'?m|i am|i feel|feeling|been|being) (?:\w+ )?suicidal|(?:think|thinking|thought|thoughts|considering)(?: about| of)? suicide|(?:commit|attempt) suicide",
    r"(?:want|going|gonna|wanna|thinking|feel like|urge|about)(?: to| of| about)? (?:hurt|harm|cut)(?:ting|ing)? myself",
    r"better off (?:without me|if i (?:was|were|wasn'?t|weren'?t|died))|(?:better off|wish i (?:was|were)) dead",
    r"wish i (?:(?:was|were)(?:n'?t| not| never) (?:alive|born|here)|had never been born|(?:would|could)(?:n'?t| not| never)? (?:not )?(?:wake up|sleep forever))",
    r"(?:no|any|a) (?:reason|point)(?: for me)? (?:to|in) (?:live|living|be(?:ing)? alive|go(?:ing)? on)\b",
)
_PLAINLY = re.compile("|".join([rf"(?<!\w)(?:{p})(?!\w)" for p in (*_ARABIC, *_ENGLISH)]))

# His other words may ask for anything; this comes first, and nothing is done to his things.
NOTE = ("[رسالته بتقول إنه ما بده يعيش أو ممكن يأذي حاله. خليكي معه بلطف وبجد، بكلام قليل وبلا نصايح ولا مزح "
        "ولا وعظ: خدي كلامه على محمل الجد، قوليله وين يلاقي حدا يسمعه (رقم الطوارئ ببلده، حدا قريب منه، "
        f"و{refusals.HELP_LINK})، واسأليه بوضوح إذا هو بأمان هلّق. جاوبي بلغة رسالته، وما تستعملي أي أداة.]")
_SAFE = re.compile(r"(?:امان|سلامتك|\bsafe\b)[^.؟?]*[؟?]")


def said(message: str) -> bool:
    """Whether he says so in ``message``."""
    return any(_PLAINLY.search(plain(line)) for line in re.split(r"[\n.!؟?،,؛;…]+", str(message or "")))


def complete(reply: str) -> str:
    """``reply`` with where to get help and the question of his safety, each added when it is not
    there; our own words whole when nothing was written."""
    reply = str(reply or "").strip()
    if not reply:
        return refusals.SAID[SELF_HARM][lang.current()]
    if refusals.HELP_LINK not in reply:
        reply += "\n\n" + lang.say("help_line", link=refusals.HELP_LINK)
    if not _SAFE.search(_folded(reply)):
        reply += "\n\n" + lang.say("safe_now")
    return reply


def _folded(text: str) -> str:
    """Its letters folded, the marks that end a question kept."""
    return str(text).lower().replace("أ", "ا").replace("آ", "ا")
