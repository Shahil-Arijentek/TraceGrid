# Native Mac widget — recon (parked, not built)

Status: **built** — Option A (native menu bar app) shipped 2026-12-17 as `menubar/`; see `menubar/README.md`.

## What a "real Mac widget" would take on this machine

| Constraint (2026-12-09) | Finding | Consequence |
|---|---|---|
| Full Xcode | ❌ Only Command Line Tools (`xcodebuild` unavailable) | A WidgetKit Notification Center widget cannot be built — needs full Xcode + WidgetKit SDK |
| Code signing | ❌ 0 valid signing identities | macOS refuses to load unsigned `.appex` extensions |
| Third-party widget hosts (Übersicht, Geeklets, Chronicshot) | ❌ none installed | No drop-in desktop-widget layer |
| Swift compiler | ✅ Swift 6.4.2 via CLT | A standalone native app can be compiled with `swiftc` (ad-hoc signed) |
| Chrome PWA | ✅ Chrome Apps dir present | "Install as app" window is a cheap fallback |

## Options considered

- **A. Native menu bar app** (recommended if revisited) — `swiftc`-compiled, ad-hoc signed, autostarted by a LaunchAgent (see `docs/autostart.md`). Menu bar shows `● <live agents> · <tokens today>`; click → popover with fleet tree + sparkline + dispatch chips, fed by `/api/stats` + `/api/orchestration` (same data as `widget/fleet-widget.html`). Caveat: ad-hoc signing → Gatekeeper "allow once" on first run.
- **B. Desktop always-on-top window** — borderless Chrome `--app` window pinned by LaunchAgent. Cheap, but it's a browser window (overlaps work, no menu-bar presence).
- **C. Install Xcode → real Notification Center widget** — most native, but ~10 GB download, signing setup, and the sandbox forbids reading `state.db` directly (would fetch from the local server; needs the network entitlement).

## What exists today instead

- `widget/fleet-widget.html` — live HTML widget for the Hermes preview pane / any browser.
- Dashboard autostarts at login (`docs/autostart.md`) at `http://127.0.0.1:8787/`.
- `/api/*` allows local-origin CORS only (`proxy.ts`), which any future native client can reuse.
