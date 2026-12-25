"""The hub's sentences (`features/hub.py`, `api/hub_api.py`), in both languages. `lang.PHRASES` takes
them in: say one with `lang.say`, as any other."""

PHRASES = {
    "hub_question_gone": {"ar": "هالسؤال خلص وقته، اسألني من جديد.", "en": "That question timed out. Just ask me again."},
    "hub_result": {"ar": "نتيجة «{title}»", "en": "From «{title}»"},
    "hub_job_done": {"ar": "خلصت «{title}»", "en": "Finished «{title}»"},
    "hub_job_failed": {"ar": "ما خلصت «{title}»", "en": "Didn't finish «{title}»"},
    "hub_skill_draft": {"ar": "مسودة مهارة «{name}»", "en": "Draft skill «{name}»"},
    "hub_fill_held": {"ar": "نموذج على {site} ناطر موافقتك", "en": "A form on {site} waits for your yes"},
    "hub_fill_needs": {"ar": "نموذج على {site} ناقصه معلومات", "en": "A form on {site} needs a few details"},
    "hub_fill_handed": {"ar": "نموذج على {site} بين إيديك", "en": "A form on {site} is in your hands"},
    "hub_question": {"ar": "سؤال ناطر جوابك", "en": "A question waiting for your answer"},
    "hub_robot_news": {"ar": "شو الجديد: روبوتك صار على نسخة {version}",
                       "en": "What's new: your robot is on version {version}"},
    "hub_suggestion": {"ar": "اقتراح", "en": "A suggestion"},
    # His answer from the hub, kept in the conversation as his line.
    "hub_said_yes": {"ar": "اه", "en": "Yes"},
    "hub_said_no": {"ar": "لا", "en": "No"},
}
