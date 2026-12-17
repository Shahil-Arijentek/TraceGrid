import SwiftUI
import AppKit

// MARK: - Real-time delta tracker (last 24 × 5s = 2 min)

@MainActor
private final class LiveUsageTracker: ObservableObject {
    static let maxSamples = 24
    @Published private(set) var deltas: [Double] = Array(repeating: 0, count: maxSamples)
    private var lastTotal: Double?

    func record(totalTokens: Double?) {
        guard let total = totalTokens else { return }
        let delta: Double
        if let prev = lastTotal {
            delta = max(0, total - prev)
        } else {
            delta = 0
        }
        lastTotal = total
        deltas.append(delta)
        if deltas.count > Self.maxSamples {
            deltas.removeFirst(deltas.count - Self.maxSamples)
        }
    }

    var latestDelta: Double { deltas.last ?? 0 }
    var windowTotal: Double { deltas.reduce(0, +) }
}

// MARK: - WidgetView

@MainActor
struct WidgetView: View {
    @ObservedObject var store: Store
    @StateObject private var tracker = LiveUsageTracker()

    // MARK: - Data access

    private var live: Bool { isLive(store.orch) }
    private var todayTokens: Double { tokensToday(store.stats?.trend ?? []) }
    private var cacheRead: Double { store.stats?.summary?.cache_read_tokens ?? 0 }
    private var cacheBase: Double { (store.stats?.summary?.input_tokens ?? 0) + cacheRead }
    private var cacheRatio: Double {
        guard cacheBase > 0 else { return 0 }
        return min(max(cacheRead / cacheBase, 0), 1)
    }
    private var activeSessions: Int { Int(store.stats?.summary?.active_sessions ?? 0) }
    private var totalSessions: Int { Int(store.stats?.summary?.sessions ?? 0) }
    private var allTimeTokens: Double { store.stats?.summary?.total_tokens ?? 0 }
    private var agents: Int {
        guard let orch = store.orch else { return 0 }
        return (orch.children ?? []).count + (orch.root == nil ? 0 : 1)
    }

    private struct ModelBar: Identifiable {
        let id: Int
        let name: String
        let value: Double
    }

    private var modelBars: [ModelBar] {
        let key = todayKey()
        var byModel: [String: Double] = [:]
        for row in store.stats?.trend ?? [] where row.date == key {
            let name = (row.model?.isEmpty == false ? row.model! : "unknown")
            byModel[name, default: 0] += row.total_tokens ?? 0
        }
        let sorted = byModel
            .filter { $0.value > 0 }
            .sorted { $0.value > $1.value }
            .prefix(3)
        return Array(sorted).enumerated().map { idx, entry in
            ModelBar(id: idx, name: entry.key, value: entry.value)
        }
    }

    private var todayModelsTotal: Double {
        max(modelBars.map(\.value).reduce(0, +), 1)
    }

    private var modelBarMax: Double {
        max(modelBars.map(\.value).max() ?? 1, 1)
    }

    // MARK: - Palette

    private static let bgTop = Color(red: 0.07, green: 0.08, blue: 0.12).opacity(0.68)
    private static let bgBottom = Color(red: 0.04, green: 0.05, blue: 0.08).opacity(0.80)

    private static let cardFill = Color.white.opacity(0.06)
    private static let strokeTop = Color.white.opacity(0.16)
    private static let strokeBottom = Color.white.opacity(0.04)

    private static let textPrimary = Color.white.opacity(0.95)
    private static let textSecondary = Color.white.opacity(0.58)
    private static let textTertiary = Color.white.opacity(0.36)

    private static let liveGreen = Color(red: 0.30, green: 0.95, blue: 0.66)
    private static let mint = Color(red: 0.45, green: 1.00, blue: 0.78)

    // MARK: - Body

    var body: some View {
        VStack(alignment: .leading, spacing: 11) {
            header
            if store.stats == nil, store.lastError != nil {
                offlineCard
            } else if store.stats == nil {
                loadingCard
            } else {
                kpiRow
                usageCard
                modelsCard
            }
            if store.stats != nil, let message = store.lastError {
                errorBanner(message)
            }
        }
        .padding(14)
        .frame(width: 320, alignment: .leading)
        .background(
            LinearGradient(
                colors: [Self.bgTop, Self.bgBottom],
                startPoint: .topLeading,
                endPoint: .bottomTrailing
            )
        )
        .preferredColorScheme(.dark)
        .onReceive(store.$lastUpdated) { _ in
            tracker.record(totalTokens: store.stats?.summary?.total_tokens)
        }
    }

