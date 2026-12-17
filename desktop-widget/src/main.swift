import AppKit
import Combine
import SwiftUI

// MARK: - Entry Point

@main
struct UsageDesktopWidgetMain {
    @MainActor
    static func main() {
        let application = NSApplication.shared
        application.setActivationPolicy(.accessory)

        let delegate = AppDelegate()
        // `NSApplication.delegate` is a weak reference, so keep a strong handle alive.
        AppDelegate.retainedDelegate = delegate
        application.delegate = delegate

        application.run()
    }
}

// MARK: - Draggable Window & Views

private final class WidgetWindow: NSWindow {
    override var canBecomeKey: Bool { true }

    private var initialMouseDown: NSEvent?
    private var didStartDrag = false

    override func sendEvent(_ event: NSEvent) {
        switch event.type {
        case .leftMouseDown:
            initialMouseDown = event
            didStartDrag = false
            super.sendEvent(event)
        case .leftMouseDragged:
            if !didStartDrag, let down = initialMouseDown {
                let dx = event.locationInWindow.x - down.locationInWindow.x
                let dy = event.locationInWindow.y - down.locationInWindow.y
                if hypot(dx, dy) > 3 {
                    didStartDrag = true
                    performDrag(with: down)
                    return
                }
            }
            super.sendEvent(event)
        case .leftMouseUp:
            initialMouseDown = nil
            didStartDrag = false
            super.sendEvent(event)
        default:
            super.sendEvent(event)
        }
    }
}

private final class DraggableVisualEffectView: NSVisualEffectView {
    override var mouseDownCanMoveWindow: Bool { true }
}

private final class DraggableHostingView<Content: View>: NSHostingView<Content> {
    override var mouseDownCanMoveWindow: Bool { true }
}

