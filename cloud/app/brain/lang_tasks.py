"""What she says of a task's hour, its report, and a check that can read nothing (`lang.PHRASES`)."""

PHRASES = {
    "every_at": {"ar": "{every} الساعة {at}", "en": "{every} at {at}"},
    "task_changes_report": {"ar": "أبعتلك شو لقيت كل مرة، حتى لو ما تغيّر إشي",
                            "en": "to send you what I find every time, changed or not"},
    "task_same": {"ar": "هاي المهمة موجودة أصلاً باسم «{title}»، ما عملت وحدة تانية.",
                  "en": "That task is already there as «{title}», so I didn't make a second one."},
    "task_no_such_list": {"ar": "ما عندك قائمة اسمها «{name}»، فما بقدر أراقبها.",
                          "en": "You have no list called «{name}», so I can't watch it."},
    "task_no_such_project": {"ar": "ما عندك مشروع اسمه «{name}»، فما بقدر أراقبه.",
                             "en": "You have no project called «{name}», so I can't watch it."},
    "task_no_such_kind": {"ar": "ما فهمت شو أراقب بـ«{name}».", "en": "I don't know what to watch by «{name}»."},
    "task_skill_missing": {"ar": "ما عندك مهارة شغّالة اسمها «{name}».", "en": "You have no active skill called «{name}»."},
    "task_skill_gone": {"ar": "المهارة اللي بتشتغل فيها هالمهمة موقّفة أو انحذفت، فهالمرة اشتغلت بلاها.",
                        "en": "The skill this task works by is off or was deleted, so this time it ran without it."},
    "state_of": {"ar": "{name}: {state}", "en": "{name}: {state}"},
    "state_on": {"ar": "شغّال", "en": "on"},
    "state_off": {"ar": "مطفي", "en": "off"},
    "state_unknown": {"ar": "مش معروف وضعه", "en": "state not known"},
    "state_no_name": {"ar": "بلا اسم", "en": "no name"},
}
