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


def rule(user_id: str) -> str:
    """The rule for this account's replies, by his choice."""
    from app.features import users_store

    try:
        length = users_store.get_persona(user_id)["reply_length"]
    except PyMongoError as exc:
        logger.warning("[reply_length] his choice was not read, auto it is: %s", exc)
        length = "auto"
    return "\n".join((TITLE, _COMMAND, _CHOICE.get(length, _CHOICE["auto"]),
                      _HERSELF_SHORT if length == "short" else _HERSELF, _NOW))
