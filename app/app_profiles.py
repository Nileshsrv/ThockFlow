"""Foreground application detector (UWP/elevated-safe) and ordered per-app profile resolver."""

import fnmatch
import os
import re
import sys
import threading
from typing import Any, Callable, Optional


def _query_process_path(pid: int) -> str:
    if sys.platform != "win32" or not pid:
        return ""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not hproc:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
            return buf.value or ""
    finally:
        kernel32.CloseHandle(hproc)
    return ""


def get_foreground_app_info() -> tuple[str, str, str]:
    """Return (exe_name_lower, full_exe_path, window_title). Handles UWP ApplicationFrameHost & elevated apps."""
    if sys.platform != "win32":
        return ("desktop", "", "ThockFlow Preview")

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return ("", "", "")

    length = user32.GetWindowTextLengthW(hwnd)
    title_buf = ctypes.create_unicode_buffer(max(1, length + 1))
    user32.GetWindowTextW(hwnd, title_buf, length + 1)
    title = title_buf.value or ""

    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    full_path = _query_process_path(int(pid.value))
    exe_name = os.path.basename(full_path).lower() if full_path else ""

    # UWP apps are hosted inside ApplicationFrameHost.exe; resolve the real child window process
    if exe_name == "applicationframehost.exe":
        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumChildWindows.argtypes = [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM]
        user32.EnumChildWindows.restype = wintypes.BOOL
        resolved: list[str] = []

        def _enum_cb(child_hwnd, _lparam):
            cpid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(child_hwnd, ctypes.byref(cpid))
            if cpid.value and cpid.value != pid.value:
                cpath = _query_process_path(int(cpid.value))
                if cpath and os.path.basename(cpath).lower() != "applicationframehost.exe":
                    resolved.append(cpath)
                    return False
            return True

        cb = WNDENUMPROC(_enum_cb)
        user32.EnumChildWindows(hwnd, cb, 0)
        if resolved:
            full_path = resolved[0]
            exe_name = os.path.basename(full_path).lower()

    return (exe_name, full_path, title)


def list_running_apps() -> list[dict[str, str]]:
    """Return deduplicated list of visible windowed apps for the UI's Add Rule picker."""
    if sys.platform != "win32":
        return [
            {"exe": "code.exe", "title": "Visual Studio Code"},
            {"exe": "zoom.exe", "title": "Zoom Workplace"},
            {"exe": "chrome.exe", "title": "Google Chrome"},
        ]

    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    seen: dict[str, str] = {}

    def _cb(hwnd, _lp):
        if not user32.IsWindowVisible(hwnd):
            return True
        ln = user32.GetWindowTextLengthW(hwnd)
        if ln <= 0:
            return True
        buf = ctypes.create_unicode_buffer(ln + 1)
        user32.GetWindowTextW(hwnd, buf, ln + 1)
        title = buf.value.strip()
        if not title:
            return True
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        path = _query_process_path(int(pid.value))
        exe = os.path.basename(path).lower() if path else ""
        if exe and exe not in seen and exe not in ("thockflow.exe", "explorer.exe"):
            seen[exe] = title[:60]
        return True

    cb = WNDENUMPROC(_cb)
    user32.EnumWindows(cb, 0)
    return [{"exe": k, "title": v} for k, v in sorted(seen.items())]


def resolve_switch_for_app(
    exe_name: str,
    window_title: str,
    app_rules: list[dict[str, Any]],
    default_switch: str,
    per_app_enabled: bool,
    exe_path: str = "",
) -> tuple[str, Optional[str], Optional[str]]:
    """
    Evaluate rules in order (first enabled match wins).
    Returns (resolved_switch_id, matched_rule_label, matched_rule_id).
    """
    if not per_app_enabled:
        return (default_switch, None, None)

    exe_low = (exe_name or "").strip().lower()
    path_low = (exe_path or "").strip().lower()
    title_str = (window_title or "").strip()
    title_low = title_str.lower()

    for rule in app_rules:
        if not rule.get("enabled", True):
            continue
        match_expr = (rule.get("match") or "").strip()
        if not match_expr:
            continue

        mtype = rule.get("match_type") or "exe"
        # Support legacy "title:..." format gracefully
        if match_expr.lower().startswith("title:") and mtype == "exe":
            mtype = "title_contains"
            match_expr = match_expr[6:].strip()

        matched = False
        if mtype == "exe":
            needle = match_expr.lower()
            matched = (exe_low == needle) or (len(needle) >= 3 and needle in exe_low)
        elif mtype == "path_glob":
            matched = bool(path_low and fnmatch.fnmatch(path_low, match_expr.lower()))
        elif mtype == "title_contains":
            matched = match_expr.lower() in title_low
        elif mtype == "title_regex":
            try:
                matched = bool(re.search(match_expr, title_str, re.IGNORECASE))
            except re.error:
                matched = False

        if matched:
            return (
                rule.get("switch_id") or default_switch,
                rule.get("label") or match_expr,
                rule.get("id"),
            )

    return (default_switch, None, None)


class ForegroundWatcher:
    """Event-driven foreground window watcher via SetWinEventHook (EVENT_SYSTEM_FOREGROUND)."""

    def __init__(self, on_change: Callable[[str, str, str], None]):
        self.on_change = on_change
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._running = False

    def start(self) -> None:
        if sys.platform != "win32" or self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="ForegroundWatcher", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        if sys.platform == "win32" and self._thread_id:
            try:
                import ctypes
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)
            except Exception:
                pass

    def _loop(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        HWINEVENTHOOK = ctypes.c_void_p
        WINEVENTPROC = ctypes.WINFUNCTYPE(
            None, HWINEVENTHOOK, wintypes.DWORD, wintypes.HWND, wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD
        )
        user32.SetWinEventHook.argtypes = [
            wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, WINEVENTPROC, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD
        ]
        user32.SetWinEventHook.restype = HWINEVENTHOOK
        user32.UnhookWinEvent.argtypes = [HWINEVENTHOOK]
        user32.UnhookWinEvent.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = wintypes.BOOL

        EVENT_SYSTEM_FOREGROUND = 0x0003
        WINEVENT_OUTOFCONTEXT = 0x0000

        def _win_event_cb(_hook, _event, _hwnd, _id_obj, _id_child, _thread, _time):
            exe, path, title = get_foreground_app_info()
            self.on_change(exe, path, title)

        self._cb_ref = WINEVENTPROC(_win_event_cb)
        self._thread_id = kernel32.GetCurrentThreadId()
        hook = user32.SetWinEventHook(
            EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None, self._cb_ref, 0, 0, WINEVENT_OUTOFCONTEXT
        )

        # Emit initial state immediately
        exe, path, title = get_foreground_app_info()
        self.on_change(exe, path, title)

        msg = wintypes.MSG()
        while self._running and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if hook:
            user32.UnhookWinEvent(hook)
