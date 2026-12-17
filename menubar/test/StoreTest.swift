import Foundation

// MARK: - MockURLProtocol: records requests, serves canned responses keyed by URL.path

final class MockURLProtocol: URLProtocol {
    // Canned (status, body) per path, set by each test before refreshing.
    static var responses: [String: (Int, Data)] = [:]
    // Every request URL.path seen, in order.
    static var requestPaths: [String] = []

    static func reset() {
        responses = [:]
        requestPaths = []
    }

    static func count(path: String) -> Int {
        requestPaths.filter { $0 == path }.count
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        guard let url = request.url else {
            client?.urlProtocol(self, didFailWithError: URLError(.badURL))
            return
        }
        MockURLProtocol.requestPaths.append(url.path)
        let (status, body) = MockURLProtocol.responses[url.path] ?? (200, Data())
        let response = HTTPURLResponse(url: url, statusCode: status,
                                       httpVersion: "HTTP/1.1", headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: body)
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}

// MARK: - Fixtures

let storeStatsJSON = """
{"summary":{"total_tokens":8883916,"input_tokens":7654336,"output_tokens":1229580,"cache_read_tokens":86575248,"cache_write_tokens":0,"sessions":107,"active_sessions":2,"estimated_cost_usd":0},
 "models":[{"model":"glm-5.4","total_tokens":5000000}],
 "trend":[{"date":"2026-12-17","model":"qwen4-35b-a3b","total_tokens":384667}],
 "sessions":[{"id":"local-abc","source":"cron","model":"glm-5.4","title":"glm-loop · Dec 17","active":false}],
 "generated_at":"2026-12-17 10:49","degraded":false}
"""

let storeOrchJSON = """
{"root":{"id":"r","active":true},"children":[{"id":"c"}],"live":true,"live_root_count":1,"dispatches":[]}
"""

func makeMockStore() -> Store {
    let config = URLSessionConfiguration.ephemeral
    config.protocolClasses = [MockURLProtocol.self]
    let session = URLSession(configuration: config)
    return Store(baseURL: URL(string: "http://127.0.0.1:8787")!, session: session)
}

// Async helper: run an async block on a background task and block the main
// thread until it completes (URLSession callbacks need a live run loop on the
// calling thread; blocking it here keeps top-level code synchronous).
func runAsync(_ block: @escaping () async -> Void) {
    let sem = DispatchSemaphore(value: 0)
    Task.detached {
        await block()
        sem.signal()
    }
    sem.wait()
}

// MARK: - Test 1: first successful refresh populates stats and orch

do {
    MockURLProtocol.reset()
    MockURLProtocol.responses["/api/stats"] = (200, Data(storeStatsJSON.utf8))
    MockURLProtocol.responses["/api/orchestration"] = (200, Data(storeOrchJSON.utf8))
    let store = makeMockStore()
    runAsync {
        await store.refresh()
        check("first successful refresh: stats populated", store.stats != nil)
        check("first successful refresh: orch populated", store.orch != nil)
        check("first successful refresh: lastError nil", store.lastError == nil)
        check("first successful refresh: lastUpdated set", store.lastUpdated != nil)
        check("first successful refresh: inflight false", store.inflight == false)
    }
}

// MARK: - Test 2: stats failure with no prior payload keeps stats nil and sets lastError

do {
    MockURLProtocol.reset()
    MockURLProtocol.responses["/api/stats"] = (500, Data())
    MockURLProtocol.responses["/api/orchestration"] = (200, Data(storeOrchJSON.utf8))
    let store = makeMockStore()
    runAsync {
        await store.refresh()
        check("stats 500 with no prior: stats stays nil", store.stats == nil)
        check("stats 500 with no prior: lastError set", store.lastError != nil)
        check("stats 500 with no prior: isStale false", store.isStale == false)
    }
}

// MARK: - Test 3: stats failure after a good payload keeps old payload and marks stale

do {
    MockURLProtocol.reset()
    MockURLProtocol.responses["/api/stats"] = (200, Data(storeStatsJSON.utf8))
    MockURLProtocol.responses["/api/orchestration"] = (200, Data(storeOrchJSON.utf8))
    let store = makeMockStore()
    runAsync {
        await store.refresh()
        // Now stats fails.
        MockURLProtocol.responses["/api/stats"] = (500, Data())
    }
    runAsync {
        await store.refresh()
        check("stats 500 after good: old stats kept", store.stats != nil)
        check("stats 500 after good: isStale true", store.isStale == true)
    }
}

// MARK: - Test 4: orchestration failure alone keeps stats live

do {
    MockURLProtocol.reset()
    MockURLProtocol.responses["/api/stats"] = (200, Data(storeStatsJSON.utf8))
    MockURLProtocol.responses["/api/orchestration"] = (500, Data())
    let store = makeMockStore()
    runAsync {
        await store.refresh()
        check("orch 500: stats still populated", store.stats != nil)
        check("orch 500: lastError has orchestration: prefix",
              store.lastError?.hasPrefix("orchestration:") == true)
    }
}

// MARK: - Test 5: concurrent refresh calls are coalesced

do {
    MockURLProtocol.reset()
    MockURLProtocol.responses["/api/stats"] = (200, Data(storeStatsJSON.utf8))
    MockURLProtocol.responses["/api/orchestration"] = (200, Data(storeOrchJSON.utf8))
    let store = makeMockStore()
    runAsync {
        // Fire both without awaiting in between; the inflight guard must
        // coalesce the second call so only one /api/stats request is made.
        async let a = store.refresh()
        async let b = store.refresh()
        _ = await (a, b)
        check("concurrent refreshes: exactly one /api/stats request",
              MockURLProtocol.count(path: "/api/stats") == 1)
    }
}
