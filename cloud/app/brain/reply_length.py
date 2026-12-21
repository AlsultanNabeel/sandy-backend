"""How long her replies are: the one rule on it, for the chat, the call and the robot.

Nothing else in a prompt says how long a reply is: five lines once did, each a little
differently, and the call's «one or two sentences at most» beat the exception written for a long
answer. It goes after the persona, the rules and the channel line, so it is the last word; the
rules he agreed to (`rules_store`) come after it and win. What is about one thing only stays with
it: the few words around a tool on the call (`voice_ws/tools`), an opened skill's note
(`tools_skills.NOTE`).
"""

from __future__ import annotations

TITLE = "طول الرد (القاعدة الوحيدة للطول):"

_COMMAND = ("- أمر نفّذتيه (a command: جهاز، إضافة، حذف، تذكير): تأكيد بجملة قصيرة وحدة، دايماً. "
            "One short sentence.")

_AUTO = ("- غير هيك على قد سؤاله: دردشة أو سؤال بسيط جملة لتلات جمل؛ ولما المحتوى نفسه هو الجواب (شرح، رأي، "
         "استشارة، عصف ذهني، تلخيص، قراءة قائمة أو مصاريف) جاوبي كامل وما تختصري المحتوى. "
         "Match the question: small talk is short, content he asked for comes whole.")

_HERSELF = ("- «مين إنتِ؟»، «احكيلي عنك»، «شو رؤيتك؟»، «شو ميزاتك؟» («who are you?»، «what's your vision?»، "
            "«what can you do?») جوابها طويل ومفصّل. إذا بدفترك مهارة عنها، افتحيها بـ skill_open أول "
            "واحكي منها كاملة. Open the matching skill first and tell it in full.")

_NOW = ("- طلبه بهالرسالة بيغلب: «اختصري»، «باختصار»، «طوّلي»، «بالتفصيل» («briefly»، «in detail»)، "
        "وطول خطوات مهارة فتحتيها.")


def rule(user_id: str) -> str:
    """The rule for this account's replies."""
    return "\n".join((TITLE, _COMMAND, _AUTO, _HERSELF, _NOW))
