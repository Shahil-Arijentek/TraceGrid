import Foundation
import Combine

// MARK: - Poll store: fetches /api/stats and /api/orchestration, keeps last-good

/// Outcome of one endpoint fetch. Sendable by construction (Data/Int?/String?
/// only) so it can cross the main-actor boundary from the nonisolated fetch.
private struct FetchOutcome: Sendable {
    let data: Data?
    let statusCode: Int?
    let errorMessage: String?
}

/// Observable store polled by the menu-bar UI. `refresh()` fetches both
/// endpoints concurrently, never throws, coalesces overlapping calls via
/// `inflight`, and falls back to the last good payload on failure so the
/// menu keeps showing data while the dashboard is down.
///
/// `@MainActor` makes the whole `refresh()` body — including the inflight
/// check-then-set — run on the main actor with no suspension point between
/// them, so the guard is atomic by construction, and every `@Published`
/// mutation publishes `objectWillChange` on main for SwiftUI subscribers.
@MainActor
final class Store: ObservableObject {
    @Published private(set) var stats: StatsPayload?
    @Published private(set) var orch: OrchestrationPayload?
    @Published private(set) var lastError: String?
    @Published private(set) var lastUpdated: Date?
    @Published private(set) var inflight = false

    private let baseURL: URL
    private let session: URLSession

    /// Env override lets the offline state be tested by pointing at a dead port.
    nonisolated static var defaultBaseURL: URL {
        ProcessInfo.processInfo.environment["USAGE_MENUBAR_BASE_URL"]
            .flatMap(URL.init(string:))
            ?? URL(string: "http://127.0.0.1:8787")!
    }

    /// Ephemeral session with 6 s timeouts for both request and resource.
    nonisolated static func makeSession() -> URLSession {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 6
        config.timeoutIntervalForResource = 6
        return URLSession(configuration: config)
    }

    nonisolated init(baseURL: URL = Store.defaultBaseURL, session: URLSession = Store.makeSession()) {
        self.baseURL = baseURL
        self.session = session
    }

    /// True when we have a good payload but the most recent refresh failed:
    /// showing stale data beats showing nothing.
    var isStale: Bool { lastError != nil && stats != nil }

    /// Fetch both endpoints; never throws. Returns immediately if a refresh
    /// is already in flight (concurrent callers coalesce into one poll).
    func refresh() async {
        if inflight { return }
        inflight = true
        defer { inflight = false }

        let statsURL = baseURL.appendingPathComponent("api/stats")
        let orchURL = baseURL.appendingPathComponent("api/orchestration")

        // The two fetches are nonisolated, so the network wait happens off the
        // main actor; this function suspends here and resumes on main.
        async let statsOutcome = fetch(statsURL)
        async let orchOutcome = fetch(orchURL)
        let (statsRaw, orchRaw) = await (statsOutcome, orchOutcome)

        // Stats decides staleness and the error state.
        var error: String?
        if let decoded = decodePayload(StatsPayload.self, from: statsRaw) {
            stats = decoded
            lastUpdated = Date()
        } else {
            error = outcomeError(statsRaw)
        }

        // Orchestration failure alone is prefixed so the UI can tell sources apart.
        if let decoded = decodePayload(OrchestrationPayload.self, from: orchRaw) {
            orch = decoded
        } else {
            error = appendError(error, "orchestration: " + outcomeError(orchRaw))
        }

        lastError = error
    }

    // MARK: - Helpers

    /// Runs the network request off the main actor (nonisolated); only touches
    /// `session`, which is an immutable `let`.
    nonisolated private func fetch(_ url: URL) async -> FetchOutcome {
        await withCheckedContinuation { continuation in
            session.dataTask(with: url) { data, response, error in
                if let error {
                    continuation.resume(returning: FetchOutcome(
                        data: nil, statusCode: nil, errorMessage: error.localizedDescription))
                } else if let data {
                    let status = (response as? HTTPURLResponse)?.statusCode
                    continuation.resume(returning: FetchOutcome(
                        data: data, statusCode: status, errorMessage: nil))
                } else {
                    continuation.resume(returning: FetchOutcome(
                        data: nil, statusCode: nil, errorMessage: "empty response"))
                }
            }.resume()
        }
    }

    private func decodePayload<T: Decodable>(_ type: T.Type, from outcome: FetchOutcome) -> T? {
        guard let data = outcome.data,
              let status = outcome.statusCode,
              (200..<300).contains(status) else { return nil }
        return try? JSONDecoder().decode(type, from: data)
    }

    private func outcomeError(_ outcome: FetchOutcome) -> String {
        if let msg = outcome.errorMessage { return msg }
        if let status = outcome.statusCode { return "server error: HTTP \(status)" }
        return "server error: bad response"
    }

    private func appendError(_ existing: String?, _ msg: String) -> String {
        (existing.map { $0 + "; " } ?? "") + msg
    }
}
