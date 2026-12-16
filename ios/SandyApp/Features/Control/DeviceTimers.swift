import SwiftUI

/// A timed device command he asked for («طفّي المكيف بعد ساعة»): a pending `scene` schedule with
/// `payload.asked`, which the server's tick sends at its time. A scene's own reverts are not his
/// to see here (they go when the next scene is applied). Until 16 Dec 2026 only she could list or
/// cancel these.
struct DeviceTimer: Identifiable, Equatable {
    let id: String
    let device: String
    let value: String
    let at: Date

    /// His asked timers, soonest first; one whose time or device does not read is left out.
    static func make(_ schedules: [ScheduleItem]) -> [DeviceTimer] {
        schedules.compactMap { s -> DeviceTimer? in
            guard s.kind == "scene", s.status == nil || s.status == "pending",
                  case .bool(true)? = s.payload?["asked"],
                  case .string(let device)? = s.payload?["device"], !device.isEmpty,
                  let at = NotificationManager.parseISO(s.fireAt) else { return nil }
            var value = ""
            if case .string(let v)? = s.payload?["value"] { value = v }
            return DeviceTimer(id: s.id, device: device, value: value, at: at)
        }
        .sorted { $0.at < $1.at }
    }
}

/// The timers as rows: the device by its name, what it will do and when, and a cancel button.
struct DeviceTimersSection: View {
    @EnvironmentObject var lang: LanguageManager
    let timers: [DeviceTimer]
    let devices: [DeviceItem]
    let cancel: (DeviceTimer) -> Void

    var body: some View {
        VStack(spacing: 0) {
            ForEach(Array(timers.enumerated()), id: \.element.id) { index, timer in
                if index > 0 {
                    Rectangle().fill(Theme.Colors.hairline).frame(height: 1).padding(.leading, 44)
                }
                row(timer)
            }
        }
    }

    private func row(_ timer: DeviceTimer) -> some View {
        HStack(spacing: Theme.Spacing.md) {
            Image(systemName: "timer")
                .foregroundColor(Theme.Colors.accent)
                .frame(width: 28)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 2) {
                Text(label(timer.device))
                    .font(Theme.Typography.body)
                    .foregroundColor(Theme.Colors.primaryText)
                Text(what(timer) + " · " + when(timer.at))
                    .font(Theme.Typography.caption)
                    .foregroundColor(Theme.Colors.secondaryText)
            }
            Spacer(minLength: 0)
            Button(lang.s("control.timers.cancel")) { cancel(timer) }
                .font(Theme.Typography.callout)
                .frame(minHeight: 44)
        }
        .padding(.vertical, Theme.Spacing.xs)
        .accessibilityElement(children: .combine)
    }

    private func label(_ name: String) -> String {
        devices.first { $0.name == name }?.label ?? name
    }

    private func what(_ timer: DeviceTimer) -> String {
        switch timer.value.lowercased() {
        case "on": return lang.s("control.timers.turnOn")
        case "off", "": return lang.s("control.timers.turnOff")
        default: return String(format: lang.s("control.timers.set"), timer.value)
        }
    }

    private func when(_ at: Date) -> String {
        AppLocale.dateTime(at, dateStyle: Calendar.current.isDateInToday(at) ? .none : .short, timeStyle: .short)
    }
}
