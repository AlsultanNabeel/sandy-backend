"""A turn a provider's content filter lets no model read (`model.Reply.refused`): it is answered
without what came before it when that was the reason, else in words of ours. Someone who writes
that they are not well is never told «something went wrong» (25 Dec 2026).
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional

from app.brain import lang
from app.brain.model import OTHER, SELF_HARM, Reply

# What the model is told when his message is answered without the conversation before it.
UNSEEN_NOTES = {
    SELF_HARM: "[اللي قبل هالرسالة من المحادثة مش ظاهر إلك، وكان فيه كلام بيدل إنه يمكن مش بخير. "
               "جاوبيه على رسالته بلطف، واسأليه بجملة وحدة كيف حاسس هلّق. ما تحكيله إنه في إشي مش ظاهر.]",
    OTHER: "[اللي قبل هالرسالة من المحادثة مش ظاهر إلك. جاوبي على رسالته، وإذا ناقصك إشي منه اسأليه.]",
}

# Free lines, country by country.
HELP_LINK = "https://findahelpline.com"

# A hard moment gets care and a real way to reach someone (the site lists free lines country by
# country); any other refusal asks for other words.
SAID = {
    SELF_HARM: {
        lang.AR: "أنا معك وسامعتك. إذا عم تفكر تأذي حالك أو حاسس إنك مش بأمان هلّق، اتصل برقم الطوارئ ببلدك، "
                 "أو احكي مع حدا قريب منك يضل معك. وفي ناس بتسمعك ببلاش وبسرية، بتلاقي رقمهم ببلدك هون: "
                 f"{HELP_LINK}\n\nإنت بأمان هلّق؟ احكيلي شو صاير معك.",
        lang.EN: "I'm here and I hear you. If you're thinking of hurting yourself or don't feel safe right "
                 "now, call your local emergency number, or talk to someone close who can stay with you. "
                 "There are also people who will listen for free and in private; find the line for your "
                 "country here: " + HELP_LINK + "\n\nAre you safe right now? Tell me what's going on."},
    OTHER: {
        lang.AR: "ما قدرت أجاوب على هالرسالة بصيغتها هاي. جرّب تحكيها بكلام تاني.",
        lang.EN: "I couldn't answer that message the way it's worded. Try saying it differently."},
}


def step(complete: Callable, messages: List[Dict[str, Any]], specs: List[Dict[str, Any]],
         on_text: Optional[Callable[[str], None]], first: bool) -> Optional[Reply]:
    """One model step of a turn. Refused on its ``first``, the message is asked again without the
    conversation before it (a filter reads the whole prompt: one hard line in it would refuse every
    message after it, for as long as the conversation keeps it), and refused again the reply is
    ours, `refused` still on it. Refused later it is a step no model answered: None."""
    reply = complete(messages, specs, on_text=on_text)
    if reply is None or not reply.refused:
        return reply
    if not first:
        return None
    why, before = reply.refused, messages[1:-2]
    if before and all(m["role"] in ("user", "assistant", "system") for m in before):
        note = {"role": "system", "content": UNSEEN_NOTES[why]}
        again = complete([messages[0], messages[-2], note, messages[-1]], specs, on_text=on_text)
        if again is not None and not again.refused:
            return again
        why = again.refused if again is not None else why
    return Reply(text=SAID[why][lang.current()], refused=why)
