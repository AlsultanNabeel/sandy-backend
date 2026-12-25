"""The sentences of what she says about herself (`tools_self.py`, `self_answer.py`), in both
languages. `lang.PHRASES` takes them in: say one with `lang.say`, as any other."""

PHRASES = {
    "tool_said_self_state": {"ar": "حالتي وقطعي وقدراتي", "en": "my own state, parts and abilities"},
    "step_self_state": {"ar": "بتفقّد حالي", "en": "Checking myself"},
    # Her parts, as the reading has them.
    "self_robot_not_paired": {"ar": "ما في روبوت مربوط بحسابك، فما عندي قطع أفحصها.",
                              "en": "No robot is paired with your account, so I have no parts to check."},
    "self_robot_unknown": {"ar": "ما قدرت أقرا حالة الروبوت هلّق، فما بعرف إذا قطعي شغّالة.",
                           "en": "I couldn't read the robot's state just now, so I don't know if my parts work."},
    "self_robot_away": {"ar": "الروبوت مش واصل هلّق، فما بقدر أعرف إذا قطعي شغّالة: {parts}.",
                        "en": "The robot isn't connected right now, so I can't tell if my parts work: {parts}."},
    "self_robot_safe": {"ar": "الروبوت بوضع الأمان هلّق، فما بقدر أعرف إذا قطعي شغّالة: {parts}.",
                        "en": "The robot is in safe mode right now, so I can't tell if my parts work: {parts}."},
    "self_last_seen": {"ar": "آخر مرة كان واصل: {at}.", "en": "It was last connected at {at}."},
    "self_parts_ok": {"ar": "شغّال: {parts}.", "en": "Working: {parts}."},
    "self_parts_fault": {"ar": "فيه عطل: {parts}.", "en": "Has a fault: {parts}."},
    "self_parts_switched_off": {"ar": "مطفي: {parts}.", "en": "Switched off: {parts}."},
    "self_parts_unchecked": {"ar": "موجود وما عندي طريقة أفحصه: {parts}.",
                             "en": "There, but I have no way to check: {parts}."},
    "self_parts_unknown": {"ar": "ما بعرف حالته: {parts}.", "en": "I don't know the state of: {parts}."},
    # The last thing she did.
    "self_did_done": {"ar": "آخر إشي عملته ({at}): {what}{said}. وزبط.",
                      "en": "The last thing I did ({at}): {what}{said}. It worked."},
    "self_did_not": {"ar": "آخر إشي جرّبته ({at}): {what}. وما زبط{why}.",
                     "en": "The last thing I tried ({at}): {what}. It didn't work{why}."},
    "self_did_waiting": {"ar": "آخر إشي طلبته ({at}): {what}. ولسا ناطرة جوابك عليه.",
                         "en": "The last thing you asked for ({at}): {what}. It's still waiting for your answer."},
    "self_did_nothing": {"ar": "ما لقيت إشي عملته بآخر أسبوع.", "en": "I found nothing I did in the last week."},
    "self_did_unknown": {"ar": "ما قدرت أقرا شو عملت آخر مرة.", "en": "I couldn't read what I did last."},
    # On the call: she answered about herself without reading it.
    "voice_self_unread": {
        "ar": "[تنبيه من النظام، مش من المستخدم: سألك عن حالك وجاوبتي بلا ما تقري حالتك. نادي self_state مع "
              "about={about} هلّق، وإذا اللي حكيتيه مش مطابق صحّحيه بجملة قصيرة.]",
        "en": "[A note from the system, not the user: they asked about you and you answered without reading "
              "your state. Call self_state with about={about} now, and if what you said doesn't match, put "
              "it right in one short sentence.]"},
}
