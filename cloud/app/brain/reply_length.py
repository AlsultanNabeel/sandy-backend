"""How long her replies are: the one rule on it, for the chat, the call and the robot.

Nothing else in a prompt says how long a reply is: five lines once did, each a little
differently, and the call's «one or two sentences at most» beat the exception written for a long
answer. It goes after the persona, the rules and the channel line, so it is the last word; the
rules he agreed to (`rules_store`) come after it and win. What is about one thing only stays with
it: the few words around a tool on the call (`voice_ws/tools`), an opened skill's note
(`tools_skills.NOTE`).
"""

from __future__ import annotations

import logging

from pymongo.errors import PyMongoError

logger = logging.getLogger(__name__)

TITLE = "طول الرد (القاعدة الوحيدة للطول):"

_COMMAND = ("- أمر نفّذتيه (a command: جهاز، إضافة، حذف، تذكير): تأكيد بجملة قصيرة وحدة، دايماً. "
            "One short sentence.")

# In the chat a reply is read, and a reply longer than its question tired his eye (27 Dec 2026):
# the answer first and little after it, unless he asked for something long. A call keeps `_CHOICE`.
_CHAT_AUTO = ("- غير هيك الجواب نفسه أول كلمة، وعلى قد سؤاله: جملة لتلات جمل، وهيك كمان رأيك ونصيحتك "
              "وجواب عن الدنيا. أطول بس لما طلب هو إشي طويل (شرح، تفصيل، خطة، نص، مقارنة، تلخيص، أفكار) أو "
              "قراية اللي عنده (قائمة، مصاريف، مواعيد): هاد بيوصله كامل، بلا حشو. "
              "بلا مقدمة، ولا إعادة لسؤاله، ولا جملة بالآخر بتلخّص اللي قلتيه أو بتعرض تساعدي بإشي تاني. "
              "واللي لازم يعرفه ما بينقص عشان الطول: شو ما زبط، التحذير، المبلغ، الموعد، وشو ناطر موافقته. "
              "The answer comes first, in one to three short sentences, an opinion or advice too. Longer only for "
              "something long he asked for, or for reading out what he has: that comes whole. No opening, no closing "
              "summary, no offer of more help. Never drop what failed, a warning, an amount, a date, or what waits for his yes.")

# His choice (`users_store.REPLY_LENGTHS`), for everything but a command.
_CHOICE = {
    "auto": ("- غير هيك على قد سؤاله: دردشة أو سؤال بسيط جملة لتلات جمل؛ ولما المحتوى نفسه هو الجواب (شرح، "
             "رأي، استشارة، عصف ذهني، تلخيص، قراءة قائمة أو مصاريف) جاوبي كامل وما تختصري المحتوى. "
             "Match the question: small talk is short, content he asked for comes whole."),
    "short": ("- هو مختار ردود قصيرة: جملة أو جملتين. قائمة أو تلخيص طلبه بتقريه كامل بس بلا مقدمات ولا "
              "تعليق. He chose short replies: one or two sentences; a list he asked for is read whole."),
    "normal": ("- هو مختار ردود متوسطة: تلات لخمس جمل، والمحتوى اللي طلبه كامل. He chose medium "
               "replies: three to five sentences, content he asked for whole."),
    "long": ("- هو مختار ردود طويلة: اشرحي بتفاصيل وأمثلة وأسباب، حتى بالسؤال البسيط. He chose long "
             "replies: details, examples and reasons."),
}

_HERSELF = ("- «مين إنتِ؟»، «احكيلي عنك»، «شو رؤيتك؟»، «شو ميزاتك؟» («who are you?»، «what's your vision?»، "
            "«what can you do?») جوابها طويل ومفصّل. إذا بدفترك مهارة عنها، افتحيها بـ skill_open أول "
            "واحكي منها كاملة. Open the matching skill first and tell it in full.")
_HERSELF_SHORT = ("- «مين إنتِ؟»، «شو رؤيتك؟»، «شو ميزاتك؟» («who are you?»): إذا بدفترك مهارة عنها، افتحيها "
                  "بـ skill_open أول ولخّصيها، واعرضي تكمّلي. Sum it up and offer the rest.")

_NOW = ("- طلبه بهالرسالة بيغلب: «اختصري»، «باختصار»، «طوّلي»، «بالتفصيل» («briefly»، «in detail»)، "
        "وطول خطوات مهارة فتحتيها.")


def rule(user_id: str, chat: bool = False) -> str:
    """The rule for this account's replies, by his choice; ``chat`` for one that is read."""
    from app.features import users_store

    try:
        length = users_store.get_persona(user_id)["reply_length"]
    except PyMongoError as exc:
        logger.warning("[reply_length] his choice was not read, auto it is: %s", exc)
        length = "auto"
    if length not in _CHOICE:
        length = "auto"
    return "\n".join((TITLE, _COMMAND, _CHAT_AUTO if chat and length == "auto" else _CHOICE[length],
                      _HERSELF_SHORT if length == "short" else _HERSELF, _NOW))
