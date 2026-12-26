"""The sentences about what is outside her: the database, services, web pages, people, photos and
devices. `lang.PHRASES` takes them in: say one with `lang.say`, as any other."""

PHRASES = {
    "database_unreachable": {"ar": "مش قادرة أوصل لبياناتك هلّق، والمشكلة من عندي. جرّب كمان شوي.",
                             "en": "I can't reach your data right now, and it's on my side. Try again in a bit."},
    "message_too_long": {"ar": "رسالتك أطول من {n} حرف وما بقدر أقراها كلها. قسّمها على رسالتين.",
                         "en": "Your message is over {n} letters, more than I can read at once. Split it in two."},
    "image_no_prompt": {"ar": "احكيلي شو بدك أرسم.", "en": "Tell me what you want me to draw."},
    "image_prompt_too_long": {"ar": "كلامك عن الصورة أطول من {n} حرف. اختصره شوي.",
                              "en": "Your words about the picture are over {n} letters. Make them shorter."},
}
