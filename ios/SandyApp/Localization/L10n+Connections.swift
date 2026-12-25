import Foundation

// Namespace: connections — the outside services he connects to Sandy (Features/Connections/).
enum L10nConnections {
    static let ns = "connections"

    static let table = L10nTable(
        ar: [
            "title": .text("الخدمات"),
            "footer": .text("ساندي بتقرا منها لما تسألها، وما بتغيّر ولا بتبعت إشي فيها إلا بعد موافقتك. كلمة السر بتكتبها عند الخدمة نفسها، وساندي ما بتشوفها."),
            "own": .text("خدمات ضفتها إنت"),
            "status.on": .text("موصولة"),
            "status.expired": .text("دخولك انتهى، سجّل كمان مرة"),
            "status.off": .text("مش موصولة"),
            "status.not_ready": .text("لسا مش جاهزة"),
            "connect": .text("اربطها"),
            "again": .text("سجّل دخول"),
            "remove": .text("افصلها"),
            "removeAsk": .text("تفصل هالخدمة؟"),
            "removeNote": .text("ساندي بتنسى دخولك عليها. بترجّعها وقت ما بدك بتسجيل دخول جديد."),
            "manage": .text("اختار المشاريع اللي بتشوفها"),
            "add": .text("ضيف خدمة"),
            "address": .text("عنوان الخدمة"),
            "addNote": .text("حط عنوان الربط اللي بتعطيك إياه الخدمة للمساعدات الذكية. ضيف بس خدمة بتثق فيها: اللي بتسأله ساندي منها بيوصلها."),
            "loadFailed": .text("ما قدرت أجيب الخدمات، اسحب لتحت وجرّب كمان مرة."),
            "failed": .text("ما زبط الربط، جرّب كمان مرة."),
            "refused": .text("ما انربطت: الخدمة ما أعطت الإذن."),
            "removeFailed": .text("ما انفصلت، جرّب كمان مرة."),
        ],
        en: [
            "title": .text("Services"),
            "footer": .text("Sandy reads from them when you ask, and changes or sends nothing there without your yes. You type your password on the service's own page; Sandy never sees it."),
            "own": .text("Services you added"),
            "status.on": .text("Connected"),
            "status.expired": .text("Your sign-in ended, sign in again"),
            "status.off": .text("Not connected"),
            "status.not_ready": .text("Not ready yet"),
            "connect": .text("Connect"),
            "again": .text("Sign in"),
            "remove": .text("Disconnect"),
            "removeAsk": .text("Disconnect this service?"),
            "removeNote": .text("Sandy forgets your sign-in there. You can bring it back any time by signing in again."),
            "manage": .text("Pick the repositories she sees"),
            "add": .text("Add a service"),
            "address": .text("The service's address"),
            "addNote": .text("Put the address the service gives for AI assistants. Add only one you trust: what Sandy asks it reaches it."),
            "loadFailed": .text("Couldn't load the services. Pull down to try again."),
            "failed": .text("It didn't connect. Try again."),
            "refused": .text("Not connected: the service didn't give permission."),
            "removeFailed": .text("It wasn't disconnected. Try again."),
        ]
    )
}
