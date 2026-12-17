import SwiftUI
import Combine
import AppKit

// MARK: - App entry: menu-bar title + 5 s poll loop

extension Store {
    var title: String { titleText(stats: stats, orch: orch) }
}

@main
struct UsageMenuBarApp: App {
    @StateObject private var store = Store()

    var body: some Scene {
        MenuBarExtra(store.title) {
            PopoverView(store: store)
        }
        .menuBarExtraStyle(.window)
    }
}

// MARK: - Polling

/// Owns the 5 s repeat timer. Held by `@StateObject` in `PopoverView` so it
/// lives as long as the menu bar item. The timer fires on the main run loop;
/// `refresh()` is main-actor isolated, so the Task inherits the main actor.
@MainActor
final class Poller: ObservableObject {
    private var timer: Timer?

    /// Idempotent: the first call fires one refresh immediately and starts the
    /// 5 s repeat; later calls are no-ops.
    func start(_ store: Store) {
        guard timer == nil else { return }
        Task { await store.refresh() }
        timer = Timer.scheduledTimer(withTimeInterval: 5, repeats: true) { [store] _ in
            Task { await store.refresh() }
        }
    }
}
