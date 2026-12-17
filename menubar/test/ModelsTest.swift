import Foundation

// Build a struct of type T from a JSON string, so tests can construct values
// without custom initializers on the Decodable structs.
func fixture<T: Decodable>(_ json: String, as type: T.Type) -> T {
    try! JSONDecoder().decode(type, from: Data(json.utf8))
}

// Real live shape of http://127.0.0.1:8787/api/stats (verified).
let json = """
{"summary":{"total_tokens":8883916,"input_tokens":7654336,"output_tokens":1229580,"cache_read_tokens":86575248,"cache_write_tokens":0,"sessions":107,"active_sessions":2,"estimated_cost_usd":0},
 "models":[{"model":"glm-5.4","total_tokens":5000000},{"model":"qwen4-35b-a3b","total_tokens":3883916}],
 "trend":[{"date":"2026-12-17","model":"qwen4-35b-a3b","total_tokens":384667},{"date":"2026-12-16","model":"glm-5.4","total_tokens":100}],
 "sessions":[{"id":"local-abc","source":"cron","model":"glm-5.4","display_name":null,"title":"glm-loop · Dec 17","input_tokens":23229,"output_tokens":2845,"total_tokens":26074,"active":false,"end_reason":"cron_complete"}],
 "generated_at":"2026-12-17 10:49","degraded":false}
"""

// decodes a real-shaped stats payload
do {
    let payload = try JSONDecoder().decode(StatsPayload.self, from: Data(json.utf8))
    check("real-shaped payload: summary?.cache_read_tokens == 86575248",
          payload.summary?.cache_read_tokens == 86575248)
    check("real-shaped payload: sessions?.count == 1", payload.sessions?.count == 1)
} catch {
    check("real-shaped payload decodes", false)
}

// decodes when a non-optional-looking field is missing
do {
    let partial = #"{"summary":{"total_tokens":1},"sessions":[{"id":"x"}]}"#
    let payload = try JSONDecoder().decode(StatsPayload.self, from: Data(partial.utf8))
    check("partial payload: models == nil", payload.models == nil)
    check("partial payload: sessions?[0].title == nil", payload.sessions?[0].title == nil)
} catch {
    check("partial payload decodes", false)
}

// fmtK — note 1_250_000 → "1.2M": C printf %.1f rounds half-to-even (1.25 → 1.2).
check("fmtK(0) == \"0\"", fmtK(0) == "0")
check("fmtK(999) == \"999\"", fmtK(999) == "999")
check("fmtK(1200) == \"1.2K\"", fmtK(1200) == "1.2K")
check("fmtK(1000000) == \"1M\"", fmtK(1000000) == "1M")
check("fmtK(1250000) == \"1.2M\"", fmtK(1250000) == "1.2M")
check("fmtK(2500000000) == \"2.50B\"", fmtK(2500000000) == "2.50B")

// chipState
check("chipState(\"completed\") == .done", chipState("completed") == .done)
check("chipState(\"running\") == .running", chipState("running") == .running)
check("chipState(\"failed\") == .failed", chipState("failed") == .failed)
check("chipState(nil) == .done", chipState(nil) == .done)
check("chipState(\"QUEUED\") == .running", chipState("QUEUED") == .running)

// relTime parses space-separated timestamps (both HH:mm and HH:mm:ss shapes).
var comps = DateComponents()
comps.year = 2026
comps.month = 12
comps.day = 17
comps.hour = 12
comps.minute = 0
comps.second = 0
let fixedNow = Calendar.current.date(from: comps)!

check("relTime(\"2026-12-17 11:58\") == \"2m ago\"",
      relTime("2026-12-17 11:58", now: fixedNow) == "2m ago")
check("relTime(\"2026-12-17 11:59:40\") == \"20s ago\"",
      relTime("2026-12-17 11:59:40", now: fixedNow) == "20s ago")
check("relTime(nil) == \"\"", relTime(nil, now: fixedNow) == "")
check("relTime(\"garbage\") == \"\"", relTime("garbage", now: fixedNow) == "")
check("relTime(future timestamp) == \"\" (clock skew guard)",
      relTime("2026-12-17 12:00:40", now: fixedNow) == "")

// tokensToday uses local date key
var compsToday = DateComponents()
compsToday.year = 2026
compsToday.month = 12
compsToday.day = 17
compsToday.hour = 15
compsToday.minute = 0
let nowSameDay = Calendar.current.date(from: compsToday)!

var compsNext = DateComponents()
compsNext.year = 2026
compsNext.month = 12
compsNext.day = 18
compsNext.hour = 0
compsNext.minute = 1
let nowNextDay = Calendar.current.date(from: compsNext)!

