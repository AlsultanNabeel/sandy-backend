"""What an alert of `features/monitor.py` says, its title and its body: phrases of `lang`.
``alert_back`` is said when one is solved."""

PHRASES = {
    "alert_model_title": {"ar": "نموذج المحادثة واقف", "en": "The chat model is down"},
    "alert_model_body": {"ar": "ساندي ما عم توصل لنموذج المحادثة. رح أحكيلك لما يرجع.",
                         "en": "Sandy can't reach her chat model. You'll hear when it's back."},
    "alert_voice_title": {"ar": "المكالمات واقفة", "en": "Calls are failing"},
    "alert_voice_body": {"ar": "آخر مكالمات ما قدرت تفتح صوت ساندي. رح أحكيلك لما ترجع.",
                         "en": "The last calls couldn't open Sandy's voice. You'll hear when they work."},
    "alert_browser_title": {"ar": "المتصفح واقف", "en": "The browser is down"},
    "alert_browser_body": {"ar": "المتصفح ما عم يفتح جلسات. رح أحكيلك لما يرجع.",
                           "en": "The browser won't open sessions. You'll hear when it's back."},
    "alert_jobs_title": {"ar": "الشغل بالخلفية واقف", "en": "Background jobs stopped"},
    "alert_jobs_body": {"ar": "التذكيرات والمهام ما عم تمشي على وقتها. رح أحكيلك لما ترجع.",
                        "en": "Reminders and tasks aren't running on time. You'll hear when they do."},
    "alert_backup_title": {"ar": "النسخة الاحتياطية ما انعملت", "en": "The backup didn't run"},
    "alert_backup_body": {"ar": "آخر نسخة احتياطية سليمة صار عمرها أكتر من يوم.",
                          "en": "The last good backup is more than a day old."},
    "alert_robot_title": {"ar": "روبوتك مش متصل", "en": "Your robot is offline"},
    "alert_robot_body": {"ar": "روبوتك مش متصل من عشر دقايق. شوف الكهربا والواي فاي.",
                         "en": "Your robot has been offline for ten minutes. Check its power and Wi-Fi."},
    "alert_database_title": {"ar": "قاعدة البيانات وقفت", "en": "The database was down"},
    "alert_database_body": {"ar": "قاعدة البيانات وقفت.", "en": "The database was down."},
    "alert_back_title": {"ar": "انحلّت: {title}", "en": "Solved: {title}"},
    "alert_back_body": {"ar": "رجع كل شي تمام بعد {span}.", "en": "All good again after {span}."},
}
