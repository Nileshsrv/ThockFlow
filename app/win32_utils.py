"""64-bit safe Win32 utilities: DPI awareness, DWM Mica/Acrylic, single-instance mutex, autostart, lock detection, and global hotkey."""

import ctypes
import os
import sys
import threading
from typing import Callable, Optional


def enable_per_monitor_dpi() -> None:
    """Enable Per-Monitor V2 DPI awareness before creating any window."""
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = ctypes.c_int
        if user32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2):
            return
    except Exception:
        pass
    try:
        shcore = ctypes.windll.shcore
        shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        pass


def acquire_single_instance_mutex(name: str = "Local\\ThockFlowSingleInstanceMutex") -> tuple[bool, Optional[int]]:
    """Returns (is_primary, mutex_handle). If False, another instance is already running."""
    if sys.platform != "win32":
        return (True, None)
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.GetLastError.argtypes = []
    kernel32.GetLastError.restype = wintypes.DWORD

    handle = kernel32.CreateMutexW(None, False, name)
    ERROR_ALREADY_EXISTS = 183
    if kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        return (False, handle)
    return (True, handle)


def focus_existing_window(title: str = "ThockFlow") -> None:
    if sys.platform != "win32":
        return
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL

    hwnd = user32.FindWindowW(None, title)
    if hwnd:
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        user32.SetForegroundWindow(hwnd)


def is_session_locked() -> bool:
    """Detect whether the Windows desktop session is locked (Win+L / UAC)."""
    if sys.platform != "win32":
        return False
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.OpenInputDesktop.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    user32.OpenInputDesktop.restype = wintypes.HANDLE
    user32.CloseDesktop.argtypes = [wintypes.HANDLE]
    user32.CloseDesktop.restype = wintypes.BOOL

    DESKTOP_READOBJECTS = 0x0001
    hdesk = user32.OpenInputDesktop(0, False, DESKTOP_READOBJECTS)
    if not hdesk:
        return True
    user32.CloseDesktop(hdesk)
    return False


def is_rect_visible_on_any_monitor(x: int, y: int, w: int, h: int, min_visible: int = 80) -> bool:
    """True if the window's title-bar region (top strip) overlaps a connected monitor enough to grab it."""
    if sys.platform != "win32":
        return True
    if w <= 0 or h <= 0:
        return False
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
        user32.MonitorFromRect.restype = wintypes.HANDLE

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL

        # Only the top 40px matter: that's where the user can grab and drag the window
        title_bar = wintypes.RECT(x, y, x + w, y + 40)
        MONITOR_DEFAULTTONULL = 0
        hmon = user32.MonitorFromRect(ctypes.byref(title_bar), MONITOR_DEFAULTTONULL)
        if not hmon:
            return False
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return False
        work = mi.rcWork
        overlap_w = min(x + w, work.right) - max(x, work.left)
        # Small negative tolerance: maximized/snapped windows report y around -8
        return overlap_w >= min_visible and (work.top - 16) <= y < (work.bottom - 20)
    except Exception:
        return True


def is_high_contrast_or_transparency_disabled() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            val, _ = winreg.QueryValueEx(k, "EnableTransparency")
            if int(val) == 0:
                return True
    except Exception:
        pass
    return False


def apply_dwm_glass(title: str) -> bool:
    """
    Apply Windows 11 DWM immersive dark mode, rounded corners, and Acrylic/Mica backdrop
    (DWMWA_SYSTEMBACKDROP_TYPE = 38). Gracefully falls back on Windows 10.
    """
    if sys.platform != "win32":
        return False
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi

    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    dwmapi.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]
    dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

    hwnd = user32.FindWindowW(None, title)
    if not hwnd:
        return False

    DWMWA_USE_IMMERSIVE_DARK_MODE = 20
    DWMWA_WINDOW_CORNER_PREFERENCE = 33
    DWMWA_SYSTEMBACKDROP_TYPE = 38

    dark = ctypes.c_int(1)
    dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark), ctypes.sizeof(dark))

    corner = ctypes.c_int(2)  # DWMWCP_ROUND
    dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner))

    if not is_high_contrast_or_transparency_disabled():
        # 3 = DWMSBT_TRANSIENTWINDOW (Acrylic), 2 = DWMSBT_MAINWINDOW (Mica)
        backdrop = ctypes.c_int(3)
        hr = dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, ctypes.byref(backdrop), ctypes.sizeof(backdrop))
        return hr == 0
    return False


def set_start_with_windows(enabled: bool) -> bool:
    """Add or remove ThockFlow from HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run."""
    if sys.platform != "win32":
        return False
    import winreg

    run_key = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, run_key, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                if getattr(sys, "frozen", False):
                    cmd = f'"{sys.executable}" --minimized'
                else:
                    main_py = os.path.abspath(os.path.join(os.path.dirname(__file__), "main.py"))
                    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
                    exe = pythonw if os.path.exists(pythonw) else sys.executable
                    cmd = f'"{exe}" "{main_py}" --minimized'
                winreg.SetValueEx(key, "ThockFlow", 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, "ThockFlow")
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


