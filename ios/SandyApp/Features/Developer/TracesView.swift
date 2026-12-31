import SwiftUI

/// Every turn the server kept, newest first; a row opens the turn whole.
struct TracesView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = OwnerStore()

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            } else if store.traces.isEmpty && !store.loading {
                Text(lang.s("developer.tracesEmpty")).foregroundColor(Theme.Colors.quiet)
            }
            CardRows(store.traces, icons: false) { trace in
                SandyListLink { TraceDetailView(id: trace.id) } label: { TraceRow(trace: trace) }
            }
        }
        .overlay { if store.loading && store.traces.isEmpty { LoadingDots() } }
        .navigationTitle(lang.s("developer.traces"))
        .task { await store.loadTraces(api: state.api) }
        .pullToRefresh { await store.loadTraces(api: state.api) }
    }
}

private struct TraceRow: View {
    @EnvironmentObject var lang: LanguageManager
    let trace: Trace

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(lang.s("developer.\(trace.source)"))
                    .font(Theme.Typography.strong)
                if trace.error != nil {
                    Image(systemName: "exclamationmark.triangle").foregroundColor(Theme.Colors.warning)
                }
                Spacer()
                Text(TraceFormat.usd(trace.costUsd)).font(Theme.Typography.quiet)
            }
            Text(trace.tools.map(\.name).joined(separator: " · "))
                .font(Theme.Typography.quiet)
                .foregroundColor(Theme.Colors.quiet)
            HStack {
                Text(TraceFormat.when(trace))
                Spacer()
                Text(TraceFormat.ms(trace.msTotal))
            }
            .font(Theme.Typography.quiet)
            .foregroundColor(Theme.Colors.quiet)
        }
        .padding(.vertical, Theme.Spacing.sm)
    }
}

/// One turn: its words when it is the owner's own, every tool with what it was given and
/// what it answered, every model call with its tokens.
struct TraceDetailView: View {
    @EnvironmentObject var state: AppState
    @EnvironmentObject var lang: LanguageManager
    @StateObject private var store = OwnerStore()
    let id: String

    var body: some View {
        SandyList {
            if !store.notice.isEmpty {
                SandyNotice(store.notice, kind: .gentleWarning)
            }
            if let t = store.opened {
                SandyCard(icons: false) {
                    SandyRow(title: lang.s("developer.\(t.source)"), value: t.routedBy)
                    SandyRow(title: TraceFormat.when(t), value: TraceFormat.ms(t.msTotal))
                    SandyRow(title: lang.s("developer.total"),
                             detail: TraceFormat.tokens(t.tokensIn, t.tokensOut, lang),
                             value: TraceFormat.usd(t.costUsd))
                    if let error = t.error {
                        SandyRow(title: lang.s("developer.error"), detail: error, warns: true)
                    }
                }
                Section {
                    if t.request == nil && t.reply == nil {
                        Text(lang.s("developer.noWords")).foregroundColor(Theme.Colors.quiet)
                    }
                    if let request = t.request { words("developer.request", request) }
                    if let reply = t.reply { words("developer.reply", reply) }
                }
                if !t.tools.isEmpty {
                    SandySection(lang.s("developer.tools")) {
                        ForEach(Array(t.tools.enumerated()), id: \.offset) { _, tool in
                            VStack(alignment: .leading, spacing: 4) {
                                HStack {
                                    Image(systemName: tool.ok ? "checkmark" : "xmark")
                                        .foregroundColor(tool.ok ? Theme.Colors.ice : Theme.Colors.warning)
                                    Text(tool.name).font(Theme.Typography.strong)
                                    Spacer()
                                    Text(TraceFormat.ms(tool.ms)).font(Theme.Typography.quiet)
                                }
                                if let args = tool.args { code("developer.args", args) }
                                if let result = tool.result { code("developer.result", result) }
                            }
                        }
                    }
                }
                if !t.skills.isEmpty {
                    SandySection(lang.s("developer.skills")) {
                        ForEach(Array(t.skills.enumerated()), id: \.offset) { _, skill in
                            VStack(alignment: .leading, spacing: 2) {
                                Text(skill.name ?? skill.skillId).font(Theme.Typography.strong)
                                Text(String(format: lang.s("developer.skillLine"), "\(skill.version)",
                                            skill.status, skill.via, "\(skill.blocked)"))
                                    .font(Theme.Typography.quiet)
                            }
                        }
                    }
                }
                if !t.modelCalls.isEmpty {
                    SandySection(lang.s("developer.modelCalls")) {
                        ForEach(Array(t.modelCalls.enumerated()), id: \.offset) { _, call in
                            VStack(alignment: .leading, spacing: 2) {
                                Text("\(call.provider) · \(call.model)").font(Theme.Typography.strong)
                                Text(TraceFormat.tokens(call.tokensIn, call.tokensOut, lang))
                                    .font(Theme.Typography.quiet)
                            }
                        }
                    }
                }
            }
        }
        .overlay { if store.loading && store.opened == nil { LoadingDots() } }
        .navigationBarTitleDisplayMode(.inline)
        .task { await store.open(id, api: state.api) }
    }

    private func words(_ key: String, _ text: String) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(lang.s(key)).font(Theme.Typography.quiet).foregroundColor(Theme.Colors.quiet)
            Text(text).textSelection(.enabled)
        }
    }

    private func code(_ key: String, _ text: String) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(lang.s(key)).font(Theme.Typography.quiet).foregroundColor(Theme.Colors.quiet)
            Text(text).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                .environment(\.layoutDirection, .leftToRight)
        }
    }
}

/// How the developer pages write money, time and tokens.
@MainActor
enum TraceFormat {
    static func usd(_ value: Double) -> String {
        "$" + value.formatted(.number.precision(.fractionLength(2...5)).locale(Locale(identifier: "en_US")))
    }

    static func ms(_ value: Int) -> String {
        value >= 1000 ? String(format: "%.1fs", Double(value) / 1000) : "\(value)ms"
    }

    static func when(_ trace: Trace) -> String {
        guard let date = trace.date else { return trace.at }
        return date.formatted(Date.FormatStyle(date: .abbreviated, time: .shortened).locale(AppLocale.current))
    }

    static func tokens(_ tokensIn: Int, _ tokensOut: Int, _ lang: LanguageManager) -> String {
        String(format: lang.s("developer.tokens"),
               tokensIn.formatted(.number.locale(AppLocale.current)),
               tokensOut.formatted(.number.locale(AppLocale.current)))
    }
}
