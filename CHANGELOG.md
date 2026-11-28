# Changelog

## 1.0.0 (2026-11-28)
- **Non-blocking Hook Architecture**: Moved all audio/WPM/profile work off `WH_KEYBOARD_LL` onto a `queue.SimpleQueue` worker thread with `LLKHF_INJECTED` filtering and sleep/resume watchdog.
- **64-bit Safe Win32 Bindings**: Explicit `argtypes`/`restype` across all `ctypes` calls, Per-Monitor V2 DPI awareness, single-instance mutex, session-lock auto-mute, global hotkey (`Ctrl+Alt+T`), and `HKCU\...\Run` autostart.
- **DSP Audio Overhaul**: Regenerated all 48 switch packs (`r = 0.9771` brightness-to-centroid correlation, `-16.77 dBFS` normalized, zero DC offset) with 3 round-robin micro-variants, post-play stereo panning, and automatic audio-device-change recovery.
- **Scan-Code Spatial Map**: Layout-independent physical scan codes + extended keys (Numpad, Nav cluster, L/R modifiers).
- **Per-App Profiles**: Event-driven `SetWinEventHook` + UWP `ApplicationFrameHost.exe` resolution + ordered `exe`/`path_glob`/`title_contains`/`title_regex` rules.
- **DPI-Aware Taskbar WPM Pill**: `SHAppBarMessage` + `GetDpiForMonitor` docking on any taskbar edge/monitor with `WS_EX_NOACTIVATE`.
- **UI & Packaging**: DWM Mica/Acrylic + dark fallback, strict CSP, inline SVGs, test-typing area, onboarding & About modals, `ThockFlow.spec`, Inno Setup script, and `tests/test_thockflow.py`.