def is_start_with_windows_enabled() -> Optional[bool]:
    """Read the real autostart state (the installer may set it). None if it can't be read."""
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            winreg.QueryValueEx(key, "ThockFlow")
            return True
    except FileNotFoundError:
        return False
    except OSError:
        return None


def check_webview2_runtime() -> bool:
    """Verify Microsoft Edge WebView2 Runtime is installed on Windows."""
    if sys.platform != "win32":
        return True
    import winreg

    guids = [
        r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
        r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",
    ]
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for sub in guids:
            try:
                with winreg.OpenKey(root, sub) as k:
                    pv, _ = winreg.QueryValueEx(k, "pv")
                    if pv:
                        return True
            except OSError:
                continue
    return False


def get_default_audio_device_id() -> str:
    """Lightweight poll key for default audio output device name via winmm waveOutGetDevCapsW."""
    if sys.platform != "win32":
        return "linux-mock"
    try:
        winmm = ctypes.windll.winmm

        class WAVEOUTCAPSW(ctypes.Structure):
            _fields_ = [
                ("wMid", ctypes.c_ushort),
                ("wPid", ctypes.c_ushort),
                ("vDriverVersion", ctypes.c_uint),
                ("szPname", ctypes.c_wchar * 32),
                ("dwFormats", ctypes.c_uint),
                ("wChannels", ctypes.c_ushort),
                ("wReserved1", ctypes.c_ushort),
                ("dwSupport", ctypes.c_uint),
            ]

        caps = WAVEOUTCAPSW()
        winmm.waveOutGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(WAVEOUTCAPSW), ctypes.c_uint]
        winmm.waveOutGetDevCapsW.restype = ctypes.c_uint
        WAVE_MAPPER = ctypes.c_size_t(-1).value
        if winmm.waveOutGetDevCapsW(WAVE_MAPPER, ctypes.byref(caps), ctypes.sizeof(caps)) == 0:
            return caps.szPname
    except Exception:
        pass
    return ""


def parse_hotkey(hotkey_str: str) -> tuple[int, int]:
    """Parse 'Ctrl+Alt+T' into (MOD_*, vk_code). Returns (MOD_CONTROL|MOD_ALT, ord('T')) by default."""
    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004
    MOD_NOREPEAT = 0x4000

    parts = [p.strip().upper() for p in (hotkey_str or "Ctrl+Alt+T").split("+") if p.strip()]
    mods = MOD_NOREPEAT
    vk = ord("T")
    for p in parts:
        if p in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif p == "ALT":
            mods |= MOD_ALT
        elif p == "SHIFT":
            mods |= MOD_SHIFT
        elif len(p) == 1 and ("A" <= p <= "Z" or "0" <= p <= "9"):
            vk = ord(p)
        elif p.startswith("F") and p[1:].isdigit():
            fnum = int(p[1:])
            if 1 <= fnum <= 12:
                vk = 0x70 + (fnum - 1)
    return (mods, vk)


class GlobalHotkeyManager:
    """Registers a system-wide toggle hotkey on a dedicated Win32 message thread."""

    HOTKEY_ID = 1

    def __init__(self, on_trigger: Callable[[], None], logger=None):
        self.on_trigger = on_trigger
        self._logger = logger
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._hotkey_str = "Ctrl+Alt+T"
        self._running = False
        self.registration_ok = True

    def start(self, hotkey_str: str) -> None:
        self._hotkey_str = hotkey_str
        if sys.platform != "win32" or self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="GlobalHotkey", daemon=True)
        self._thread.start()

    def update_hotkey(self, hotkey_str: str) -> None:
        self.stop()
        self.start(hotkey_str)

    def stop(self) -> None:
        self._running = False
        if sys.platform == "win32" and self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)
        self._thread = None

    def _loop(self) -> None:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = wintypes.BOOL

        self._thread_id = kernel32.GetCurrentThreadId()
        mods, vk = parse_hotkey(self._hotkey_str)
        self.registration_ok = bool(user32.RegisterHotKey(None, self.HOTKEY_ID, mods, vk))
        if not self.registration_ok and self._logger:
            self._logger.warning("Could not register global hotkey %s (already in use)", self._hotkey_str)

        WM_HOTKEY = 0x0312
        msg = wintypes.MSG()
        while self._running and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam == self.HOTKEY_ID:
                try:
                    self.on_trigger()
                except Exception:
                    pass
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self.registration_ok:
            user32.UnregisterHotKey(None, self.HOTKEY_ID)