let trendRows = [
    fixture(#"{"date":"2026-12-17","model":"qwen4-35b-a3b","total_tokens":384667}"#, as: TrendRow.self),
    fixture(#"{"date":"2026-12-16","model":"glm-5.4","total_tokens":100}"#, as: TrendRow.self),
]
check("tokensToday same-day == 384667", tokensToday(trendRows, now: nowSameDay) == 384667)
check("tokensToday next-day == 0", tokensToday(trendRows, now: nowNextDay) == 0)

// titleText
let decoded = try! JSONDecoder().decode(StatsPayload.self, from: Data(json.utf8))
check("titleText(nil, nil) == \"⚠︎ offline\"", titleText(stats: nil, orch: nil) == "⚠︎ offline")

// The API sets live: true only when an active root exists (usage-db.ts L654-661),
// so a live payload always carries an active root.
let liveOrch = fixture(#"{"live":true,"root":{"id":"root-1","source":"cron","active":true},"children":[{"id":"child-1","source":"cli","active":true}]}"#, as: OrchestrationPayload.self)
let deadOrch = fixture(#"{"live":false,"root":{"id":"root-1","source":"cron","active":false},"children":[{"id":"child-1","source":"cli","active":true}]}"#, as: OrchestrationPayload.self)
check("titleText live == \"● 1 · 384.7K\"",
      titleText(stats: decoded, orch: liveOrch) == "● 1 · 384.7K")
check("titleText not-live == \"○ 1 · 384.7K\"",
      titleText(stats: decoded, orch: deadOrch) == "○ 1 · 384.7K")

// isLive requires live and active root
let liveInactiveRoot = fixture(#"{"live":true,"root":{"id":"r","active":false}}"#, as: OrchestrationPayload.self)
let liveActiveRoot = fixture(#"{"live":true,"root":{"id":"r","active":true}}"#, as: OrchestrationPayload.self)
check("isLive(live: true, root.active: false) == false", isLive(liveInactiveRoot) == false)
check("isLive(live: true, root.active: true) == true", isLive(liveActiveRoot) == true)
check("isLive(nil) == false", isLive(nil) == false)

// sessionLabel
let titled = fixture(#"{"id":"s1","source":"cron","display_name":"dn","title":" tt "}"#, as: SessionRow.self)
check("sessionLabel: title wins over display_name", sessionLabel(titled) == "tt")

let junkTitle = fixture(#"{"id":"s2","source":"cron","display_name":"dn","title":"..."}"#, as: SessionRow.self)
check("sessionLabel: \"...\" title falls through to display_name", sessionLabel(junkTitle) == "dn")

let noLabels = fixture(#"{"id":"local-abc4dd55d8256457fa9dd","source":"cron"}"#, as: SessionRow.self)
check("sessionLabel: both nil → \"cron local-abc4dd55d825\"",
      sessionLabel(noLabels) == "cron local-abc4dd55d825")

// dispatchLabel
let labelled = fixture(#"{"delegation_id":"d-1","state":"running","task_label":"  do the thing  "}"#, as: OrchestrationDispatch.self)
check("dispatchLabel: task_label trimmed", dispatchLabel(labelled) == "do the thing")
let unlabelled = fixture(#"{"delegation_id":"abcdef1234567890","state":"running"}"#, as: OrchestrationDispatch.self)
check("dispatchLabel: nil label → first 12 chars of delegation_id",
      dispatchLabel(unlabelled) == "abcdef123456")

// trendSeries — zero-filled last-14-day local series ending today.
var compsTrend = DateComponents()
compsTrend.year = 2026
compsTrend.month = 12
compsTrend.day = 17
compsTrend.hour = 15
compsTrend.minute = 0
compsTrend.second = 0
let trendNow = Calendar.current.date(from: compsTrend)!

let jsonPayload = try! JSONDecoder().decode(StatsPayload.self, from: Data(json.utf8))
let jsonTrend = jsonPayload.trend ?? []
let series = trendSeries(jsonTrend, now: trendNow)
check("trendSeries zero-fills and orders last 14 local days: count == 14",
      series.count == 14)
check("trendSeries zero-fills and orders last 14 local days: last is today",
      series.last?.key == "2026-12-17" && series.last?.value == 384667)
check("trendSeries zero-fills and orders last 14 local days: [12] is yesterday",
      series[12].key == "2026-12-16" && series[12].value == 100)
check("trendSeries zero-fills and orders last 14 local days: [0] is oldest, zero",
      series[0].key == "2026-12-04" && series[0].value == 0)

let sameDayRows = [
    fixture(#"{"date":"2026-12-17","total_tokens":100}"#, as: TrendRow.self),
    fixture(#"{"date":"2026-12-17","total_tokens":50}"#, as: TrendRow.self),
]
let summedSeries = trendSeries(sameDayRows, now: trendNow)
check("trendSeries sums same-day rows", summedSeries.last?.value == 150)

let emptySeries = trendSeries([], now: trendNow)
check("trendSeries handles empty input: 14 zero points",
      emptySeries.count == 14 && emptySeries.allSatisfy { $0.value == 0 })

// dashboardURL — the deep link used by the popover's session rows and footer.
check("dashboardURL(sessionID: \"local-abc\") == \"http://127.0.0.1:8787/?session=local-abc\"",
      dashboardURL(sessionID: "local-abc").absoluteString == "http://127.0.0.1:8787/?session=local-abc")
check("dashboardURL(sessionID: nil) == \"http://127.0.0.1:8787/\"",
      dashboardURL(sessionID: nil).absoluteString == "http://127.0.0.1:8787/")
