"""What the server says about the account itself, in both languages; part of `lang.PHRASES`."""
from __future__ import annotations

ACCOUNT = {
    "account_partial_reset": {"ar": "ما انمسح كل شي، في جزء ضل. جرّب كمان مرّة وبكمّل من وين وقفت.",
                              "en": "Not everything was erased, some is left. Try again and I'll carry on from where I stopped."},
    "account_partial_delete": {"ar": "ما انحذف كل شي، في جزء ضل وحسابك لسا موجود. سجّل دخولك من جديد "
                                     "وجرّب الحذف كمان مرّة، وبكمّل من وين وقفت.",
                               "en": "Not everything was deleted, some is left and your account still exists. "
                                     "Sign in again and delete once more, and I'll carry on from where I stopped."},
    "signup_closed": {"ar": "التسجيل بدعوة هلق. إذا عندك حساب سجّل دخولك فيه.",
                      "en": "New accounts are by invitation for now. If you have one, sign in to it."},
    "sign_in_busy": {"ar": "في ضغط على الدخول هاللحظة. جرّب بعد شوي.",
                     "en": "Sign-in is busy right now. Try again in a moment."},
    "account_unavailable": {"ar": "ما قدرت أحذف الحساب هلق، وما انمسح ولا شي. جرّب كمان شوي.",
                            "en": "I couldn't delete the account right now, and nothing was erased. Try again in a bit."},
    # ── signing in: one-time codes, the password, one account per person ──
    "code_mail_subject": {"ar": "ساندي: رمزك {code}", "en": "Sandy: your code is {code}"},
    "code_mail_body": {
        "ar": "أهلاً! هاد رمزك لحسابك عند ساندي:\n\n{code}\n\nاكتبه بالتطبيق خلال {minutes} دقيقة. بينفع مرة وحدة.\n"
              "ما تعطيه لحدا، ولا إذا قال إنه من ساندي.\n\nإذا مش إنت اللي طلبته، تجاهله وما رح يتغيّر شي.",
        "en": "Hi! This is your code for your Sandy account:\n\n{code}\n\nType it in the app within {minutes} minutes. "
              "It works once.\nDon't give it to anyone, even if they say they're from Sandy.\n\n"
              "If it wasn't you, ignore it and nothing will change."},
    "password_mail_subject": {"ar": "ساندي: تغيّرت كلمة السر", "en": "Sandy: your password changed"},
    "password_mail_body": {
        "ar": "كلمة سر حسابك عند ساندي تغيّرت هلق، وكل جهاز تاني طلع من الحساب.\n\n"
              "إذا مش إنت، افتح التطبيق واضغط «نسيت كلمة السر» وحط وحدة جديدة.",
        "en": "The password of your Sandy account just changed, and every other device was signed out.\n\n"
              "If it wasn't you, open the app, press «Forgot password» and set a new one."},
    "bad_email": {"ar": "الإيميل مش صحيح.", "en": "That email isn't valid."},
    "weak_password": {"ar": "كلمة السر لازم ثمن خانات على الأقل.",
                      "en": "The password needs at least 8 characters."},
    "long_password": {"ar": "كلمة السر أطول من اللازم.", "en": "That password is too long."},
    "too_many_attempts": {"ar": "محاولات كتير. استنى ربع ساعة وجرّب كمان مرة.",
                          "en": "Too many attempts. Wait fifteen minutes and try again."},
    "codes_too_many": {"ar": "انطلبت رموز كتير لهالإيميل اليوم. جرّب بكرا.",
                       "en": "Too many codes were asked for this email today. Try again tomorrow."},
    "code_unavailable": {"ar": "ما قدرت أبعت رمز هلق. جرّب بعد شوي.",
                         "en": "I can't send a code right now. Try again in a bit."},
    "wrong_code": {"ar": "الرمز غلط أو خلص وقته. تأكد منه أو اطلب واحد جديد.",
                   "en": "That code is wrong or has expired. Check it or ask for a new one."},
    "wrong_password": {"ar": "كلمة السر الحالية غلط.", "en": "The current password is wrong."},
    "no_password": {"ar": "حسابك بيفتح بدون كلمة سر.", "en": "Your account opens without a password."},
    "password_not_saved": {"ar": "ما قدرت أغيّر كلمة السر، ولسا القديمة شغالة. جرّب كمان شوي.",
                           "en": "I couldn't change the password; the old one still works. Try again in a bit."},
    # An account from before addresses were confirmed: its owner opens it his old way once.
    "older_password": {
        "ar": "في حساب قديم بهالإيميل وكلمة سر. اضغط «نسيت كلمة السر» مرة وحدة لتأكّد إنه إلك، "
              "وبعدها هالطريقة بتفتح نفس الحساب.",
        "en": "There's an older account with this email and a password. Press «Forgot password» once to show "
              "it's yours, and then this way opens the same account."},
    "older_google": {"ar": "حسابك بهالإيميل مفتوح بجوجل. ادخل بجوجل مرة وحدة، وبعدها هالطريقة بتفتح نفس الحساب.",
                     "en": "Your account with this email opens with Google. Sign in with Google once, and then "
                           "this way opens the same account."},
    "older_apple": {"ar": "حسابك بهالإيميل مفتوح بآبل. ادخل بآبل مرة وحدة، وبعدها هالطريقة بتفتح نفس الحساب.",
                    "en": "Your account with this email opens with Apple. Sign in with Apple once, and then "
                          "this way opens the same account."},
    "account_elsewhere": {"ar": "هالإيميل لحساب تاني، وما بقدر أفتحه من هون. ادخل بالطريقة اللي فتحته فيها.",
                          "en": "This email belongs to another account, and I can't open it from here. "
                                "Sign in the way you opened it."},
}
