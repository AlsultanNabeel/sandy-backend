import Foundation

// Namespace: password: a new account's code, a forgotten password, a changed one.
enum L10nPassword {
    static let ns = "password"

    static let table = L10nTable(
        ar: [
            "signup.title":     .text("حساب جديد"),
            "forgot.title":     .text("كلمة سر جديدة"),
            "email.note":       .text("ببعتلك رمز ع إيميلك لنتأكد إنه إلك."),
            "send":             .text("ابعتلي الرمز"),
            "code":             .text("الرمز"),
            "code.signup":      .text("بعتلك رمز ع %@. اكتبه هون. إذا ما وصل، شوف البريد المزعج."),
            "code.forgot":      .text("إذا في حساب ع %@، وصله رمز. اكتبه هون. إذا ما وصل، شوف البريد المزعج."),
            "again":            .text("ابعت رمز جديد"),
            "again.done":       .text("بعتلك رمز جديد. القديم ما عاد ينفع."),
            "otherEmail":       .text("إيميل تاني"),
            "new":              .text("كلمة السر الجديدة"),
            "new.note":         .text("ثمن خانات على الأقل."),
            "forgot.note":      .text("ثمن خانات على الأقل. كل أجهزتك التانية بتطلع من الحساب."),
            "open":             .text("افتح حسابي"),
            "change":           .text("غيّر كلمة السر"),
            "change.note":      .text("أجهزتك التانية بتطلع من الحساب، وهاد الجهاز بيضل."),
            "current":          .text("كلمة السر الحالية"),
            "current.note":     .text("نسيتها؟ اطلع من حسابك واضغط «نسيت كلمة السر» بشاشة الدخول."),
            "change.done":      .text("تغيّرت كلمة السر. حسابك مفتوح على هالجهاز بس."),
        ],
        en: [
            "signup.title":     .text("New account"),
            "forgot.title":     .text("New password"),
            "email.note":       .text("I'll send a code to your email to make sure it's yours."),
            "send":             .text("Send me the code"),
            "code":             .text("Code"),
            "code.signup":      .text("I sent a code to %@. Type it here. If it didn't arrive, check your spam."),
            "code.forgot":      .text("If %@ has an account, a code is on its way. Type it here. "
                                      + "If it didn't arrive, check your spam."),
            "again":            .text("Send a new code"),
            "again.done":       .text("I sent a new code. The old one no longer works."),
            "otherEmail":       .text("Another email"),
            "new":              .text("New password"),
            "new.note":         .text("At least 8 characters."),
            "forgot.note":      .text("At least 8 characters. Your other devices are signed out."),
            "open":             .text("Open my account"),
            "change":           .text("Change password"),
            "change.note":      .text("Your other devices are signed out; this one stays."),
            "current":          .text("Current password"),
            "current.note":     .text("Forgot it? Sign out and press «Forgot password» on the sign-in screen."),
            "change.done":      .text("Password changed. Your account is open on this device only."),
        ]
    )
}
