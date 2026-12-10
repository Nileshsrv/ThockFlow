# ThockFlow

A lightweight Windows 10/11 desktop application that turns any laptop keyboard into a mechanical keyboard with 48 switch profiles, layout-independent spatial audio, per-app profiles, a live taskbar WPM pill, typing stats, and ambient soundscapes.

## Features
- **48 Mechanical Switch Profiles**: Smoothly ordered from deep lubed *Thock* (Topre 45g, Boba U4T, Oil King) through *Creamy* and *Tactile* (Holy Panda, Zealios V2) to bright *Clack* and *Clicky* (Box Jade, Model M, Alps Blue).
- **Layout-Independent Spatial Audio**: Mapped by physical PS/2 scan codes and extended flags so left-hand keys pan left and right-hand keys pan right on QWERTY, AZERTY, Dvorak, and non-Latin layouts.
- **Per-App Profiles & Auto-Mute**: Automatically switches sound profiles per app (VS Code, Cursor, Word, Notion, Obsidian) and silences itself in calls (Zoom, Microsoft Teams, Discord, Google Meet in browsers). Supports `exe`, `path_glob`, `title_contains`, and `title_regex` rules.
- **Taskbar WPM Side-Panel Pill**: Toggleable, non-focus-stealing, per-monitor DPI-aware live WPM/CPM pill. It docks beside the Windows taskbar on any monitor edge, or **drag it anywhere** and it remembers the spot across restarts. Right-click the pill (or use *Snap to Taskbar* in Settings / the tray menu) to dock it again.
- **Typing Stats**: A *Typing Stats* tab with **This Session** and **Today** average WPM, peak WPM, keys pressed, and typing time, plus a **7-day average-WPM chart** (hover a bar for that day's details) and all-time totals.
  - *Average WPM* is measured over active typing time; pauses longer than 2 seconds are excluded (5 characters = 1 word).
  - *Peak WPM* is your best rolling 5-second burst (counted once at least 15 characters are in the window).
  - History is kept for 90 days. *Reset Stats* (click twice to confirm) erases it.
- **Seamless Ambient Soundscapes**: Rain, Ocean, and Fire stereo loops with independent volume control.
- **System Tray & Global Hotkey**: Closing the window hides to the system tray; press `Ctrl+Alt+T` (configurable) anywhere to mute or unmute.
- **Start with Windows**: Optional, from the installer, *Spatial & Settings*, or the tray menu. ThockFlow then starts quietly in the tray when you sign in.

## Privacy Guarantee
ThockFlow **never records, logs, or transmits what you type**. Keystroke events are processed in memory for audio playback and WPM. *Typing Stats* saves only aggregate totals on this PC (number of keys, typing time, WPM figures), **never which keys you pressed**, and keys are not counted while the screen is locked. You can erase the stats at any time. No network connections are made at runtime.

## Install (for users)
1. Run `ThockFlow-Setup-1.0.0.exe`. It installs for the current user only (no admin rights needed) into `%LOCALAPPDATA%\Programs\ThockFlow`, with a Start menu entry.
2. Choose the options: **desktop shortcut** and **start automatically when Windows starts** (both ticked by default).
3. Because the installer isn't code-signed, Windows may show *"Windows protected your PC"*. Click **More info → Run anyway**. (See [SmartScreen & Antivirus Notes](#smartscreen--antivirus-notes).)

To uninstall, use **Settings → Apps → Installed apps → ThockFlow**. Uninstalling closes ThockFlow if it is running and removes its files, shortcuts, and autostart entry; your settings and stats in `%APPDATA%\ThockFlow` are kept.

## Quick Start (from source)
1. Clone this repository.
2. Double-click `install_and_run.bat` (creates `.venv`, installs pinned dependencies, and launches `ThockFlow`).

## Building the Windows `.exe` & Installer
### Local Build
Run `build_exe.bat` on Windows 10/11. PyInstaller (`ThockFlow.spec`) generates:
- `dist/ThockFlow-Portable/` (one-folder distribution, which the installer packages and which starts fastest)
- `dist/ThockFlow.exe` (single-file portable executable; slower to start because it unpacks itself to a temp folder on every launch)

To create the Windows installer, install **[Inno Setup 6](https://jrsoftware.org/isinfo.php)** (for example `winget install JRSoftware.InnoSetup`) and compile the script after building:
```powershell
& "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe" installer\ThockFlow.iss
```
This writes `dist/ThockFlow-Setup-<version>.exe`, a single file you can share. Before sharing a new build, update the version in all four places so they match: `MyAppVersion` in `installer/ThockFlow.iss`, `APP_VERSION` in `app/main.py`, the About title in `ui/index.html`, and `version_info.txt` (the EXE's file properties).

### Cloud Build (GitHub Actions)
On every push to `main`, `.github/workflows/build-exe.yml` runs the asset verifier and unit tests, then builds the one-file EXE and the portable folder as downloadable workflow artifacts. (The installer is built locally with Inno Setup as above.)

## SmartScreen & Antivirus Notes
Because ThockFlow installs a global `WH_KEYBOARD_LL` hook to play keystroke sounds system-wide and unsigned `.exe` builds lack an Authenticode signature, Windows SmartScreen or some antivirus heuristics may show a warning on first launch.
- **To verify**: inspect the source code in `app/` or build locally with `build_exe.bat`.
- **To code-sign for distribution**: obtain an Authenticode / EV code-signing certificate and run:
  ```powershell
  signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 dist\ThockFlow-Portable\ThockFlow.exe
  ```
  Sign the app EXE *before* compiling the installer, then sign `dist\ThockFlow-Setup-<version>.exe` the same way.

## Troubleshooting & FAQ
- **No WebView2 Runtime**: Windows 11 includes WebView2; on Windows 10, install the [Microsoft Edge WebView2 Evergreen Bootstrapper](https://developer.microsoft.com/en-us/microsoft-edge/webview2/). The installer warns you if it is missing.
- **WPM pill not where you expect**: Right-click it to snap it back beside the taskbar. If the saved spot is no longer on a connected monitor, it returns to the taskbar automatically.
- **Window opened off-screen**: ThockFlow ignores a saved window position that is no longer on a connected monitor and opens centered instead.
- **Where things are stored**: settings in `%APPDATA%\ThockFlow\config.json`, typing stats in `%APPDATA%\ThockFlow\stats.json`, rotating logs (without keystroke data) in `%APPDATA%\ThockFlow\logs\thockflow.log`.
- **Audio device switched**: ThockFlow automatically detects default output changes (plugging/unplugging headphones) and reinitializes the audio mixer.
