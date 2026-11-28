"""DPI-aware, edge-aware Windows taskbar side-panel live WPM pill."""

import json
import os
import sys
from typing import Optional


def get_taskbar_dock_position(width_dip: int = 220, height_dip: int = 60, margin: int = 10) -> tuple[int, int]:
    """
    Compute logical DIP (x, y) on the monitor hosting the Windows taskbar,
    handling bottom/top/left/right taskbar edges, auto-hide, and per-monitor DPI scaling.
    """
    if sys.platform != "win32":
        return (1000, 700)

    import ctypes
    from ctypes import wintypes

    shell32 = ctypes.windll.shell32
    user32 = ctypes.windll.user32
    shcore = ctypes.windll.shcore

    class APPBARDATA(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uCallbackMessage", wintypes.UINT),
            ("uEdge", wintypes.UINT),
            ("rc", wintypes.RECT),
            ("lParam", ctypes.c_ssize_t),
        ]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    ABM_GETTASKBARPOS = 0x00000005
    ABE_LEFT, ABE_TOP, ABE_RIGHT, ABE_BOTTOM = 0, 1, 2, 3
    MONITOR_DEFAULTTOPRIMARY = 1

    abd = APPBARDATA()
    abd.cbSize = ctypes.sizeof(APPBARDATA)
    shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(APPBARDATA)]
    shell32.SHAppBarMessage.restype = ctypes.c_size_t

    user32.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
    user32.MonitorFromRect.restype = wintypes.HANDLE
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL

    ok = shell32.SHAppBarMessage(ABM_GETTASKBARPOS, ctypes.byref(abd))
    if not ok:
        # Fallback to primary work area
        rect = wintypes.RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
        return (max(0, rect.right - width_dip - margin), max(0, rect.bottom - height_dip - margin))

    hmon = user32.MonitorFromRect(ctypes.byref(abd.rc), MONITOR_DEFAULTTOPRIMARY)
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    user32.GetMonitorInfoW(hmon, ctypes.byref(mi))

    dpi_x = wintypes.UINT(96)
    dpi_y = wintypes.UINT(96)
    try:
        shcore.GetDpiForMonitor.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.POINTER(wintypes.UINT), ctypes.POINTER(wintypes.UINT)]
        shcore.GetDpiForMonitor.restype = ctypes.c_long
        shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y))
    except Exception:
        pass

    scale = max(1.0, dpi_x.value / 96.0)
    w_px = int(width_dip * scale)
    h_px = int(height_dip * scale)
    m_px = int(margin * scale)

    work = mi.rcWork
    edge = abd.uEdge

    if edge == ABE_TOP:
        x_px = work.right - w_px - m_px
        y_px = work.top + m_px
    elif edge == ABE_LEFT:
        x_px = work.left + m_px
        y_px = work.bottom - h_px - m_px
    elif edge == ABE_RIGHT:
        x_px = work.right - w_px - m_px
        y_px = work.bottom - h_px - m_px
    else:  # ABE_BOTTOM (default)
        x_px = work.right - w_px - m_px
        y_px = work.bottom - h_px - m_px

    # pywebview expects logical DIPs when Per-Monitor DPI aware or scales consistently
    return (max(0, int(x_px / scale)), max(0, int(y_px / scale)))


def apply_widget_window_styles(title: str) -> None:
    """Apply WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE + Win11 rounded corners (64-bit safe)."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND

    hwnd = user32.FindWindowW(None, title)
    if not hwnd:
        return

    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_TOPMOST = 0x00000008
    WS_EX_NOACTIVATE = 0x08000000

    # Use GetWindowLongPtrW / SetWindowLongPtrW on 64-bit Windows
    get_ptr = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    set_ptr = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    get_ptr.argtypes = [wintypes.HWND, ctypes.c_int]
    get_ptr.restype = ctypes.c_ssize_t
    set_ptr.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    set_ptr.restype = ctypes.c_ssize_t

    ex_style = get_ptr(hwnd, GWL_EXSTYLE)
    set_ptr(hwnd, GWL_EXSTYLE, ex_style | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE)

    try:
        dwmapi = ctypes.windll.dwmapi
        DWMWA_WINDOW_CORNER_PREFERENCE = 33
        corner = ctypes.c_int(2)
        dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner), ctypes.sizeof(corner))
    except Exception:
        pass


class TaskbarWpmWidget:
    """Manages the toggleable, non-focus-stealing live WPM taskbar side-panel pill."""

    TITLE = "ThockFlow WPM Pill"

    def __init__(self, ui_dir: str):
        self.ui_dir = ui_dir
        self.window = None
        self.visible = False
        self._custom_pos: Optional[dict] = None
        self._last_dock_check = 0.0

    def create(self, webview_mod, initial_visible: bool, custom_pos: Optional[dict] = None):
        self._custom_pos = custom_pos
        if custom_pos and "x" in custom_pos and "y" in custom_pos:
            x, y = int(custom_pos["x"]), int(custom_pos["y"])
        else:
            x, y = get_taskbar_dock_position(220, 60)

        url = os.path.join(self.ui_dir, "widget.html")
        self.window = webview_mod.create_window(
            self.TITLE,
            url=url,
            width=220,
            height=60,
            x=x,
            y=y,
            frameless=True,
            on_top=True,
            resizable=False,
            transparent=True,
            easy_drag=True,
            hidden=not initial_visible,
            focus=False,
        )
        self.visible = initial_visible
        return self.window

    def on_shown(self) -> None:
        apply_widget_window_styles(self.TITLE)

    def redock(self) -> None:
        if not self.window or self._custom_pos:
            return
        x, y = get_taskbar_dock_position(220, 60)
        try:
            self.window.move(x, y)
        except Exception:
            pass

    def set_visible(self, show: bool) -> None:
        if not self.window:
            return
        self.visible = bool(show)
        if self.visible:
            if not self._custom_pos:
                x, y = get_taskbar_dock_position(220, 60)
                try:
                    self.window.move(x, y)
                except Exception:
                    pass
            try:
                self.window.show()
                apply_widget_window_styles(self.TITLE)
            except Exception:
                pass
        else:
            try:
                self.window.hide()
            except Exception:
                pass

    def push_update(self, wpm: int, cpm: int, switch_name: str, muted: bool, accent: str, idle_sec: float, idle_fade_sec: int) -> None:
        if not self.window or not self.visible:
            return
        faded = idle_fade_sec > 0 and idle_sec >= idle_fade_sec
        try:
            payload = json.dumps({
                "wpm": wpm,
                "cpm": cpm,
                "switchName": switch_name,
                "muted": muted,
                "accent": accent,
                "faded": faded,
            })
            self.window.evaluate_js(f"window.updateWpmWidget && window.updateWpmWidget({payload});")
        except Exception:
            pass
