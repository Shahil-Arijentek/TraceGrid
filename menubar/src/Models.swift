import Foundation

// MARK: - Codable models for the dashboard JSON API
//
// Every stored property is Optional: fields like `display_name` arrive as
// `null` and `models` can be entirely absent, so synthesized Decodable
// conformance never throws on the live payload shape.

public struct Summary: Decodable {
    public let total_tokens: Double?
    public let input_tokens: Double?
    public let output_tokens: Double?
    public let cache_read_tokens: Double?
    public let cache_write_tokens: Double?
    public let sessions: Double?
    public let active_sessions: Double?
    public let estimated_cost_usd: Double?
}

public struct ModelRow: Decodable {
    public let model: String?
    public let total_tokens: Double?
}

public struct TrendRow: Decodable {
    public let date: String?
    public let model: String?
    public let total_tokens: Double?
}

public struct SessionRow: Decodable {
    public let id: String?
    public let source: String?
    public let model: String?
    public let display_name: String?
    public let title: String?
    public let end_reason: String?
    public let input_tokens: Double?
    public let output_tokens: Double?
    public let total_tokens: Double?
    public let active: Bool?
}

public struct StatsPayload: Decodable {
    public let summary: Summary?
    public let models: [ModelRow]?
    public let trend: [TrendRow]?
    public let sessions: [SessionRow]?
    public let generated_at: String?
    public let degraded: Bool?
}

public struct OrchestrationDispatch: Decodable {
    public let delegation_id: String?
    public let state: String?
    public let task_label: String?
    public let task_route: String?
}

public struct OrchestrationPayload: Decodable {
    public let root: SessionRow?
    public let children: [SessionRow]?
    public let live: Bool?
    public let dispatches: [OrchestrationDispatch]?
    public let live_root_count: Int?
}

// MARK: - Chip state

public enum ChipState {
    case running, done, failed
}

public func chipState(_ raw: String?) -> ChipState {
    let lowered = (raw ?? "").lowercased()
    for token in ["running", "started", "pending", "queued"] where lowered.contains(token) {
        return .running
    }
    for token in ["fail", "error", "cancel"] where lowered.contains(token) {
        return .failed
    }
    return .done
}

// MARK: - Formatting

/// Compact token-count formatting: `< 1000` integer, `< 1e6` one decimal + K,
/// `< 1e9` one decimal + M, else two decimals + B. Trailing `.0` is dropped.
/// Note: formatting follows C `printf` rounding (half-to-even), so
/// `fmtK(1_250_000) == "1.2M"` (JS `toFixed(1)` would give `1.3`).
public func fmtK(_ n: Double) -> String {
    if n < 1000 {
        return String(format: "%.0f", n)
    } else if n < 1_000_000 {
        return stripTrailingDotZero(String(format: "%.1f", n / 1000)) + "K"
    } else if n < 1_000_000_000 {
        return stripTrailingDotZero(String(format: "%.1f", n / 1_000_000)) + "M"
    } else {
        return String(format: "%.2f", n / 1_000_000_000) + "B"
    }
}

private func stripTrailingDotZero(_ s: String) -> String {
    s.hasSuffix(".0") ? String(s.dropLast(2)) : s
}

/// Relative time like `20s ago` / `5m ago` / `3h ago` / `2d ago`.
/// Tries `yyyy-MM-dd HH:mm:ss` first, then `yyyy-MM-dd HH:mm` — the live API's
/// `nowStamp()` always emits seconds but `started_at_iso` does not.
/// Returns `""` for nil or unparseable input.
public func relTime(_ iso: String?, now: Date = Date()) -> String {
    guard let iso, !iso.isEmpty else { return "" }
    let parsed = relTimeFormatters().first { $0.date(from: iso) != nil }
        .flatMap { $0.date(from: iso) }
    guard let then = parsed else { return "" }
    let seconds = now.timeIntervalSince(then)
    if seconds < 0 { return "" } // future timestamp (clock skew): don't render "-5s ago"
    if seconds < 60 { return "\(Int(seconds))s ago" }
    if seconds < 3600 { return "\(Int(seconds / 60))m ago" }
    if seconds < 86400 { return "\(Int(seconds / 3600))h ago" }
    return "\(Int(seconds / 86400))d ago"
}

private func relTimeFormatters() -> [DateFormatter] {
    ["yyyy-MM-dd HH:mm:ss", "yyyy-MM-dd HH:mm"].map { format in
        let formatter = DateFormatter()
        formatter.dateFormat = format
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.timeZone = .current
        return formatter
    }
}

