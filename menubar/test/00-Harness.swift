// Shared check harness for all menubar test files (concatenated first by test.sh).
var failures = 0
func check(_ name: String, _ cond: Bool) {
    if cond {
        print("ok - \(name)")
    } else {
        print("FAIL - \(name)")
        failures += 1
    }
}
