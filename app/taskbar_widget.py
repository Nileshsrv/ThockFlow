"""Native Win32 UpdateLayeredWindow WPM Pill — zero WebView2 overhead, true per-pixel alpha, zero GUI thread deadlock."""

import functools
import sys
import threading
from typing import Callable, Optional

from PIL import Image, ImageChops, ImageDraw, ImageFont


def premultiply_to_bgra(img: Image.Image) -> bytes:
    """RGBA -> premultiplied BGRA bytes for UpdateLayeredWindow (AC_SRC_ALPHA).

    ImageChops.multiply computes (c * a) // 255 in C, byte-identical to the previous
    per-pixel Python loop (which also left a == 255 pixels unchanged, as c*255//255 == c).
    """
    r, g, b, a = img.split()
    return Image.merge(
        "RGBA",
        (ImageChops.multiply(b, a), ImageChops.multiply(g, a), ImageChops.multiply(r, a), a),
    ).tobytes()


def get_taskbar_dock_rect_px(width_dip: int = 248, height_dip: int = 56, margin: int = 12) -> tuple[int, int, int, int, float]:
    """Return physical (x_px, y_px, w_px, h_px, scale) on the monitor hosting the Windows taskbar."""
    if sys.platform != "win32":
        return (1000, 700, width_dip, height_dip, 1.0)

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
    ABE_LEFT, ABE_TOP, ABE_RIGHT = 0, 1, 2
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
        rect = wintypes.RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
        return (max(0, rect.right - width_dip - margin), max(0, rect.bottom - height_dip - margin), width_dip, height_dip, 1.0)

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
        x_px, y_px = work.right - w_px - m_px, work.top + m_px
    elif edge == ABE_LEFT:
        x_px, y_px = work.left + m_px, work.bottom - h_px - m_px
    else:
        x_px, y_px = work.right - w_px - m_px, work.bottom - h_px - m_px

    return (max(0, x_px), max(0, y_px), w_px, h_px, scale)


def rect_mostly_on_a_monitor(x: int, y: int, w: int, h: int) -> bool:
    """True if at least half of the rect lies on one connected monitor (taskbar area included).

    Uses the full monitor rect (not the work area) so the pill may sit on top of the taskbar.
    """
    if sys.platform != "win32":
        return True
    if w <= 0 or h <= 0:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.DWORD),
                ("rcMonitor", wintypes.RECT),
                ("rcWork", wintypes.RECT),
                ("dwFlags", wintypes.DWORD),
            ]

        user32 = ctypes.windll.user32
        user32.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
        user32.MonitorFromRect.restype = wintypes.HANDLE
        user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL

        rect = wintypes.RECT(x, y, x + w, y + h)
        hmon = user32.MonitorFromRect(ctypes.byref(rect), 0)  # MONITOR_DEFAULTTONULL
        if not hmon:
            return False
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return False
        m = mi.rcMonitor
        ix = min(x + w, m.right) - max(x, m.left)
        iy = min(y + h, m.bottom) - max(y, m.top)
        return ix > 0 and iy > 0 and (ix * iy) * 2 >= (w * h)
    except Exception:
        return True


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    s = (hex_color or "#8b5cf6").lstrip("#")
    if len(s) != 6:
        return (139, 92, 246)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (139, 92, 246)


@functools.lru_cache(maxsize=32)
def _load_font(size_px: int, bold: bool = False):
    """Cached: the pill repaints several times a second while typing; fonts were re-read from disk every paint."""
    candidates = (
        ["C:\\Windows\\Fonts\\seguisb.ttf", "C:\\Windows\\Fonts\\segoeuib.ttf", "C:\\Windows\\Fonts\\arialbd.ttf"]
        if bold
        else ["C:\\Windows\\Fonts\\segoeui.ttf", "C:\\Windows\\Fonts\\arial.ttf"]
    )
    for path in candidates:
        try:
            return ImageFont.truetype(path, size_px)
        except Exception:
            continue
    return ImageFont.load_default()