/// Local `yyyy-MM-dd` date key.
public func todayKey(now: Date = Date()) -> String {
    let formatter = DateFormatter()
    formatter.dateFormat = "yyyy-MM-dd"
    formatter.locale = Locale(identifier: "en_US_POSIX")
    formatter.timeZone = .current
    return formatter.string(from: now)
}

/// Sum of `total_tokens` for trend rows dated today (local).
public func tokensToday(_ trend: [TrendRow], now: Date = Date()) -> Double {
    let key = todayKey(now: now)
    return trend
        .filter { $0.date == key }
        .reduce(0) { $0 + ($1.total_tokens ?? 0) }
}

// MARK: - Trend series (sparkline bucketing)

/// One point in the trend sparkline: local `yyyy-MM-dd` key + token sum.
public struct TrendPoint {
    public let key: String
    public let value: Double
}

/// Exactly `days` points ending today (local), oldest first, zero-filled.
/// Multiple rows for the same local date are summed. Rows outside the window
/// (or with no parseable date) are ignored.
public func trendSeries(_ trend: [TrendRow], days: Int = 14, now: Date = Date()) -> [TrendPoint] {
    var sums: [String: Double] = [:]
    for row in trend {
        guard let date = row.date else { continue }
        sums[date, default: 0] += row.total_tokens ?? 0
    }
    let calendar = Calendar.current
    return (0..<days).reversed().compactMap { offset -> TrendPoint? in
        guard let day = calendar.date(byAdding: .day, value: -offset, to: now) else { return nil }
        let key = todayKey(now: day)
        return TrendPoint(key: key, value: sums[key] ?? 0)
    }
}

// MARK: - Menu-bar title derivation

/// Live means the orchestration payload reports live AND its root session is active.
public func isLive(_ orch: OrchestrationPayload?) -> Bool {
    orch?.live == true && orch?.root?.active == true
}

/// Menu-bar title: `⚠︎ offline` when stats are missing, else
/// `● <children> · <todayTokens>` (live) or `○ ...` (not live).
public func titleText(stats: StatsPayload?, orch: OrchestrationPayload?) -> String {
    guard let stats else { return "⚠︎ offline" }
    let marker = isLive(orch) ? "●" : "○"
    let children = orch?.children?.count ?? 0
    let tokens = fmtK(tokensToday(stats.trend ?? []))
    return "\(marker) \(children) · \(tokens)"
}

/// 1–3 punctuation/whitespace-only titles are junk and treated as absent.
private let junkTitlePattern = try! NSRegularExpression(
    pattern: #"^[\s.\-–—_~#*·•|/\\:,;!?]{1,3}$"#)

private func cleanLabel(_ raw: String?) -> String? {
    guard let raw else { return nil }
    let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
    if trimmed.isEmpty { return nil }
    let range = NSRange(trimmed.startIndex..., in: trimmed)
    if junkTitlePattern.firstMatch(in: trimmed, range: range) != nil { return nil }
    return trimmed
}

/// Session label: trimmed title, else trimmed display_name, else
/// `"<source> <id.prefix(18)>"` (matches `lib/session-label.ts` slice(0, 18)).
public func sessionLabel(_ s: SessionRow) -> String {
    if let title = cleanLabel(s.title) { return title }
    if let displayName = cleanLabel(s.display_name) { return displayName }
    let source = s.source ?? "session"
    let prefix = String((s.id ?? "").prefix(18))
    return "\(source) \(prefix)"
}

// dashboardURL lives here (not in the SwiftUI app file) so it stays
// unit-testable under test.sh, which compiles only Models.swift + Store.swift.
// The `127.0.0.1:8787` base URL below is intentionally hardcoded and must NOT
// read USAGE_MENUBAR_BASE_URL — that override exists only to test the offline
// title; deep links must always target the real dashboard. Do not "fix" this
// by splitting the base URLs.
/// Dashboard deep link: `http://127.0.0.1:8787/` with query item `session`
/// only when `sessionID` is non-nil. Built with `URLComponents`, never
/// string-concatenated, so the id is percent-encoded correctly.
public func dashboardURL(sessionID: String?) -> URL {
    var components = URLComponents()
    components.scheme = "http"
    components.host = "127.0.0.1"
    components.port = 8787
    components.path = "/"
    if let sessionID {
        components.queryItems = [URLQueryItem(name: "session", value: sessionID)]
    }
    return components.url ?? URL(string: "http://127.0.0.1:8787/")!
}

/// Dispatch chip label: trimmed task_label, else first 12 chars of delegation_id.
public func dispatchLabel(_ d: OrchestrationDispatch) -> String {
    if let label = cleanLabel(d.task_label) { return label }
    return String((d.delegation_id ?? "").prefix(12))
}
