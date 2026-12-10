# Changelog

## Unreleased (2026-12-11)

### Added
- **Typing Stats tab**: session and daily average WPM (over active typing time), peak WPM (best 5-second burst), keys pressed, typing time, a 7-day average-WPM chart with hover/focus tooltips, all-time totals, and a two-click *Reset Stats*. Only aggregate counts are stored (`%APPDATA%\ThockFlow\stats.json`, 90-day history); keys are not counted while the screen is locked.
- **Draggable WPM pill**: the pill stays where you drag it and the position is remembered across restarts; right-click it, use *Snap to Taskbar* in Settings, or the tray menu to dock it again.

### Fixed
- **Startup "Not Responding" freeze**: the JS API exposed the backend publicly, so pywebview walked the window and WinForms object graph on the UI thread at page load (each window-geometry property can block up to 15 s). Always hung when started minimized; intermittent otherwise.
- **Start with Windows never worked**: both the app and the installer wrote to `Software\Microsoft\CurrentVersion\Run` (missing `\Windows\`). The in-app toggle now also reflects the real autostart state.
- **WPM pill snapped back** to the taskbar on the next WPM update after being dragged.
- **UI initialized twice on slow cold starts**, so every button handler ran twice (one *Add Rule* click added two rules) and two status-polling loops ran.
- Window could reopen **off-screen** after closing while minimized or unplugging a monitor; saved window bounds were also lost.
- Audio re-init storm when a key was pressed during an audio device change.

### Changed
- Installer: per-user (no admin), closes a running ThockFlow before install/uninstall, removes any autostart entry on uninstall, warns if WebView2 is missing, and ticks *desktop shortcut* and *start with Windows* by default.
- Performance (identical output): coalesced slider updates, self-scheduling status polling that slows while hidden, cached fonts and C-level premultiply for the WPM pill, LRU sound cache, and UPX disabled in the PyInstaller spec.

## 1.0.0 (2026-11-28)
- **Non-blocking Hook Architecture**: Moved all audio/WPM/profile work off `WH_KEYBOARD_LL` onto a `queue.SimpleQueue` worker thread with `LLKHF_INJECTED` filtering and sleep/resume watchdog.
- **64-bit Safe Win32 Bindings**: Explicit `argtypes`/`restype` across all `ctypes` calls, Per-Monitor V2 DPI awareness, single-instance mutex, session-lock auto-mute, global hotkey (`Ctrl+Alt+T`), and `HKCU\...\Run` autostart.
- **DSP Audio Overhaul**: Regenerated all 48 switch packs (`r = 0.9771` brightness-to-centroid correlation, `-16.77 dBFS` normalized, zero DC offset) with 3 round-robin micro-variants, post-play stereo panning, and automatic audio-device-change recovery.
- **Scan-Code Spatial Map**: Layout-independent physical scan codes + extended keys (Numpad, Nav cluster, L/R modifiers).
- **Per-App Profiles**: Event-driven `SetWinEventHook` + UWP `ApplicationFrameHost.exe` resolution + ordered `exe`/`path_glob`/`title_contains`/`title_regex` rules.
- **DPI-Aware Taskbar WPM Pill**: `SHAppBarMessage` + `GetDpiForMonitor` docking on any taskbar edge/monitor with `WS_EX_NOACTIVATE`.
- **UI & Packaging**: DWM Mica/Acrylic + dark fallback, strict CSP, inline SVGs, test-typing area, onboarding & About modals, `ThockFlow.spec`, Inno Setup script, and `tests/test_thockflow.py`.