def render_pill_rgba(
    w_px: int,
    h_px: int,
    scale: float,
    wpm: int,
    cpm: int,
    switch_name: str,
    muted: bool,
    accent: str,
    alpha_mul: float = 1.0,
) -> Image.Image:
    """Render a crisp, rounded, per-pixel alpha glassmorphic WPM pill."""
    img = Image.new("RGBA", (w_px, h_px), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    r_px = max(8, int(13 * scale))
    ar, ag, ab = _hex_to_rgb(accent)
    bg_alpha = int(228 * alpha_mul)
    border_alpha = int(52 * alpha_mul)

    # Rounded dark glass card
    draw.rounded_rectangle(
        [0, 0, w_px - 1, h_px - 1],
        radius=r_px,
        fill=(14, 17, 25, bg_alpha),
        outline=(255, 255, 255, border_alpha),
        width=max(1, int(scale)),
    )
    # Subtle top accent bar inside pill
    draw.rounded_rectangle(
        [int(12 * scale), 1, int(52 * scale), max(2, int(2.5 * scale))],
        radius=2,
        fill=(ar, ag, ab, int(210 * alpha_mul)),
    )

    f_wpm = _load_font(int(21 * scale), bold=True)
    f_unit = _load_font(int(9.5 * scale), bold=True)
    f_sw = _load_font(int(11 * scale), bold=True)
    f_cpm = _load_font(int(10 * scale), bold=False)

    pad_x = int(12 * scale)
    # WPM number + unit
    wpm_str = str(wpm)
    draw.text((pad_x, int(13 * scale)), wpm_str, font=f_wpm, fill=(248, 250, 252, int(255 * alpha_mul)))
    wpm_bbox = draw.textbbox((pad_x, int(13 * scale)), wpm_str, font=f_wpm)
    draw.text((wpm_bbox[2] + int(4 * scale), int(23 * scale)), "WPM", font=f_unit, fill=(186, 198, 214, int(185 * alpha_mul)))

    # Right column (leave room for close '×' button on far right)
    close_zone = int(26 * scale)
    right_x = w_px - close_zone - int(4 * scale)

    # Truncate switch name cleanly to fit available width
    max_sw_w = max(40, right_x - (wpm_bbox[2] + int(34 * scale)))
    sw_text = switch_name or "ThockFlow"
    while len(sw_text) > 4 and draw.textlength(sw_text, font=f_sw) > max_sw_w:
        sw_text = sw_text[:-2] + "…"
    sw_w = draw.textlength(sw_text, font=f_sw)
    draw.text((right_x - sw_w, int(12 * scale)), sw_text, font=f_sw, fill=(226, 232, 240, int(245 * alpha_mul)))

    # Status dot + CPM
    cpm_text = f"{cpm} CPM"
    cpm_w = draw.textlength(cpm_text, font=f_cpm)
    dot_r = max(2, int(3 * scale))
    dot_cx = int(right_x - cpm_w - int(8 * scale))
    dot_cy = int(35 * scale)
    dot_col = (239, 68, 68, int(255 * alpha_mul)) if muted else (ar, ag, ab, int(255 * alpha_mul))
    draw.ellipse([dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r], fill=dot_col)
    draw.text((right_x - cpm_w, int(29 * scale)), cpm_text, font=f_cpm, fill=(165, 178, 196, int(205 * alpha_mul)))

    # Subtle '×' hide button on far right
    cx = w_px - int(14 * scale)
    cy = h_px // 2
    d = int(3.5 * scale)
    draw.line([(cx - d, cy - d), (cx + d, cy + d)], fill=(180, 192, 210, int(160 * alpha_mul)), width=max(1, int(1.3 * scale)))
    draw.line([(cx - d, cy + d), (cx + d, cy - d)], fill=(180, 192, 210, int(160 * alpha_mul)), width=max(1, int(1.3 * scale)))

    return img


class TaskbarWpmWidget:
    """Self-contained Win32 layered-window WPM pill on its own thread (never blocks WebView2)."""

    WM_USER_UPDATE = 0x0401
    WM_USER_VISIBILITY = 0x0402
    WM_USER_REDOCK = 0x0403
    WM_USER_RESETPOS = 0x0404

    def __init__(
        self,
        on_user_close: Optional[Callable[[], None]] = None,
        on_user_move: Optional[Callable[[Optional[tuple[int, int]]], None]] = None,
        initial_pos: Optional[dict] = None,
    ):
        self.on_user_close = on_user_close
        # Called with (x, y) physical px after the user drags the pill, or None after a reset to the dock
        self.on_user_move = on_user_move
        self._custom_pos: Optional[tuple[int, int]] = None
        if isinstance(initial_pos, dict) and "x" in initial_pos and "y" in initial_pos:
            try:
                self._custom_pos = (int(initial_pos["x"]), int(initial_pos["y"]))
            except (TypeError, ValueError):
                self._custom_pos = None
        self.visible = False
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._hwnd: Optional[int] = None
        self._running = False
        self._state_lock = threading.Lock()
        self._latest = {
            "wpm": 0, "cpm": 0, "switch_name": "Boba U4T",
            "muted": False, "accent": "#8b5cf6", "alpha": 1.0,
        }

    def start(self, initial_visible: bool) -> None:
        self.visible = bool(initial_visible)
        if sys.platform != "win32" or self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._run_loop, name="WpmPillWin32", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if sys.platform == "win32" and self._thread_id:
            try:
                import ctypes
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)
            except Exception:
                pass

    def set_visible(self, show: bool) -> None:
        self.visible = bool(show)
        if sys.platform == "win32" and self._hwnd:
            import ctypes
            ctypes.windll.user32.PostMessageW(self._hwnd, self.WM_USER_VISIBILITY, 1 if self.visible else 0, 0)

    def redock(self) -> None:
        if sys.platform == "win32" and self._hwnd and self.visible:
            import ctypes
            ctypes.windll.user32.PostMessageW(self._hwnd, self.WM_USER_REDOCK, 0, 0)

    def reset_position(self) -> None:
        """Forget the user-dragged position and snap back next to the taskbar."""
        if sys.platform == "win32" and self._hwnd:
            import ctypes
            ctypes.windll.user32.PostMessageW(self._hwnd, self.WM_USER_RESETPOS, 0, 0)
        else:
            self._custom_pos = None

    def push_update(self, wpm: int, cpm: int, switch_name: str, muted: bool, accent: str, idle_sec: float, idle_fade_sec: int) -> None:
        if not self.visible:
            return
        alpha = 0.28 if (idle_fade_sec > 0 and idle_sec >= idle_fade_sec) else 1.0
        with self._state_lock:
            new_state = {
                "wpm": wpm, "cpm": cpm, "switch_name": switch_name,
                "muted": muted, "accent": accent, "alpha": alpha,
            }
            if new_state == self._latest:
                return
            self._latest = new_state
        if sys.platform == "win32" and self._hwnd:
            import ctypes
            ctypes.windll.user32.PostMessageW(self._hwnd, self.WM_USER_UPDATE, 0, 0)

    def _run_loop(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        kernel32 = ctypes.windll.kernel32

        LRESULT = ctypes.c_ssize_t
        WPARAM = ctypes.c_size_t
        LPARAM = ctypes.c_ssize_t

        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.UINT),
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HICON),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
                ("hIconSm", wintypes.HICON),
            ]

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class BLENDFUNCTION(ctypes.Structure):
            _fields_ = [
                ("BlendOp", ctypes.c_ubyte),
                ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte),
                ("AlphaFormat", ctypes.c_ubyte),
            ]

        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
        user32.RegisterClassExW.restype = wintypes.ATOM
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SetWindowPos.restype = wintypes.BOOL
        user32.UpdateLayeredWindow.argtypes = [
            wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT), ctypes.POINTER(wintypes.SIZE),
            wintypes.HDC, ctypes.POINTER(wintypes.POINT), wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
        ]
        user32.UpdateLayeredWindow.restype = wintypes.BOOL
        user32.GetDC.argtypes = [wintypes.HWND]
        user32.GetDC.restype = wintypes.HDC
        user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        user32.ReleaseDC.restype = ctypes.c_int
        gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi32.CreateCompatibleDC.restype = wintypes.HDC
        gdi32.DeleteDC.argtypes = [wintypes.HDC]
        gdi32.DeleteDC.restype = wintypes.BOOL
        gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(BITMAPINFOHEADER), wintypes.UINT, ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
        gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi32.SelectObject.restype = wintypes.HGDIOBJ
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        gdi32.DeleteObject.restype = wintypes.BOOL

        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL

        def _target_rect() -> tuple[int, int, int, int, float]:
            """Dock rect next to the taskbar, or the user's dragged spot if it is still on a monitor."""
            dx, dy, dw, dh, ds = get_taskbar_dock_rect_px()
            if self._custom_pos is not None:
                cx, cy = self._custom_pos
                if rect_mostly_on_a_monitor(cx, cy, dw, dh):
                    return (cx, cy, dw, dh, ds)
                # Monitor unplugged / resolution changed: fall back to the dock and forget the spot
                self._custom_pos = None
                _notify_move(None)
            return (dx, dy, dw, dh, ds)

        def _notify_move(pos: Optional[tuple[int, int]]) -> None:
            if self.on_user_move:
                threading.Thread(target=self.on_user_move, args=(pos,), daemon=True).start()

        x_px, y_px, w_px, h_px, scale = _target_rect()

        def _paint(hwnd: int, move: bool = False) -> None:
            """Repaint the pill. Only moves the window when `move` is set.

            Content repaints (every WPM change) must pass a NULL destination point so
            UpdateLayeredWindow keeps the window where it is. Passing the dock point on
            every repaint is what snapped a dragged pill back as soon as you typed.
            """
            nonlocal x_px, y_px, w_px, h_px, scale
            with self._state_lock:
                st = dict(self._latest)
            img = render_pill_rgba(
                w_px, h_px, scale,
                st["wpm"], st["cpm"], st["switch_name"], st["muted"], st["accent"], st["alpha"],
            )
            buf = premultiply_to_bgra(img)

            hdc_screen = user32.GetDC(None)
            hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth = w_px
            bmi.biHeight = -h_px
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            bits = ctypes.c_void_p()
            hbmp = gdi32.CreateDIBSection(hdc_mem, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
            if hbmp and bits.value:
                ctypes.memmove(bits.value, buf, len(buf))
                old = gdi32.SelectObject(hdc_mem, hbmp)
                pt_dst = wintypes.POINT(x_px, y_px)
                sz = wintypes.SIZE(w_px, h_px)
                pt_src = wintypes.POINT(0, 0)
                blend = BLENDFUNCTION(0, 0, 255, 1)
                user32.UpdateLayeredWindow(
                    hwnd, hdc_screen, ctypes.byref(pt_dst) if move else None, ctypes.byref(sz),
                    hdc_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), 2,
                )
                gdi32.SelectObject(hdc_mem, old)
                gdi32.DeleteObject(hbmp)
            gdi32.DeleteDC(hdc_mem)
            user32.ReleaseDC(None, hdc_screen)

        WM_LBUTTONDOWN = 0x0201
        WM_RBUTTONUP = 0x0205
        WM_NCLBUTTONDOWN = 0x00A1
        HTCAPTION = 2
        SW_HIDE = 0
        SW_SHOWNOACTIVATE = 4

        def _snap_to_dock(hwnd) -> None:
            nonlocal x_px, y_px, w_px, h_px, scale
            had_custom = self._custom_pos is not None
            self._custom_pos = None
            x_px, y_px, w_px, h_px, scale = get_taskbar_dock_rect_px()
            _paint(hwnd, move=True)
            if had_custom:
                _notify_move(None)

        def wnd_proc(hwnd, msg, wparam, lparam):
            nonlocal x_px, y_px, w_px, h_px, scale
            if msg == self.WM_USER_UPDATE:
                _paint(hwnd)  # content only: never moves the window
                return 0
            if msg == self.WM_USER_VISIBILITY:
                if wparam:
                    x_px, y_px, w_px, h_px, scale = _target_rect()
                    _paint(hwnd, move=True)
                    user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                else:
                    user32.ShowWindow(hwnd, SW_HIDE)
                return 0
            if msg == self.WM_USER_REDOCK:
                # Taskbar moved, DPI changed, or monitor layout changed
                nx, ny, nw, nh, ns = _target_rect()
                if (nx, ny, nw, nh) != (x_px, y_px, w_px, h_px):
                    x_px, y_px, w_px, h_px, scale = nx, ny, nw, nh, ns
                    _paint(hwnd, move=True)
                return 0
            if msg == self.WM_USER_RESETPOS or msg == WM_RBUTTONUP:
                # Right-click the pill (or tray menu) to snap it back next to the taskbar
                _snap_to_dock(hwnd)
                return 0
            if msg == WM_LBUTTONDOWN:
                click_x = lparam & 0xFFFF
                if click_x >= w_px - int(26 * scale):
                    self.visible = False
                    user32.ShowWindow(hwnd, SW_HIDE)
                    if self.on_user_close:
                        threading.Thread(target=self.on_user_close, daemon=True).start()
                    return 0
                user32.ReleaseCapture()
                # Runs the system move loop and returns when the mouse is released
                user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0)
                rc = wintypes.RECT()
                if user32.GetWindowRect(hwnd, ctypes.byref(rc)) and (rc.left, rc.top) != (x_px, y_px):
                    x_px, y_px = rc.left, rc.top
                    self._custom_pos = (x_px, y_px)
                    _notify_move(self._custom_pos)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wnd_proc_ref = WNDPROC(wnd_proc)
        self._thread_id = kernel32.GetCurrentThreadId()
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = "ThockFlowWpmPillClass"

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wnd_proc_ref
        wc.hInstance = hinst
        wc.lpszClassName = cls_name
        user32.RegisterClassExW(ctypes.byref(wc))

        WS_EX_LAYERED = 0x00080000
        WS_EX_TOPMOST = 0x00000008
        WS_EX_TOOLWINDOW = 0x00000080
        WS_EX_NOACTIVATE = 0x08000000
        WS_POPUP = 0x80000000

        self._hwnd = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
            cls_name,
            "ThockFlow WPM Pill",
            WS_POPUP,
            x_px, y_px, w_px, h_px,
            None, None, hinst, None,
        )

        if self._hwnd:
            _paint(self._hwnd, move=True)
            if self.visible:
                user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)

        msg = wintypes.MSG()
        while self._running and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._hwnd:
            user32.DestroyWindow(self._hwnd)
            self._hwnd = None
