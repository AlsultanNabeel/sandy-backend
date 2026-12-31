import Foundation

// Namespace: control — the Home control surface (ControlView): devices, nodes,
// pairing, and add/edit sheets over the registry API. Mirrors the web
// dict/<ns>.js shape (kept flat). Strings live ONLY here (ar + en).
//
// Usage:  Text(lang.s("control.title"))
//         Text(String(format: lang.s("a.key"), n))   // %@ format keys
//
// NOTES on format keys (filled in code via String(format:)):
//   "ir.buttonsCount"   → count of remote buttons     (one %@)
//   "device.lastSeen"   → relative time string        (one %@)
//   "node.firmware"     → the robot's firmware version (one %@)
enum L10nControl {
    static let ns = "control"

    static let table = L10nTable(
        ar: [
            "timers.ask": .text("طفّي %@ بعد"),
            "timers.offLater": .text("اطفيه بوقت"),
            "devices": .text("أجهزتك"),
            // ── Entry point + screen ──
            "add":              .text("ضيف"),
            "teach.title":      .text("علّمني جهاز جديد"),
            "teach.hint":       .text("بعلّم الروبوت ريموت جهازك، مكيف أو تلفزيون، زر زر. بعدها بتتحكّم فيه من هون أو بالحكي."),
            "teach.needBoard":  .text("أول إشي اربط الروبوت، وبعدين بعلّمه ريموت أجهزتك."),
            "teach.start":      .text("يلا نبدأ"),
            "node.more":        .text("أكتر"),
            "node.update.check":   .text("افحص التحديثات"),
            "node.update.asked":   .text("الروبوت بيفحص هلّق، إذا في نسخة جديدة بيعيد تشغيل حاله خلال دقيقة"),
            "node.update.already": .text("طلبت منه يفحص قبل شوي. استنّى دقيقة وجرّب كمان مرة."),
            "node.update.offline": .text("الروبوت مش متصل هلّق. شغّله ووصّله بالواي فاي وجرّب كمان مرة."),
            "node.update.weak":    .text("واي فاي الروبوت ضعيف، فما رح ينزّل التحديث هلّق. قرّبه من الراوتر، أو اضغط «حدّث هلّق»."),
            "node.update.turnedDown": .text("الروبوت جرّب هالنسخة وما زبطت معه، فرجع لنسخته. بستنى نسخة أحدث."),
            "node.update.failed":  .text("ما قدرت أوصّل الطلب للروبوت. جرّب كمان شوي."),
            "node.update.now":     .text("حدّث هلّق"),
            "node.update.forced":  .text("الروبوت بيبلّش التحديث هلّق حتى لو الإشارة ضعيفة، إذا في نسخة جديدة. بيعيد تشغيل حاله لما يخلص."),
            "node.firmware":       .text("نسخة %@"),
            "device.open":      .text("افتح"),
            "state.on":         .text("شغّال"),
            "state.off":        .text("مطفي"),
            "timers.title": .text("بمواعيد"),
            "timers.turnOn":    .text("بيشتغل"),
            "timers.turnOff":   .text("بينطفي"),
            "timers.set":       .text("بيصير %@"),
            "timers.cancel":    .text("إلغاء"),
            "timers.cancelFailed": .text("ما قدرت ألغيه، جرّب كمان مرة"),
            "state.open":       .text("مفتوحة"),
            "state.closed":     .text("مسكّرة"),
            "state.playing":    .text("شغّال"),
            "state.paused":     .text("موقّف"),
            "ir.noButtonsShort": .text("لسا ما في أزرار"),
            "ir.buttonsCount":  .text("زر واحد|زرّين|%@ أزرار|%@ زر"),

            // ── Sections ──
            "section.nodes":    .text("وحدات ساندي"),

            // ── Loading / empty / offline ──
            "loading":          .text("بجيب أجهزتك…"),
            "offline":          .text("مفصولة"),
            "online":           .text("متّصلة"),
            "noRoom":           .text("بدون غرفة"),

            // ── Generic notices (Sandy voice) ──
            "loadFailed":   .text("ما قدرت أجيب أجهزتك. اسحب لتحت وجرّب كمان مرة."),
            "controlFailed":.text("ما زبط الأمر. جرّب كمان شوي."),
            "notReached":   .text("الأمر ما وصل للجهاز. جرّب كمان شوي."),
            "notConnected": .text("الجهاز مش متّصل هلّق، فما بعتّله الأمر. تأكّد إنه شغّال وعلى الشبكة."),
            "saveFailed":   .text("ما قدرت أحفظ. جرّب كمان شوي."),
            "deleteFailed": .text("ما قدرت أحذف. جرّب كمان مرة."),

            // ── Control widget labels ──
            "action.on":     .text("شغّل"),
            "action.off":    .text("طفّي"),
            "action.open":   .text("افتح"),
            "action.close":  .text("سكّر"),
            "action.stop":   .text("وقّف"),
            "action.pause":  .text("ثبّت"),
            "action.play":   .text("شغّل"),
            "dimmer.level":  .text("الإضاءة"),
            "dimmer.angle":  .text("الزاوية"),
            "dimmer.percent": .text("المستوى"),

            // ── Add / edit device sheet ──
            "device.add": .text("ضيف جهاز"),
            "device.addTitle":   .text("جهاز جديد"),
            "device.editTitle":  .text("تعديل الجهاز"),
            "device.delete":     .text("حذف"),
            "device.play":       .text("شغّل"),
            "device.choose":     .text("اختار"),
            "device.edit":       .text("تعديل"),

            "field.label":       .text("الاسم"),
            "field.labelPlaceholder": .text("مثلاً: نور الصالة"),
            "field.room":        .text("الغرفة (اختياري)"),
            "field.roomPlaceholder":  .text("مثلاً: الصالة"),
            "field.type":        .text("نوع التحكّم"),
            "field.transport":   .text("طريقة الوصل"),

            // Control types (display labels)
            "type.switch":  .text("مفتاح"),
            "type.dimmer":  .text("إضاءة متدرّجة"),
            "type.enum":    .text("خيارات"),
            "type.media":   .text("وسائط"),
            "type.cover":   .text("ستارة"),
            "type.ir":      .text("ريموت"),

            // Transport picker
            "transport.pickNode":.text("اختار الوحدة"),
            "transport.pickOutput":.text("اختار المخرج"),
            "transport.needNode":.text("اربط وحدة ساندي أول حتى تقدر توصل الجهاز فيها."),

            // Type-specific meta
            "meta.enumValues":   .text("الخيارات (افصلها بفاصلة)"),
            "meta.enumPlaceholder": .text("مثلاً: بطيء، متوسّط، سريع"),
            "meta.dimmerMin":    .text("أقل قيمة"),
            "meta.dimmerMax":    .text("أعلى قيمة"),

            // IR learn
            "ir.buttons":        .text("أزرار الريموت"),
            "ir.learnPlaceholder":.text("اسم الزر (مثلاً: تشغيل)"),
            "ir.learnFromCard":  .text("لزر جديد: احفظ، وبعدين افتح الجهاز وعلّمني الزر بكبسة من الريموت نفسه."),
            "ir.noButtons":      .text("لسا ما في أزرار محفوظة."),
            "ir.learnNew":       .text("علّم زر جديد"),
            "ir.learnStart":     .text("ابدأ"),
            "ir.learning":       .text("وجّه الريموت للوحدة واضغط الزر…"),
            "ir.learnAlertHint": .text("اكتب اسم الزر، وبعد ما تضغط ابدأ وجّه ريموتك للوحدة واضغط الزر المطلوب."),
            "ir.needNode":       .text("اربط الجهاز بوحدة أول عشان أتعلّم الأشعة."),
            "ir.learnTimeout":   .text("ما وصلتني إشارة. قرّب الريموت وجرّب كمان مرة."),
            "ir.learnFailed":    .text("ما قدرت أتعلّمه. جرّب كمان مرة."),

            // ── Pair / rename / unpair node sheet ──
            "node.pair":         .text("ربط وحدة"),
            "node.pairTitle":    .text("ربط وحدة ساندي"),
            "node.pairHeader":   .text("اكتب الكود المطبوع على الوحدة وأنا أربطها."),
            "node.code":         .text("كود الوحدة"),
            "node.codePlaceholder":.text("مثلاً: 8421"),
            "node.labelField":   .text("اسم الوحدة (اختياري)"),
            "node.labelPlaceholder":.text("مثلاً: ساندي الصالة"),
            "node.pairSubmit":   .text("اربط"),
            "node.already":      .text("الوحدة مربوطة عندك من قبل، وحدّثتلك بياناتها."),
            "node.pairFailed":   .text("الكود مش صح. تأكّد منه وجرّب كمان مرة."),
            "node.presenceHeader": .text("بعرض رمز من ستّ أرقام ع شاشتي. اكتبه هون."),
            "node.presenceField":  .text("الرمز اللي ع شاشتي"),
            "node.presenceSubmit": .text("تأكيد"),
            "node.presenceResend": .text("ابعت رمز جديد"),
            "node.presenceHint":   .text("الرمز بيضل خمس دقايق."),
            "node.presenceNotSent": .text("ما قدرت أوصل للوحدة. تأكد إنها شغّالة وع الواي فاي، وبعدين ابعت رمز جديد."),
            "node.presenceWrong":  .text("الرمز مش مطابق. قارنه باللي ع شاشتي."),
            "node.presenceExpired": .text("الرمز انتهى. ابعت رمز جديد."),
            "node.alreadyClaimed": .text("هاي الوحدة مربوطة بحساب تاني. لازم ترجّعها لضبط المصنع أول."),
            "node.notConnected": .text("الروبوت مش متصل هلّق، فما بعتتله الرمز. شغّله وتأكد إنه على شبكة البيت، واستنى دقيقة وجرّب كمان مرة."),
            "node.oneRobot":    .text("حسابك مربوط بروبوت تاني. الحساب إله روبوت واحد، ففك ربط الأول من شاشة الروبوت، وبعدين اربط هاد."),
            "node.tooMany":        .text("محاولات كتير. استنّى شوي وجرّب."),
            "node.rename":       .text("غيّر الاسم"),
            "node.renameTitle":  .text("تعديل اسم الوحدة"),
            "node.unpair":       .text("فكّ الربط"),
            "node.unpairConfirm": .text("بدك تفكّ ربط هاللوح؟ أجهزته بتنحذف، ولو هو شغّال بتنمسح شبكته منه."),
            // format: %@ = count of outputs

            // common
            "save":     .text("احفظ"),
            "text.send": .text("ابعت"),
            "text.dismiss": .text("رجّعي الوش"),
            "unknownType": .text("نوع تحكّم (%@) ما بيعرفه هاد الإصدار من التطبيق. حدّثه."),
        ],
        en: [
            "timers.ask": .text("Turn off %@ in"),
            "timers.offLater": .text("Turn off later"),
            "devices": .text("Your devices"),
            // ── Entry point + screen ──
            "add":              .text("Add"),
            "teach.title":      .text("Teach me a new device"),
            "teach.hint":       .text("I'll teach the robot your device's remote, an AC or a TV, one button at a time. Then you control it from here or by talking."),
            "teach.needBoard":  .text("First link the robot, then I'll teach it your remotes."),
            "teach.start":      .text("Let's start"),
            "node.more":        .text("More"),
            "node.update.check":   .text("Check for updates"),
            "node.update.asked":   .text("The robot is checking now. If there's a new version, it will restart itself within a minute."),
            "node.update.already": .text("You asked it to check a moment ago. Wait a minute and try again."),
            "node.update.offline": .text("The robot isn't connected right now. Turn it on, connect it to Wi-Fi and try again."),
            "node.update.weak":    .text("The robot's Wi-Fi is weak, so it won't download the update now. Move it closer to the router, or tap “Update now”."),
            "node.update.turnedDown": .text("The robot tried this version, it didn't work out, and it went back to its own. It waits for a newer one."),
            "node.update.failed":  .text("The request didn't reach the robot. Try again in a moment."),
            "node.update.now":     .text("Update now"),
            "node.update.forced":  .text("The robot is starting the update now, even on a weak signal, if there's a new version. It will restart itself when it's done."),
            "node.firmware":       .text("Version %@"),
            "device.open":      .text("Open"),
            "state.on":         .text("On"),
            "state.off":        .text("Off"),
            "timers.title": .text("Timed"),
            "timers.turnOn":    .text("Turns on"),
            "timers.turnOff":   .text("Turns off"),
            "timers.set":       .text("Set to %@"),
            "timers.cancel":    .text("Cancel"),
            "timers.cancelFailed": .text("Couldn't cancel it, try again"),
            "state.open":       .text("Open"),
            "state.closed":     .text("Closed"),
            "state.playing":    .text("Playing"),
            "state.paused":     .text("Paused"),
            "ir.noButtonsShort": .text("No buttons yet"),
            "ir.buttonsCount":  .text("%@ button|%@ buttons"),

            // ── Sections ──
            "section.nodes":    .text("Sandy nodes"),

            // ── Loading / empty / offline ──
            "loading":          .text("Loading your devices…"),
            "offline":          .text("Offline"),
            "online":           .text("Online"),
            "noRoom":           .text("No room"),

            // ── Generic notices (Sandy voice) ──
            "loadFailed":   .text("Couldn't load your devices. Pull to refresh."),
            "controlFailed":.text("The command didn't go through. Try again in a moment."),
            "notReached":   .text("The command didn't reach the device. Try again in a moment."),
            "notConnected": .text("The device isn't connected right now, so nothing was sent. Make sure it's on and online."),
            "saveFailed":   .text("Couldn't save. Try again in a moment."),
            "deleteFailed": .text("Couldn't delete. Try again."),

            // ── Control widget labels ──
            "action.on":     .text("On"),
            "action.off":    .text("Off"),
            "action.open":   .text("Open"),
            "action.close":  .text("Close"),
            "action.stop":   .text("Stop"),
            "action.pause":  .text("Pause"),
            "action.play":   .text("Play"),
            "dimmer.level":  .text("Brightness"),
            "dimmer.angle":  .text("Angle"),
            "dimmer.percent": .text("Level"),

            // ── Add / edit device sheet ──
            "device.add": .text("Add a device"),
            "device.addTitle":   .text("New device"),
            "device.editTitle":  .text("Edit device"),
            "device.delete":     .text("Delete"),
            "device.play":       .text("Play"),
            "device.choose":     .text("Choose"),
            "device.edit":       .text("Edit"),

            "field.label":       .text("Name"),
            "field.labelPlaceholder": .text("e.g. Living room light"),
            "field.room":        .text("Room (optional)"),
            "field.roomPlaceholder":  .text("e.g. Living room"),
            "field.type":        .text("Control type"),
            "field.transport":   .text("Connection"),

            // Control types (display labels)
            "type.switch":  .text("Switch"),
            "type.dimmer":  .text("Dimmer"),
            "type.enum":    .text("Options"),
            "type.media":   .text("Media"),
            "type.cover":   .text("Cover"),
            "type.ir":      .text("Remote"),

            // Transport picker
            "transport.pickNode":.text("Pick a node"),
            "transport.pickOutput":.text("Pick an output"),
            "transport.needNode":.text("Pair a Sandy node first so you can connect the device to it."),

            // Type-specific meta
            "meta.enumValues":   .text("Options (comma separated)"),
            "meta.enumPlaceholder": .text("e.g. low, medium, high"),
            "meta.dimmerMin":    .text("Min value"),
            "meta.dimmerMax":    .text("Max value"),

            // IR learn
            "ir.buttons":        .text("Remote buttons"),
            "ir.learnPlaceholder":.text("Button name (e.g. Power)"),
            "ir.learnFromCard":  .text("For a new button: save, then open the device and teach me the button by pressing it on the remote."),
            "ir.noButtons":      .text("No saved buttons."),
            "ir.learnNew":       .text("Learn a new button"),
            "ir.learnStart":     .text("Start"),
            "ir.learning":       .text("Point the remote at the node and press the button…"),
            "ir.learnAlertHint": .text("Name the button, then after you tap Start point your remote at the node and press it."),
            "ir.needNode":       .text("Bind this device to a node first so I can learn IR."),
            "ir.learnTimeout":   .text("No signal came through. Bring the remote closer and try again."),
            "ir.learnFailed":    .text("Couldn't learn it. Try again."),

            // ── Pair / rename / unpair node sheet ──
            "node.pair":         .text("Pair a node"),
            "node.pairTitle":    .text("Pair a Sandy node"),
            "node.pairHeader":   .text("Enter the code printed on the node and I'll pair it."),
            "node.code":         .text("Node code"),
            "node.codePlaceholder":.text("e.g. 8421"),
            "node.labelField":   .text("Node name (optional)"),
            "node.labelPlaceholder":.text("e.g. Living room Sandy"),
            "node.pairSubmit":   .text("Pair"),
            "node.already":      .text("This node was already paired, so I refreshed its details."),
            "node.pairFailed":   .text("That code isn't valid. Check it and try again."),
            "node.presenceHeader": .text("I'm showing a six-digit code on my screen. Type it here."),
            "node.presenceField":  .text("The code on my screen"),
            "node.presenceSubmit": .text("Confirm"),
            "node.presenceResend": .text("Send a new code"),
            "node.presenceHint":   .text("The code lasts five minutes."),
            "node.presenceNotSent": .text("I couldn't reach the node. Make sure it's on and on Wi-Fi, then send a new code."),
            "node.presenceWrong":  .text("That code doesn't match. Compare it with my screen."),
            "node.presenceExpired": .text("That code expired. Send a new one."),
            "node.alreadyClaimed": .text("This node belongs to another account. It needs a factory reset first."),
            "node.notConnected": .text("The robot isn't connected right now, so no code was sent. Turn it on, make sure it's on your home network, wait a minute and try again."),
            "node.oneRobot":    .text("Your account already has another robot. An account has one robot, so unlink that one from the robot screen first, then link this one."),
            "node.tooMany":        .text("Too many attempts. Wait a moment and try again."),
            "node.rename":       .text("Rename"),
            "node.renameTitle":  .text("Edit node name"),
            "node.unpair":       .text("Unpair"),
            "node.unpairConfirm": .text("Unpair this board? Its devices are deleted, and if it's on, its Wi-Fi is erased from it."),
            // format: %@ = count of outputs

            // common
            "save":     .text("Save"),
            "text.send": .text("Send"),
            "text.dismiss": .text("Bring her face back"),
            "unknownType": .text("A control type (%@) this version of the app does not know. Update it."),
        ]
    )
}
