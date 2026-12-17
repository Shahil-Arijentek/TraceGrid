import SwiftUI
import AppKit

// MARK: - Popover content (360 x 520, fleet tree in a ScrollView)

struct PopoverView: View {
    @ObservedObject var store: Store

    private let accent = Color.accentColor

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ScrollView {
                VStack(alignment: .leading, spacing: 12) {
                    header
                    fleetTree
                    dispatchChips
                    tokensTodayCard
                    trendCard
                    modelsCard
                    orphanAlert
                }
                .padding(12)
            }
            footer
        }
        .frame(width: 360, height: 520)
    }

    // MARK: Header

    private var header: some View {
        HStack(spacing: 6) {
            Circle()
                .fill(liveBadge ? Color.green : Color.secondary)
                .frame(width: 8, height: 8)
            Text(liveBadge ? "LIVE" : "IDLE")
                .font(.caption.weight(.bold))
                .foregroundStyle(liveBadge ? Color.green : Color.secondary)
            Text(subtitle)
                .font(.caption)
                .foregroundStyle(.secondary)
            Spacer()
            if store.isStale {
                Text("stale")
                    .font(.caption2.weight(.semibold))
                    .foregroundStyle(.orange)
            }
        }
    }

    private var liveBadge: Bool { isLive(store.orch) }

    private var subtitle: String {
        guard store.orch != nil else { return "waiting for dashboard" }
        let kids = store.orch?.children?.count ?? 0
        let agentPart = kids > 0 ? "\(kids) agent\(kids == 1 ? "" : "s")" : "direct run"
        let rel = store.lastUpdatedText
        return rel.isEmpty ? agentPart : "\(agentPart) · updated \(rel)"
    }

    // MARK: Fleet tree

    private var fleetTree: some View {
        VStack(alignment: .leading, spacing: 4) {
            sectionLabel("Fleet")
            if let root = store.orch?.root {
                SessionRowView(row: root, indented: false)
                let children = Array((store.orch?.children ?? []).prefix(6))
                ForEach(children.indices, id: \.self) { i in
                    SessionRowView(row: children[i], indented: true)
                }
                let extra = (store.orch?.children?.count ?? 0) - children.count
                if extra > 0 {
                    Text("+\(extra) more")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .padding(.leading, 20)
                }
            } else {
                Text(store.orch == nil ? "orchestration unavailable" : "No orchestration runs yet")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        }
    }

    // MARK: Dispatch chips

    private var dispatchChips: some View {
        let dispatches = Array((store.orch?.dispatches ?? []).prefix(8))
        return Group {
            if !dispatches.isEmpty {
                VStack(alignment: .leading, spacing: 4) {
                    sectionLabel("Dispatches")
                    FlowLayout(spacing: 4) {
                        ForEach(dispatches.indices, id: \.self) { i in
                            DispatchChipView(dispatch: dispatches[i])
                        }
                    }
                }
            }
        }
    }

    // MARK: Tokens today + cache hit

    private var tokensTodayCard: some View {
        let s = store.stats?.summary
        let input = s?.input_tokens ?? 0
        let cacheRead = s?.cache_read_tokens ?? 0
        let denom = input + cacheRead
        let cachePct = denom > 0 ? Int((cacheRead / denom * 100).rounded()) : 0
        return VStack(alignment: .leading, spacing: 2) {
            sectionLabel("Tokens today")
            Text(fmtK(tokensToday(store.stats?.trend ?? [])))
                .font(.title2.weight(.semibold))
            Text("\(s?.active_sessions ?? 0) running · \(Int(s?.sessions ?? 0)) sessions")
                .font(.caption)
                .foregroundStyle(.secondary)
            HStack(spacing: 4) {
                Text("Cache hit")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Text("\(cachePct)%")
                    .font(.caption.weight(.semibold))
                Text("read \(fmtK(cacheRead)) of \(fmtK(denom))")
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
            }
        }
    }

    // MARK: Trend

    private var trendCard: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                sectionLabel("14-day token usage")
                Spacer()
                Text("\(fmtK(store.stats?.summary?.total_tokens ?? 0)) all-time")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
            TrendBars(points: trendSeries(store.stats?.trend ?? []))
                .frame(height: 46)
            HStack {
                Text(trendSeries(store.stats?.trend ?? []).first?.key ?? "")
                Spacer()
                Text(todayKey())
            }
            .font(.caption2)
            .foregroundStyle(.tertiary)
        }
    }

    // MARK: Models

    private var modelsCard: some View {
        let models = Array((store.stats?.models ?? []).prefix(5))
        let maxTokens = max(1, models.map { $0.total_tokens ?? 0 }.max() ?? 1)
        return VStack(alignment: .leading, spacing: 4) {
            HStack {
                sectionLabel("Models by tokens")
                Spacer()
                Text("\(store.stats?.models?.count ?? 0) models")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
            if models.isEmpty {
                Text("No model usage yet")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            } else {
                ForEach(models.indices, id: \.self) { i in
                    let m = models[i]
                    HStack(spacing: 6) {
                        Text(m.model ?? "unknown")
                            .font(.caption)
                            .lineLimit(1)
                            .frame(width: 130, alignment: .leading)
                        Text(fmtK(m.total_tokens ?? 0))
                            .font(.caption.monospacedDigit())
                            .foregroundStyle(.secondary)
                        GeometryReader { geo in
                            ZStack(alignment: .leading) {
                                Capsule().fill(Color.secondary.opacity(0.15))
                                Capsule().fill(accent)
                                    .frame(width: geo.size.width * CGFloat((m.total_tokens ?? 0) / maxTokens))
                            }
                        }
                        .frame(height: 5)
                    }
                }
            }
        }
    }

    // MARK: Orphan alert (hidden when zero — deliberate divergence from the HTML widget)

    private var orphanAlert: some View {
        let orphans = (store.stats?.sessions ?? []).filter {
            ($0.end_reason ?? "").contains("orphan_reap")
        }
        let lost = orphans.reduce(0.0) { $0 + ($1.total_tokens ?? 0) }
        return Group {
            if !orphans.isEmpty {
                Text("⚠ \(fmtK(lost)) tokens lost to orphaned sessions (\(orphans.count) reaped)")
                    .font(.caption.weight(.medium))
                    .foregroundStyle(.orange)
            }
        }
    }

    // MARK: Footer

    private var footer: some View {
        HStack(spacing: 8) {
            Text(updatedText)
                .font(.caption2)
                .foregroundStyle(.secondary)
                .lineLimit(1)
            Spacer()
            Button("Open dashboard") {
                NSWorkspace.shared.open(dashboardURL(sessionID: nil))
            }
            .controlSize(.small)
            Button("Quit") { quitApp() }
                .controlSize(.small)
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 8)
        .background(.bar)
    }

    private var updatedText: String {
        if store.isStale { return store.lastError ?? "stale" }
        guard let updated = store.lastUpdated else { return "waiting…" }
        let formatter = DateFormatter()
        formatter.dateFormat = "HH:mm:ss"
        return "updated \(formatter.string(from: updated))"
    }

    /// Quit must actually quit: bootout the LaunchAgent first (KeepAlive would
    /// otherwise relaunch us ~10 s later), then terminate. A failed bootout
    /// (agent not installed yet) is fine — we still terminate.
    private func quitApp() {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        process.arguments = ["bootout", "gui/\(getuid())/com.shahil.usage-dashboard.menubar"]
        do {
            try process.run()
            process.waitUntilExit()
        } catch {
            // launchctl missing or not runnable — terminate anyway.
        }
        NSApp.terminate(nil)
    }
}

