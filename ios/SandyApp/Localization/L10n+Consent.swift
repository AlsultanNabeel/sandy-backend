import Foundation

// Namespace: consent — the screen right after sign-in that asks before anything of his goes
// to the AI services (Features/Onboarding/ConsentView.swift). Each row names a kind of data
// and, on its own line, the services it goes to, so no English sits inside an Arabic line.
// What it names must match site/privacy.html; a change to it moves
// `users_store.AI_CONSENT_VERSION` so everyone is asked again.
enum L10nConsent {
    static let ns = "consent"

    static let table = L10nTable(
        ar: [
            "title":        .text("قبل ما نبلّش"),
            "intro":        .text("عشان أفهمك وأجاوبك، كلامك بيروح لخدمات ذكاء اصطناعي برّا. هيك بالزبط:"),
            "chatTitle":    .text("رسائلك وصورك وملفاتك"),
            "chatBody":     .text("عشان أفهمك وأجاوبك. التانية احتياط بس لما الأولى تتعطّل."),
            "chatTo":       .text("Microsoft Azure OpenAI · OpenAI"),
            "voiceTitle":   .text("صوتك بالمكالمات ووضع الاستماع"),
            "voiceBody":    .text("عشان أسمعك وأحكي معك. الصوت ما بينحفظ."),
            "voiceTo":      .text("Google Gemini"),
            "memoryTitle":  .text("اللي بتذكّره عنك"),
            "memoryBody":   .text("مع كل طلب، بس الجزء اللي بيلزم الجواب، لنفس الخدمات فوق."),
            "webTitle":     .text("البحث والمواقع"),
            "webBody":      .text("كلمات البحث، والصفحات اللي بفتحها إلك."),
            "webTo":        .text("Exa · Steel"),
            "promise":      .text("ما حدا بيبيع بياناتك وما في إعلانات. بتقدر تمسح كل إشي من الإعدادات."),
            "agree":        .text("موافق، يلا"),
            "decline":      .text("مش هلق"),
            "declineNote":  .text("بدون موافقتك ما بقدر أشتغل، فبتطلع من حسابك."),
            "failed":       .text("ما قدرت أحفظ موافقتك. جرّب كمان مرّة."),
        ],
        en: [
            "title":        .text("Before we start"),
            "intro":        .text("To understand and answer you, what you say goes to outside AI services. Exactly this:"),
            "chatTitle":    .text("Your messages, photos and files"),
            "chatBody":     .text("To understand and answer you. The second is a backup, only when the first fails."),
            "chatTo":       .text("Microsoft Azure OpenAI · OpenAI"),
            "voiceTitle":   .text("Your voice in calls and listening mode"),
            "voiceBody":    .text("To hear you and talk back. The audio is not kept."),
            "voiceTo":      .text("Google Gemini"),
            "memoryTitle":  .text("What I remember about you"),
            "memoryBody":   .text("With each request, only the part the answer needs, to the same services."),
            "webTitle":     .text("Searches and websites"),
            "webBody":      .text("Your search words, and the pages I open for you."),
            "webTo":        .text("Exa · Steel"),
            "promise":      .text("Your data is never sold and there are no ads. You can erase everything in Settings."),
            "agree":        .text("I agree"),
            "decline":      .text("Not now"),
            "declineNote":  .text("I can't work without it, so you'll be signed out."),
            "failed":       .text("Couldn't save your answer. Try again."),
        ]
    )
}