// MARK: - Application Delegate

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate {

    /// Strong reference to the delegate; `NSApplication.delegate` does not retain it.
    static var retainedDelegate: AppDelegate?

    private enum Keys {
        static let originX = "widgetOriginX"
        static let originY = "widgetOriginY"
    }

    private enum Layout {
        static let width: CGFloat = 320
        static let minHeight: CGFloat = 120
        static let cornerRadius: CGFloat = 22
        static let borderWidth: CGFloat = 1
        static let borderAlpha: CGFloat = 0.18
        static let screenMargin: CGFloat = 24
        static let topOffset: CGFloat = 220
        static let refreshInterval: TimeInterval = 5
    }

    private var store: Store?
    private var window: NSWindow?
    private var suppressPositionSave = false
    private var hostingView: NSHostingView<WidgetView>?
    private var container: NSVisualEffectView?
    private var refreshTimer: Timer?
    private var storeCancellable: AnyCancellable?

    // MARK: Lifecycle

    func applicationDidFinishLaunching(_ notification: Notification) {
        let store = Store()
        self.store = store

        let (window, container, hosting) = makeWindow(hosting: store)
        self.window = window
        self.container = container
        self.hostingView = hosting

        storeCancellable = store.objectWillChange
            .receive(on: DispatchQueue.main)
            .sink { [weak self] _ in
                DispatchQueue.main.async {
                    self?.resizeWindowToFit()
                }
            }

        window.orderFrontRegardless()

        Task { @MainActor in
            await store.refresh()
        }

        startRefreshTimer()
    }

    func applicationWillTerminate(_ notification: Notification) {
        refreshTimer?.invalidate()
        refreshTimer = nil
        storeCancellable?.cancel()
        storeCancellable = nil
        window?.delegate = nil
        window = nil
        hostingView = nil
        container = nil
        store = nil
    }

    // MARK: Window Construction

    private func makeWindow(hosting store: Store) -> (NSWindow, NSVisualEffectView, NSHostingView<WidgetView>) {
        let hostingView = DraggableHostingView(rootView: WidgetView(store: store))
        hostingView.frame = NSRect(origin: .zero, size: NSSize(width: Layout.width, height: 1))
        hostingView.layoutSubtreeIfNeeded()

        let fitting = hostingView.fittingSize
        let height = fitting.height.isFinite && fitting.height > 0 ? fitting.height : Layout.minHeight
        let contentSize = NSSize(width: Layout.width, height: height)

        let effectView = DraggableVisualEffectView(frame: NSRect(origin: .zero, size: contentSize))
        effectView.material = .hudWindow
        effectView.blendingMode = .behindWindow
        effectView.state = .active
        effectView.appearance = NSAppearance(named: .darkAqua)
        effectView.wantsLayer = true
        effectView.layer?.cornerRadius = Layout.cornerRadius
        effectView.layer?.masksToBounds = true
        effectView.layer?.borderWidth = Layout.borderWidth
        effectView.layer?.borderColor = NSColor.white.withAlphaComponent(Layout.borderAlpha).cgColor
        effectView.autoresizingMask = [.width, .height]
        effectView.menu = makeContextMenu()

        hostingView.translatesAutoresizingMaskIntoConstraints = false
        effectView.addSubview(hostingView)
        NSLayoutConstraint.activate([
            hostingView.leadingAnchor.constraint(equalTo: effectView.leadingAnchor),
            hostingView.trailingAnchor.constraint(equalTo: effectView.trailingAnchor),
            hostingView.topAnchor.constraint(equalTo: effectView.topAnchor),
            hostingView.bottomAnchor.constraint(equalTo: effectView.bottomAnchor)
        ])

        let window = WidgetWindow(
            contentRect: NSRect(origin: .zero, size: contentSize),
            styleMask: [.borderless],
            backing: .buffered,
            defer: false
        )
        window.isOpaque = false
        window.backgroundColor = .clear
        window.hasShadow = true
        window.level = NSWindow.Level(rawValue: Int(CGWindowLevelForKey(.desktopIconWindow)) + 1)
        window.collectionBehavior = [.canJoinAllSpaces, .stationary, .ignoresCycle]
        window.isMovableByWindowBackground = true
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.contentView = effectView
        window.setFrameOrigin(Self.restoredOrigin(for: contentSize))

        return (window, effectView, hostingView)
    }

    private func resizeWindowToFit() {
        guard let window, let hostingView else { return }
        hostingView.layoutSubtreeIfNeeded()
        let fitting = hostingView.fittingSize
        let targetHeight = fitting.height.isFinite && fitting.height > 0 ? ceil(fitting.height) : Layout.minHeight
        let oldFrame = window.frame
        guard abs(oldFrame.height - targetHeight) > 1 else { return }
        // Keep the top edge pinned as content expands/collapses.
        let newOriginY = oldFrame.maxY - targetHeight
        let newFrame = NSRect(x: oldFrame.origin.x, y: newOriginY, width: Layout.width, height: targetHeight)
        window.setFrame(newFrame, display: true)
    }

    // MARK: Position Persistence

    private static func restoredOrigin(for size: NSSize) -> NSPoint {
        let defaults = UserDefaults.standard
        guard defaults.object(forKey: Keys.originX) != nil,
              defaults.object(forKey: Keys.originY) != nil
        else {
            return defaultOrigin(for: size)
        }
        let saved = NSPoint(x: defaults.double(forKey: Keys.originX),
                            y: defaults.double(forKey: Keys.originY))
        return clamp(saved, within: visibleFrame(), size: size)
    }

    private static func defaultOrigin(for size: NSSize) -> NSPoint {
        let visible = visibleFrame()
        return NSPoint(x: visible.maxX - size.width - Layout.screenMargin,
                       y: visible.maxY - size.height - Layout.topOffset)
    }

    private static func visibleFrame() -> NSRect {
        NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
    }

    private static func clamp(_ origin: NSPoint, within visible: NSRect, size: NSSize) -> NSPoint {
        let minX = visible.minX
        let minY = visible.minY
        let maxX = max(minX, visible.maxX - size.width)
        let maxY = max(minY, visible.maxY - size.height)
        return NSPoint(x: min(max(origin.x, minX), maxX),
                       y: min(max(origin.y, minY), maxY))
    }

    func windowDidMove(_ notification: Notification) {
        guard !suppressPositionSave else { return }
        guard let window = window else { return }
        let origin = window.frame.origin
        let defaults = UserDefaults.standard
        defaults.set(Double(origin.x), forKey: Keys.originX)
        defaults.set(Double(origin.y), forKey: Keys.originY)
    }

    // MARK: Context Menu

    private func makeContextMenu() -> NSMenu {
        let menu = NSMenu()
        menu.autoenablesItems = false

        func item(_ title: String, _ action: Selector) -> NSMenuItem {
            let menuItem = NSMenuItem(title: title, action: action, keyEquivalent: "")
            menuItem.target = self
            return menuItem
        }

        menu.addItem(item("Refresh Now", #selector(refreshNow)))
        menu.addItem(item("Open Dashboard", #selector(openDashboard)))
        menu.addItem(item("Reset Position", #selector(resetPosition)))
        menu.addItem(.separator())
        menu.addItem(item("Quit Usage Widget", #selector(quitWidget)))

        return menu
    }

    @objc private func refreshNow() {
        Task { @MainActor in
            await self.store?.refresh()
        }
    }

    @objc private func openDashboard() {
        NSWorkspace.shared.open(dashboardURL(sessionID: nil))
    }

    @objc private func resetPosition() {
        let defaults = UserDefaults.standard
        defaults.removeObject(forKey: Keys.originX)
        defaults.removeObject(forKey: Keys.originY)
        guard let window = window else { return }
        suppressPositionSave = true
        defer { suppressPositionSave = false }
        window.setFrameOrigin(Self.defaultOrigin(for: window.frame.size))
    }

    /// Quit must actually quit: bootout the LaunchAgent first (KeepAlive would
    /// otherwise relaunch us ~10 s later), then terminate. A failed bootout
    /// (agent not installed yet) is fine — we still terminate.
    @objc private func quitWidget() {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/bin/launchctl")
        process.arguments = ["bootout", "gui/\(getuid())/com.shahil.usage-dashboard.desktop-widget"]
        do {
            try process.run()
            process.waitUntilExit()
        } catch {
            // launchctl missing or not runnable — terminate anyway.
        }
        NSApp.terminate(nil)
    }

    // MARK: Refresh Timer

    private func startRefreshTimer() {
        refreshTimer?.invalidate()
        let timer = Timer.scheduledTimer(
            timeInterval: Layout.refreshInterval,
            target: self,
            selector: #selector(handleRefreshTimer),
            userInfo: nil,
            repeats: true
        )
        RunLoop.main.add(timer, forMode: .common)
        refreshTimer = timer
    }

    @objc private func handleRefreshTimer() {
        Task { @MainActor in
            await self.store?.refresh()
        }
    }
}