// MARK: - Session row

/// Formats `Store.lastUpdated` (a `Date?`) into the `yyyy-MM-dd HH:mm:ss`
/// string shape that `relTime` expects, so the header can show
/// "updated 2m ago" without duplicating formatter logic.
extension Store {
    var lastUpdatedText: String {
        guard let lastUpdated else { return "" }
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd HH:mm:ss"
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = .current
        return relTime(formatter.string(from: lastUpdated))
    }
}

private func sectionLabel(_ text: String) -> some View {
    Text(text.uppercased())
        .font(.caption2.weight(.bold))
        .foregroundStyle(.secondary)
}

struct SessionRowView: View {
    let row: SessionRow
    let indented: Bool

    private var tokens: Double { (row.input_tokens ?? 0) + (row.output_tokens ?? 0) }

    var body: some View {
        Button {
            NSWorkspace.shared.open(dashboardURL(sessionID: row.id))
        } label: {
            HStack(spacing: 6) {
                Circle()
                    .fill(row.active == true ? Color.green : Color.secondary.opacity(0.4))
                    .frame(width: 6, height: 6)
                Text(sessionLabel(row))
                    .font(.caption)
                    .lineLimit(1)
                    .truncationMode(.tail)
                Spacer()
                Text(row.model ?? "")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                Text(fmtK(tokens))
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(.secondary)
            }
            .padding(.vertical, 2)
            .padding(.leading, indented ? 14 : 0)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}

// MARK: - Dispatch chip

struct DispatchChipView: View {
    let dispatch: OrchestrationDispatch

    private var stateColor: Color {
        switch chipState(dispatch.state) {
        case .running: return .blue
        case .failed: return .red
        case .done: return .secondary
        }
    }

    var body: some View {
        HStack(spacing: 4) {
            Circle()
                .fill(stateColor)
                .frame(width: 6, height: 6)
            Text(dispatchLabel(dispatch))
                .font(.caption2)
                .lineLimit(1)
                .truncationMode(.tail)
            if let route = dispatch.task_route, !route.isEmpty {
                Text(route)
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
                    .lineLimit(1)
            }
        }
        .padding(.horizontal, 6)
        .padding(.vertical, 3)
        .background(stateColor.opacity(0.12), in: Capsule())
    }
}

// MARK: - 14-day trend bars

/// Hand-drawn bars: no HStack, GeometryReader positions each bar by index;
/// the last bar (today) is full-opacity, others 35 %; zero values get height 0.
struct TrendBars: View {
    let points: [TrendPoint]

    var body: some View {
        GeometryReader { geo in
            let maxvalue = max(1, points.map(\.value).max() ?? 1)
            let count = max(points.count, 1)
            let slot = geo.size.width / CGFloat(count)
            let barWidth = max(2, slot * 0.6)
            ZStack(alignment: .bottomLeading) {
                ForEach(points.indices, id: \.self) { i in
                    let point = points[i]
                    let height = point.value > 0
                        ? max(2, geo.size.height * CGFloat(point.value / maxvalue))
                        : 0
                    RoundedRectangle(cornerRadius: 1)
                        .fill(Color.accentColor)
                        .opacity(i == points.count - 1 ? 1 : 0.35)
                        .frame(width: barWidth, height: height)
                        .position(
                            x: slot * (CGFloat(i) + 0.5),
                            y: geo.size.height - height / 2)
                }
            }
        }
    }
}

// MARK: - Simple wrapping flow layout (macOS 13 has no Layout-free chip wrap)

struct FlowLayout: Layout {
    var spacing: CGFloat = 4

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let maxWidth = proposal.width ?? .infinity
        var x: CGFloat = 0
        var y: CGFloat = 0
        var rowHeight: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x + size.width > maxWidth, x > 0 {
                x = 0
                y += rowHeight + spacing
                rowHeight = 0
            }
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
        return CGSize(width: maxWidth == .infinity ? x : maxWidth, height: y + rowHeight)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        let maxWidth = bounds.width
        var x: CGFloat = bounds.minX
        var y: CGFloat = bounds.minY
        var rowHeight: CGFloat = 0
        for view in subviews {
            let size = view.sizeThatFits(.unspecified)
            if x + size.width > bounds.minX + maxWidth, x > bounds.minX {
                x = bounds.minX
                y += rowHeight + spacing
                rowHeight = 0
            }
            view.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(size))
            x += size.width + spacing
            rowHeight = max(rowHeight, size.height)
        }
    }
}
