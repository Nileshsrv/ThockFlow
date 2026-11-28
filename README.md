# ThockFlow

A lightweight Windows 10/11 desktop application that turns any laptop keyboard into a mechanical keyboard with 48 switch profiles, layout-independent spatial audio, per-app profiles, a live taskbar WPM pill, and ambient soundscapes.

## Features
- **48 Mechanical Switch Profiles**: Smoothly ordered from deep lubed *Thock* (Topre 45g, Boba U4T, Oil King) through *Creamy* and *Tactile* (Holy Panda, Zealios V2) to bright *Clack* and *Clicky* (Box Jade, Model M, Alps Blue).
- **Layout-Independent Spatial Audio**: Mapped by physical PS/2 scan codes and extended flags so left-hand keys pan left and right-hand keys pan right on QWERTY, AZERTY, Dvorak, and non-Latin layouts.
- **Per-App Profiles & Auto-Mute**: Automatically switches sound profiles per app (VS Code, Cursor, Word, Notion, Obsidian) and silences itself in calls (Zoom, Microsoft Teams, Discord, Google Meet in browsers). Supports `exe`, `path_glob`, `title_contains`, and `title_regex` rules.
- **Taskbar WPM Side-Panel Pill**: Toggleable, non-focus-stealing, per-monitor DPI-aware live WPM/CPM pill docked beside the Windows taskbar on any monitor edge.
- **Seamless Ambient Soundscapes**: Rain, Ocean, and Fire stereo loops with independent volume control.
- **System Tray & Global Hotkey**: Closing the window hides to the system tray; press `Ctrl+Alt+T` (configurable) anywhere to mute or unmute.

## Privacy Guarantee
ThockFlow **never records, logs, stores, or transmits what you type**. Keystroke events are processed strictly in memory for audio playback and rolling WPM counts. No network connections are made at runtime.

## Quick Start (Python)
1. Unzip `ThockFlow-Windows.zip`.
2. Double-click `install_and_run.bat` (creates `.venv`, installs pinned dependencies, and launches `ThockFlow`).

## Building the Windows `.exe` & Installer
### Local Build
Run `build_exe.bat` on Windows 10/11. PyInstaller (`ThockFlow.spec`) generates:
- `dist/ThockFlow.exe` (single-file portable executable)
- `dist/ThockFlow-Portable/` (one-folder distribution)

To create a Windows installer (`ThockFlow-Setup-1.0.0.exe`), open `installer/ThockFlow.iss` in **Inno Setup 6** and click **Compile**.

### Cloud Build (GitHub Actions)
Push this repository to GitHub; `.github/workflows/build-exe.yml` runs the asset verifier, unit tests, and compiles both Windows artifacts automatically.

## SmartScreen & Antivirus Notes
Because ThockFlow installs a global `WH_KEYBOARD_LL` hook to play keystroke sounds system-wide and unsigned `.exe` builds lack an Authenticode signature, Windows SmartScreen or some antivirus heuristics may show a warning on first launch.
- **To verify**: inspect the source code in `app/` or build locally with `build_exe.bat`.
- **To code-sign for distribution**: obtain an Authenticode / EV code-signing certificate and run:
  ```powershell
  signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 dist\ThockFlow.exe
  ```

## Troubleshooting & FAQ
- **No WebView2 Runtime**: Windows 11 includes WebView2; on Windows 10, install the [Microsoft Edge WebView2 Evergreen Bootstrapper](https://developer.microsoft.com/en-us/microsoft-edge/webview2/).
- **Logs**: Rotating logs (without keystroke data) are saved in `%APPDATA%\ThockFlow\logs\thockflow.log`.
- **Audio device switched**: ThockFlow automatically detects default output changes (plugging/unplugging headphones) and reinitializes the audio mixer.
