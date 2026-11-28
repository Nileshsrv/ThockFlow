"""Non-blocking Windows WH_KEYBOARD_LL hook with queue-based worker and watchdog."""

import queue
import sys
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass(frozen=True, slots=True)
class KeyEvent:
    vk_code: int
    scan_code: int
    flags: int
    is_down: bool
    timestamp: float

    @property
    def is_extended(self) -> bool:
        return bool(self.flags & 0x01)  # LLKHF_EXTENDED


class GlobalKeyboardHook:
    """
    Captures global keystrokes via WH_KEYBOARD_LL without doing any audio or I/O
    work inside the hook callback (prevents Windows LowLevelHooksTimeout unhooking).
    """

    def __init__(self, on_key: Callable[[KeyEvent], None], logger=None):
        self.on_key = on_key
        self._logger = logger
        self._queue: queue.SimpleQueue[Optional[KeyEvent]] = queue.SimpleQueue()
        self._hook_thread: Optional[threading.Thread] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._watchdog_thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._hook_handle: Optional[int] = None
        self._running = False
        self._pressed: set[tuple[int, int, bool]] = set()
        self._last_hook_alive_ts: float = 0.0
        self._needs_reinstall = threading.Event()

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._worker_thread = threading.Thread(target=self._worker_loop, name="KeyWorker", daemon=True)
        self._worker_thread.start()

        if sys.platform == "win32":
            self._hook_thread = threading.Thread(target=self._hook_loop, name="LLKeyboardHook", daemon=True)
            self._hook_thread.start()
            self._watchdog_thread = threading.Thread(target=self._watchdog_loop, name="HookWatchdog", daemon=True)
            self._watchdog_thread.start()

    def stop(self) -> None:
        self._running = False
        self._post_quit()
        self._queue.put(None)

    def request_reinstall(self) -> None:
        self._needs_reinstall.set()
        self._post_quit()

    def _post_quit(self) -> None:
        if sys.platform == "win32" and self._thread_id:
            try:
                import ctypes
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)
            except Exception:
                pass

    def _worker_loop(self) -> None:
        while self._running:
            ev = self._queue.get()
            if ev is None:
                break
            key_id = (ev.vk_code, ev.scan_code, ev.is_extended)
            if ev.is_down:
                if key_id in self._pressed:
                    continue  # Ignore OS auto-repeat while key is held
                self._pressed.add(key_id)
            else:
                self._pressed.discard(key_id)

            try:
                self.on_key(ev)
            except Exception:
                if self._logger:
                    self._logger.exception("Error in key event handler")

    def _watchdog_loop(self) -> None:
        """Detects sleep/resume time jumps or dead hook thread and triggers reinstall."""
        last_tick = time.monotonic()
        while self._running:
            time.sleep(2.0)
            now = time.monotonic()
            # Time jump > 6s indicates sleep/hibernate resume; reinstall hook cleanly
            if (now - last_tick) > 6.0:
                if self._logger:
                    self._logger.info("Sleep/resume detected; reinstalling keyboard hook")
                self._pressed.clear()
                self.request_reinstall()
            last_tick = now

    def _hook_loop(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        LRESULT = ctypes.c_ssize_t
        HHOOK = ctypes.c_void_p
        WPARAM = ctypes.c_size_t
        LPARAM = ctypes.c_ssize_t
        ULONG_PTR = ctypes.c_size_t

        WH_KEYBOARD_LL = 13
        WM_KEYDOWN = 0x0100
        WM_KEYUP = 0x0101
        WM_SYSKEYDOWN = 0x0104
        WM_SYSKEYUP = 0x0105
        LLKHF_INJECTED = 0x00000010
        LLKHF_LOWER_IL_INJECTED = 0x00000002

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("vkCode", wintypes.DWORD),
                ("scanCode", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR),
            ]

        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)

        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = HHOOK
        user32.CallNextHookEx.argtypes = [HHOOK, ctypes.c_int, WPARAM, LPARAM]
        user32.CallNextHookEx.restype = LRESULT
        user32.UnhookWindowsHookEx.argtypes = [HHOOK]
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = wintypes.BOOL
        user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, WPARAM, LPARAM]
        user32.PostThreadMessageW.restype = wintypes.BOOL
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        while self._running:
            self._needs_reinstall.clear()

            def low_level_proc(nCode: int, wParam: int, lParam: int) -> int:
                if nCode >= 0:
                    kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    flags = int(kb.flags)
                    # Ignore software-injected keystrokes (AutoHotkey, remote desktop, etc.)
                    if not (flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED)):
                        if wParam in (WM_KEYDOWN, WM_SYSKEYDOWN):
                            self._queue.put(KeyEvent(int(kb.vkCode), int(kb.scanCode), flags, True, time.perf_counter()))
                        elif wParam in (WM_KEYUP, WM_SYSKEYUP):
                            self._queue.put(KeyEvent(int(kb.vkCode), int(kb.scanCode), flags, False, time.perf_counter()))
                return user32.CallNextHookEx(self._hook_handle, nCode, wParam, lParam)

            self._proc_ref = HOOKPROC(low_level_proc)
            self._thread_id = kernel32.GetCurrentThreadId()
            self._hook_handle = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._proc_ref, kernel32.GetModuleHandleW(None), 0)
            if not self._hook_handle and self._logger:
                self._logger.error("Failed to install WH_KEYBOARD_LL hook")

            msg = wintypes.MSG()
            while self._running and not self._needs_reinstall.is_set():
                res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if res <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

            if self._hook_handle:
                user32.UnhookWindowsHookEx(self._hook_handle)
                self._hook_handle = None
            if not self._running:
                break
            time.sleep(0.25)
