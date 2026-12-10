"""Thread-safe rolling typing speed tracker (5 characters = 1 standard word)."""

import threading
import time
from collections import deque
from typing import Optional


class WpmTracker:
    """Computes smoothed WPM/CPM over a rolling window with idle decay to 0."""

    def __init__(self, window_sec: float = 5.0):
        self.window_sec = max(2.0, float(window_sec))
        self._timestamps: deque[float] = deque()
        self._total_keys: int = 0
        self._last_active_ts: float = 0.0
        self._lock = threading.Lock()

    def record_keystroke(self, now: Optional[float] = None, count_for_wpm: bool = True) -> None:
        ts = now if now is not None else time.monotonic()
        with self._lock:
            self._total_keys += 1
            if count_for_wpm:
                self._timestamps.append(ts)
                self._last_active_ts = ts
                self._prune(ts)

    def _prune(self, now: float) -> None:
        cutoff = now - self.window_sec
        while self._timestamps and self._timestamps[0] < cutoff:
            self._timestamps.popleft()

    def get_stats(self, now: Optional[float] = None) -> dict:
        ts = now if now is not None else time.monotonic()
        with self._lock:
            self._prune(ts)
            count = len(self._timestamps)
            if count == 0:
                return {
                    "wpm": 0,
                    "cpm": 0,
                    "active": False,
                    "idle_sec": round(ts - self._last_active_ts, 2) if self._last_active_ts else 999.0,
                    "total_keys": self._total_keys,
                    "window_chars": 0,
                }

            elapsed = max(1.4, min(self.window_sec, ts - self._timestamps[0] + 0.30))
            cpm = (count / elapsed) * 60.0
            wpm = cpm / 5.0
            since_last = max(0.0, ts - self._timestamps[-1])
            if since_last > 1.6:
                decay = max(0.0, 1.0 - (since_last - 1.6) / max(0.5, self.window_sec - 1.6))
                wpm *= decay
                cpm *= decay

            return {
                "wpm": int(round(wpm)),
                "cpm": int(round(cpm)),
                "active": since_last < 2.2,
                "idle_sec": round(since_last, 2),
                "total_keys": self._total_keys,
                "window_chars": count,  # characters in the rolling window (used to gate peak WPM)
            }
