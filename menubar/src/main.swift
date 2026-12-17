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
    @StateObject private var poller = Poller()
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        MenuBarExtra(store.title) {
            PopoverView(store: store)
        }
        .menuBarExtraStyle(.window)
        .onChange(of: phase) { newPhase in
            // Scene.task is unavailable for MenuBarExtra on this SDK; scenePhase
            // .active fires once SwiftUI has installed the @StateObjects on the
            // scene, so `store`/`poller` here are the REAL instances (reading
            // them in init() creates throwaway copies — see SwiftUI runtime
            // warning). Poller.start is idempotent, so repeat .active
            // transitions are harmless.
            if newPhase == .active { poller.start(store) }
        }
    }
}

// MARK: - Polling

/// Owns the 5 s repeat timer. Held by `@StateObject` on the App so it lives as
/// long as the menu bar item — independent of whether the popover is open.
/// The timer fires on the main run loop; `refresh()` is main-actor isolated,
/// so the Task inherits the main actor.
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
