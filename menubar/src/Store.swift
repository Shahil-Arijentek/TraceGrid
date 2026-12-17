import Foundation
import Combine

// MARK: - Poll store: fetches /api/stats and /api/orchestration, keeps last-good

/// Observable store polled by the menu-bar UI. `refresh()` fetches both
/// endpoints concurrently, never throws, coalesces overlapping calls via
/// `inflight`, and falls back to the last good payload on failure so the
/// menu keeps showing data while the dashboard is down.
final class Store: ObservableObject {
    @Published private(set) var stats: StatsPayload?
    @Published private(set) var orch: OrchestrationPayload?
    @Published private(set) var lastError: String?
    @Published private(set) var lastUpdated: Date?
    @Published private(set) var inflight = false

    private let baseURL: URL
    private let session: URLSession

    /// Env override lets the offline state be tested by pointing at a dead port.
    static var defaultBaseURL: URL {
        ProcessInfo.processInfo.environment["USAGE_MENUBAR_BASE_URL"]
            .flatMap(URL.init(string:))
            ?? URL(string: "http://127.0.0.1:8787")!
    }

    /// Ephemeral session with 6 s timeouts for both request and resource.
    static func makeSession() -> URLSession {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 6
        config.timeoutIntervalForResource = 6
        return URLSession(configuration: config)
    }

    init(baseURL: URL = Store.defaultBaseURL, session: URLSession = Store.makeSession()) {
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

        async let statsResult: Result<(Data, URLResponse), Error> = fetch(statsURL)
        async let orchResult: Result<(Data, URLResponse), Error> = fetch(orchURL)
        let (statsRaw, orchRaw) = await (statsResult, orchResult)

        // Stats decides staleness and the error state.
        var error: String?
        switch statsRaw {
        case .success(let (data, response)):
            if let decoded = decode(StatsPayload.self, data: data, response: response) {
                stats = decoded
                lastUpdated = Date()
            } else {
                error = decodeError(response)
            }
        case .failure(let err):
            error = err.localizedDescription
        }

        // Orchestration failure alone is prefixed so the UI can tell sources apart.
        switch orchRaw {
        case .success(let (data, response)):
            if let decoded = decode(OrchestrationPayload.self, data: data, response: response) {
                orch = decoded
            } else {
                error = error.map { $0 + "; " } ?? ""
                error! += "orchestration: " + decodeError(response)
            }
        case .failure(let err):
            error = error.map { $0 + "; " } ?? ""
            error! += "orchestration: " + err.localizedDescription
        }

        lastError = error
    }

    // MARK: - Helpers

    private func fetch(_ url: URL) async -> Result<(Data, URLResponse), Error> {
        await withCheckedContinuation { continuation in
            session.dataTask(with: url) { data, response, error in
                if let error {
                    continuation.resume(returning: .failure(error))
                } else if let data, let response {
                    continuation.resume(returning: .success((data, response)))
                } else {
                    continuation.resume(returning: .failure(
                        URLError(.unknown, userInfo: [NSLocalizedDescriptionKey: "empty response"])))
                }
            }.resume()
        }
    }

    private func decode<T: Decodable>(_ type: T.Type, data: Data, response: URLResponse) -> T? {
        guard let http = response as? HTTPURLResponse, (200..<300).contains(http.statusCode) else {
            return nil
        }
        return try? JSONDecoder().decode(type, from: data)
    }

    private func decodeError(_ response: URLResponse) -> String {
        if let http = response as? HTTPURLResponse {
            return "server error: HTTP \(http.statusCode)"
        }
        return "server error: bad response"
    }
}