    // MARK: - Shared card chrome

    private func card<Content: View>(@ViewBuilder _ content: () -> Content) -> some View {
        content()
            .padding(11)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .fill(Self.cardFill)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .strokeBorder(
                        LinearGradient(
                            colors: [Self.strokeTop, Self.strokeBottom],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        ),
                        lineWidth: 1
                    )
            )
    }

    private func sectionTitle(_ text: String) -> some View {
        Text(text)
            .font(.system(size: 9, weight: .semibold, design: .rounded))
            .tracking(0.8)
            .foregroundColor(Self.textTertiary)
    }

    // MARK: - Header

    private var header: some View {
        HStack(spacing: 8) {
            statusPill
            Text(agentLabel)
                .font(.system(size: 10, weight: .medium, design: .rounded))
                .foregroundColor(Self.textSecondary)
                .lineLimit(1)
            Spacer(minLength: 6)
            ageLabel
            dashboardButton
        }
    }

    private var agentLabel: String {
        if store.stats == nil, store.lastError != nil { return "offline" }
        return agents > 0 ? "\(agents) agent\(agents == 1 ? "" : "s")" : "direct run"
    }

    private var statusPill: some View {
        Button(action: { Task { await store.refresh() } }) {
            HStack(spacing: 5) {
                Circle()
                    .fill(live ? Color.cyan : Color.white.opacity(0.35))
                    .frame(width: 6, height: 6)
                    .shadow(
                        color: live ? Color.cyan.opacity(0.9) : .clear,
                        radius: live ? 4 : 0
                    )
                Text(live ? "LIVE" : "IDLE")
                    .font(.system(size: 9, weight: .bold, design: .rounded))
                    .tracking(0.6)
                    .foregroundColor(live ? Color.cyan : Self.textSecondary)
            }
            .padding(.horizontal, 8)
            .padding(.vertical, 4)
            .background(
                Capsule().fill(
                    live ? Color.cyan.opacity(0.14) : Color.white.opacity(0.06)
                )
            )
            .overlay(
                Capsule().strokeBorder(
                    live ? Color.cyan.opacity(0.35) : Color.white.opacity(0.10),
                    lineWidth: 1
                )
            )
        }
        .buttonStyle(.plain)
        .disabled(store.inflight)
        .help("Refresh now")
    }

    @ViewBuilder
    private var ageLabel: some View {
        if store.isStale {
            Text("stale")
                .font(.system(size: 9, weight: .semibold, design: .rounded))
                .foregroundColor(.orange.opacity(0.9))
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(Capsule().fill(Color.orange.opacity(0.14)))
        } else {
            Text(ageText)
                .font(.system(size: 9, weight: .regular, design: .rounded))
                .monospacedDigit()
                .foregroundColor(Self.textTertiary)
        }
    }

    private var ageText: String {
        guard let date = store.lastUpdated else { return "—" }
        let seconds = max(0, Int(Date().timeIntervalSince(date)))
        if seconds < 5 { return "now" }
        if seconds < 60 { return "\(seconds)s ago" }
        let minutes = seconds / 60
        if minutes < 60 { return "\(minutes)m ago" }
        return "\(minutes / 60)h ago"
    }

    private var dashboardButton: some View {
        Button(action: openDashboard) {
            ZStack {
                Circle().fill(Color.white.opacity(0.08))
                Circle().strokeBorder(
                    LinearGradient(
                        colors: [Self.strokeTop, Self.strokeBottom],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    lineWidth: 1
                )
                Text("↗")
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundColor(Self.textSecondary)
            }
            .frame(width: 22, height: 22)
        }
        .buttonStyle(.plain)
        .help("Open dashboard")
    }

    private func openDashboard() {
        NSWorkspace.shared.open(dashboardURL(sessionID: nil))
    }

    // MARK: - Offline / Loading

    private var offlineCard: some View {
        card {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 6) {
                    Text("⚠︎")
                        .font(.system(size: 12))
                        .foregroundColor(.orange)
                    Text("Dashboard offline")
                        .font(.system(size: 12, weight: .semibold, design: .rounded))
                        .foregroundColor(Self.textPrimary)
                }
                Text(store.lastError ?? "Unknown error")
                    .font(.system(size: 10, design: .rounded))
                    .foregroundColor(Self.textSecondary)
                    .lineLimit(3)
                Button("Retry") {
                    Task { await store.refresh() }
                }
                .controlSize(.small)
                .disabled(store.inflight)
            }
        }
    }

    private var loadingCard: some View {
        card {
            HStack(spacing: 8) {
                ProgressView().controlSize(.small)
                Text("Loading usage…")
                    .font(.system(size: 11, design: .rounded))
                    .foregroundColor(Self.textSecondary)
                Spacer(minLength: 0)
            }
            .frame(height: 34)
        }
    }

    // MARK: - KPI row

    private var kpiRow: some View {
        HStack(spacing: 10) {
            tokensCard
            cacheCard
        }
    }

    private var tokensCard: some View {
        card {
            VStack(alignment: .leading, spacing: 5) {
                sectionTitle("TOKENS TODAY")
                Text(fmtK(todayTokens))
                    .font(.system(size: 24, weight: .bold, design: .rounded))
                    .monospacedDigit()
                    .foregroundColor(Self.textPrimary)
                    .lineLimit(1)
                    .minimumScaleFactor(0.7)
                HStack(spacing: 5) {
                    if activeSessions > 0 {
                        Circle()
                            .fill(Self.liveGreen)
                            .frame(width: 5, height: 5)
                            .shadow(color: Self.liveGreen.opacity(0.85), radius: 3)
                    }
                    Text("\(activeSessions) active · \(totalSessions)")
                        .font(.system(size: 9.5, weight: .medium, design: .rounded))
                        .monospacedDigit()
                        .foregroundColor(Self.textSecondary)
                        .lineLimit(1)
                }
            }
        }
    }

    private var cacheCard: some View {
        card {
            HStack(spacing: 8) {
                VStack(alignment: .leading, spacing: 5) {
                    sectionTitle("CACHE HIT")
                    Text(String(format: "%.0f%%", cacheRatio * 100))
                        .font(.system(size: 24, weight: .bold, design: .rounded))
                        .monospacedDigit()
                        .foregroundColor(Self.textPrimary)
                        .lineLimit(1)
                        .minimumScaleFactor(0.7)
                    Text("\(fmtK(cacheRead)) read")
                        .font(.system(size: 9.5, weight: .medium, design: .rounded))
                        .monospacedDigit()
                        .foregroundColor(Self.textSecondary)
                        .lineLimit(1)
                }
                Spacer(minLength: 2)
                progressRing
            }
        }
    }

    private var progressRing: some View {
        ZStack {
            Circle()
                .stroke(Color.white.opacity(0.10), lineWidth: 3.5)
            Circle()
                .trim(from: 0, to: cacheRatio)
                .stroke(
                    LinearGradient(
                        colors: [Color.cyan, Self.mint],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    ),
                    style: StrokeStyle(lineWidth: 3.5, lineCap: .round)
                )
                .rotationEffect(.degrees(-90))
        }
        .frame(width: 30, height: 30)
    }

    // MARK: - Real-time usage graph

    private var usageCard: some View {
        let samples = tracker.deltas
        let peak = max(samples.max() ?? 0, 1)
        let latest = tracker.latestDelta

        return card {
            VStack(alignment: .leading, spacing: 7) {
                HStack(alignment: .firstTextBaseline) {
                    HStack(spacing: 5) {
                        Circle()
                            .fill(latest > 0 ? Self.liveGreen : Color.cyan.opacity(0.6))
                            .frame(width: 5, height: 5)
                            .shadow(color: latest > 0 ? Self.liveGreen.opacity(0.9) : .clear, radius: 3)
                        sectionTitle("REAL-TIME USAGE")
                    }
                    Spacer(minLength: 6)
                    Text(latest > 0 ? "+\(fmtK(latest))/5s" : "\(fmtK(tracker.windowTotal)) / 2m")
                        .font(.system(size: 9.5, weight: .semibold, design: .rounded))
                        .monospacedDigit()
                        .foregroundColor(latest > 0 ? Self.liveGreen : Self.textSecondary)
                }

                GeometryReader { geo in
                    let w = geo.size.width
                    let h = geo.size.height
                    let step = samples.count > 1 ? w / CGFloat(samples.count - 1) : w
                    let points: [CGPoint] = samples.enumerated().map { idx, val in
                        let x = CGFloat(idx) * step
                        let ratio = CGFloat(min(max(val / peak, 0), 1))
                        let y = h - 3 - ratio * (h - 6)
                        return CGPoint(x: x, y: y)
                    }

                    ZStack {
                        // Subtle baseline & mid gridline
                        Path { p in
                            p.move(to: CGPoint(x: 0, y: h * 0.5))
                            p.addLine(to: CGPoint(x: w, y: h * 0.5))
                            p.move(to: CGPoint(x: 0, y: h - 3))
                            p.addLine(to: CGPoint(x: w, y: h - 3))
                        }
                        .stroke(Color.white.opacity(0.06), style: StrokeStyle(lineWidth: 1, dash: [3, 3]))

                        // Area fill
                        if let first = points.first, let last = points.last {
                            Path { p in
                                p.move(to: CGPoint(x: first.x, y: h))
                                p.addLine(to: first)
                                for pt in points.dropFirst() {
                                    p.addLine(to: pt)
                                }
                                p.addLine(to: CGPoint(x: last.x, y: h))
                                p.closeSubpath()
                            }
                            .fill(
                                LinearGradient(
                                    colors: [Color.cyan.opacity(0.32), Color.cyan.opacity(0.02)],
                                    startPoint: .top,
                                    endPoint: .bottom
                                )
                            )

                            // Line stroke
                            Path { p in
                                p.move(to: first)
                                for pt in points.dropFirst() {
                                    p.addLine(to: pt)
                                }
                            }
                            .stroke(
                                LinearGradient(
                                    colors: [Color.cyan.opacity(0.6), Self.mint],
                                    startPoint: .leading,
                                    endPoint: .trailing
                                ),
                                style: StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round)
                            )

                            // Live tip dot
                            Circle()
                                .fill(latest > 0 ? Self.liveGreen : Color.cyan)
                                .frame(width: 6, height: 6)
                                .shadow(color: (latest > 0 ? Self.liveGreen : Color.cyan).opacity(0.9), radius: 4)
                                .position(last)
                        }
                    }
                }
                .frame(height: 46)

                HStack {
                    Text("2m ago")
                    Spacer()
                    Text("peak \(fmtK(samples.max() ?? 0))/5s")
                    Spacer()
                    Text("Now")
                }
                .font(.system(size: 8.5, weight: .medium, design: .rounded))
                .monospacedDigit()
                .foregroundColor(Self.textTertiary)
            }
        }
    }

    // MARK: - Today's models

    private var modelsCard: some View {
        card {
            VStack(alignment: .leading, spacing: 8) {
                sectionTitle("TODAY'S MODELS")
                if modelBars.isEmpty {
                    Text("No model usage today")
                        .font(.system(size: 10, design: .rounded))
                        .foregroundColor(Self.textTertiary)
                } else {
                    ForEach(modelBars) { bar in
                        modelRow(bar)
                    }
                }
            }
        }
    }

    private func modelGradient(_ rank: Int) -> [Color] {
        switch rank {
        case 0: return [Color.cyan, Color.blue]
        case 1: return [Color.indigo, Color.cyan]
        default: return [Self.mint, Color.teal]
        }
    }

    private func modelRow(_ bar: ModelBar) -> some View {
        let ratio = modelBarMax > 0 ? min(max(bar.value / modelBarMax, 0), 1) : 0
        let share = Int(((bar.value / todayModelsTotal) * 100).rounded())
        return VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 6) {
                Text(bar.name)
                    .font(.system(size: 10, weight: .medium, design: .rounded))
                    .foregroundColor(Self.textSecondary)
                    .lineLimit(1)
                Spacer(minLength: 6)
                Text("\(fmtK(bar.value)) · \(share)%")
                    .font(.system(size: 10, weight: .semibold, design: .rounded))
                    .monospacedDigit()
                    .foregroundColor(Self.textPrimary)
            }
            GeometryReader { geo in
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.white.opacity(0.08))
                    Capsule()
                        .fill(
                            LinearGradient(
                                colors: modelGradient(bar.id),
                                startPoint: .leading,
                                endPoint: .trailing
                            )
                        )
                        .frame(width: max(4, geo.size.width * CGFloat(ratio)))
                }
            }
            .frame(height: 5)
        }
    }

    // MARK: - Error

    private func errorBanner(_ message: String) -> some View {
        HStack(spacing: 6) {
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.system(size: 9))
            Text(message)
                .font(.system(size: 9, weight: .medium, design: .rounded))
                .lineLimit(2)
            Spacer(minLength: 0)
        }
        .foregroundColor(.orange.opacity(0.9))
        .padding(.horizontal, 10)
        .padding(.vertical, 7)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .fill(Color.orange.opacity(0.12))
        )
    }
}
