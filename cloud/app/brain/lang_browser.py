"""What she says of a form before it is sent, and of a site her browser could not read
(`features/browser_said`, `browser_told`, `browser_door`): phrases of `lang`."""

PHRASES = {
    "fill_empty_required": {"ar": "فاضي وهو مطلوب", "en": "empty, and it is required"},
    "fill_asked": {"ar": "ما كتبت شي بـ{fields}، لأنك ما أعطيتني إياه. إذا بدك ينبعت، قلّي شو أحط.",
                   "en": "I didn't write anything in {fields}, since you didn't give it to me. Tell me what to put if "
                         "you want it sent."},
    "fill_asked_option": {"ar": "ما اخترت شي بـ«{field}»، والموجود: {options}. أيهم بدك؟",
                          "en": "I didn't pick anything in «{field}»; it has: {options}. Which one do you want?"},
    # What his yes does (its first line: what is read for his yes and said of it later), what will
    # go, and the question in its own words (`confirm.question`).
    "fill_summary": {"ar": "أبعت النموذج على {site}\nهاد اللي رح ينبعت:\n{fields}\nأبعته؟ (اه/لأ)",
                     "en": "send the form on {site}\nThis is what will be sent:\n{fields}\nShall I send it? (yes/no)"},
    "fill_held": {"ar": "عبّيت النموذج على {site}.", "en": "I filled the form on {site}."},
    "fill_only": {"ar": "عبّيت النموذج على {site} وما بعتته، لأنه مسموحلي أعبّي بس بهالموقع:\n{fields}\n"
                        "بتقدر تبعته إنت من «متصفح ساندي».",
                  "en": "I filled the form on {site} and didn't send it, since on this site I may only fill:\n{fields}\n"
                        "You can send it yourself from «Sandy's browser»."},
    # A page that never showed anything to read (`features/browser_door`).
    "door_refused": {"ar": "موقع {site} رفض يفتح لمتصفحي، فما قريت منه شي. افتحه إنت من عندك، أو قلّي موقع تاني أجرّبه.",
                     "en": "{site} refused to open for my browser, so I read nothing there. Open it yourself, or give "
                           "me another site to try."},
    "door_robot": {"ar": "موقع {site} طلب فحص إنه الزائر مش روبوت، وهاد ما بتجاوزه، فما قريت منه شي. افتحه إنت من "
                         "عندك، أو قلّي موقع تاني أجرّبه.",
                   "en": "{site} asked for a check that the visitor isn't a robot, and I don't get around those, so I "
                         "read nothing there. Open it yourself, or give me another site to try."},
    "door_blank": {"ar": "صفحة {site} طلعت عندي فاضية. بدك أجرّب كمان مرة، ولا موقع تاني؟",
                   "en": "The page on {site} came up empty for me. Shall I try again, or try another site?"},
    # A search that ended without what he asked for: the agent's own short reason.
    "browse_not_found": {"ar": "ما لقيت اللي طلبته على {site}: {why}\nبدك أجرّب موقع تاني؟",
                         "en": "I didn't find what you asked for on {site}: {why}\nShall I try another site?"},
}
