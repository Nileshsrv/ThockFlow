"""Typing statistics: session, daily and all-time WPM / peak WPM / key counts.

Privacy: only aggregate numbers are kept (how many keys, how much typing time,
WPM figures). Which keys were pressed is never recorded, in memory or on disk.
"""

import datetime
import json
import os
import tempfile
import threading
import time
from typing import Any, Callable, Optional

# A pause longer than this between characters is a break, not typing time.
IDLE_GAP_SEC = 2.0
# Peak WPM only counts once the rolling window holds at least this many characters,
# so a 3-key burst can't register as a 200 WPM "peak".
PEAK_MIN_WINDOW_CHARS = 15
# Average WPM is only shown after this much measured typing time (avoids wild early numbers).
MIN_ACTIVE_SEC_FOR_AVG = 10.0
KEEP_DAYS = 90
STATS_VERSION = 1


def default_stats_path() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    stats_dir = os.path.join(appdata, "ThockFlow")
    os.makedirs(stats_dir, exist_ok=True)
    return os.path.join(stats_dir, "stats.json")


def _new_bucket() -> dict[str, Any]:
    # keys: every key press; chars: WPM-counted (typing) keys;
    # timed_chars/active_sec: characters that followed a short gap and the sum of those gaps
    return {"keys": 0, "chars": 0, "timed_chars": 0, "active_sec": 0.0, "peak_wpm": 0}


def _clean_bucket(raw: Any) -> dict[str, Any]:
    b = _new_bucket()
    if not isinstance(raw, dict):
        return b
    for k in ("keys", "chars", "timed_chars", "peak_wpm"):
        try:
            b[k] = max(0, int(raw.get(k, 0)))
        except (TypeError, ValueError):
            pass
    try:
        v = float(raw.get("active_sec", 0.0))
        b["active_sec"] = v if v == v and v >= 0 else 0.0  # reject NaN / negatives
    except (TypeError, ValueError):
        pass
    return b


def avg_wpm(bucket: dict[str, Any]) -> Optional[int]:
    """Average typing speed over active typing time (5 characters = 1 word), or None if too little data."""
    active = bucket.get("active_sec", 0.0)
    if active < MIN_ACTIVE_SEC_FOR_AVG or bucket.get("timed_chars", 0) <= 0:
        return None
    return int(round((bucket["timed_chars"] / 5.0) / (active / 60.0)))


class TypingStats:
    def __init__(
        self,
        path: Optional[str] = None,
        wall_clock: Callable[[], float] = time.time,
        mono_clock: Callable[[], float] = time.monotonic,
        logger=None,
    ):
        self._path = path or default_stats_path()
        self._wall = wall_clock
        self._mono = mono_clock
        self._logger = logger
        self._lock = threading.Lock()
        self._dirty = False
        self._last_char_mono: Optional[float] = None

        self._days: dict[str, dict[str, Any]] = {}
        self._all_time: dict[str, Any] = {"keys": 0, "peak_wpm": 0, "since": self._today()}
        self._session = _new_bucket()
        self._session_started = self._wall()
        self._load()

    # ---------- recording (called from the key worker / monitor threads) ----------

    def _today(self, ts: Optional[float] = None) -> str:
        return datetime.date.fromtimestamp(self._wall() if ts is None else ts).isoformat()

    def record_key(self, count_for_wpm: bool) -> None:
        now_mono = self._mono()
        day = self._today()
        with self._lock:
            d = self._days.get(day)
            if d is None:
                d = self._days[day] = _new_bucket()
            for b in (d, self._session):
                b["keys"] += 1
            self._all_time["keys"] += 1

            if count_for_wpm:
                timed = False
                gap = 0.0
                if self._last_char_mono is not None:
                    gap = now_mono - self._last_char_mono
                    timed = 0.0 < gap <= IDLE_GAP_SEC
                for b in (d, self._session):
                    b["chars"] += 1
                    if timed:
                        b["timed_chars"] += 1
                        b["active_sec"] += gap
                self._last_char_mono = now_mono
            self._dirty = True

    def sample_wpm(self, wpm: int, window_chars: int) -> None:
        """Feed the live rolling WPM (same number the pill shows) to track peaks."""
        if window_chars < PEAK_MIN_WINDOW_CHARS or wpm <= 0:
            return
        day = self._today()
        with self._lock:
            d = self._days.get(day)
            if d is None:
                d = self._days[day] = _new_bucket()
            for b in (d, self._session, self._all_time):
                if wpm > b["peak_wpm"]:
                    b["peak_wpm"] = int(wpm)
                    self._dirty = True

    # ---------- reading ----------

    @staticmethod
    def _public(bucket: dict[str, Any]) -> dict[str, Any]:
        return {
            "avg_wpm": avg_wpm(bucket),
            "peak_wpm": int(bucket["peak_wpm"]),
            "keys": int(bucket["keys"]),
            "chars": int(bucket["chars"]),
            "active_sec": round(float(bucket["active_sec"]), 1),
        }

    def snapshot(self, days: int = 7) -> dict[str, Any]:
        today = datetime.date.fromtimestamp(self._wall())
        with self._lock:
            session = self._public(self._session)
            session["started_at"] = self._session_started
            today_b = self._public(self._days.get(today.isoformat(), _new_bucket()))
            week = []
            for i in range(days - 1, -1, -1):
                day = today - datetime.timedelta(days=i)
                b = self._public(self._days.get(day.isoformat(), _new_bucket()))
                b["date"] = day.isoformat()
                b["is_today"] = i == 0
                week.append(b)
            all_time = {
                "keys": int(self._all_time["keys"]),
                "peak_wpm": int(self._all_time["peak_wpm"]),
                "since": self._all_time.get("since"),
            }
        return {"session": session, "today": today_b, "days": week, "all_time": all_time}

    # ---------- persistence ----------

    def _load(self) -> None:
        if not os.path.exists(self._path):
            return
        try:
            with open(self._path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            days = raw.get("days", {}) if isinstance(raw, dict) else {}
            for day, bucket in (days.items() if isinstance(days, dict) else []):
                try:
                    datetime.date.fromisoformat(str(day))
                except ValueError:
                    continue
                self._days[str(day)] = _clean_bucket(bucket)
            at = raw.get("all_time", {}) if isinstance(raw, dict) else {}
            if isinstance(at, dict):
                for k in ("keys", "peak_wpm"):
                    try:
                        self._all_time[k] = max(0, int(at.get(k, 0) or 0))
                    except (TypeError, ValueError):
                        pass
                since = at.get("since")
                if isinstance(since, str):
                    self._all_time["since"] = since
        except Exception:
            # Keep a copy of the unreadable file and start fresh rather than refusing to run
            try:
                os.replace(self._path, f"{self._path}.corrupt.{int(time.time())}")
            except Exception:
                pass
            if self._logger:
                self._logger.warning("Typing stats file was unreadable; started fresh")

    def flush(self) -> None:
        """Atomically write stats to disk if anything changed."""
        with self._lock:
            if not self._dirty:
                return
            cutoff = (datetime.date.fromtimestamp(self._wall()) - datetime.timedelta(days=KEEP_DAYS)).isoformat()
            for day in [d for d in self._days if d < cutoff]:
                del self._days[day]
            data = {
                "version": STATS_VERSION,
                "all_time": dict(self._all_time),
                "days": {d: dict(b) for d, b in sorted(self._days.items())},
            }
            self._dirty = False
        try:
            folder = os.path.dirname(self._path)
            os.makedirs(folder, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".stats_", suffix=".tmp", dir=folder)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(data, f, indent=1)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp, self._path)
            finally:
                if os.path.exists(tmp):
                    try:
                        os.remove(tmp)
                    except Exception:
                        pass
        except Exception:
            with self._lock:
                self._dirty = True  # retry on the next flush
            if self._logger:
                self._logger.exception("Failed to save typing stats")

    def reset(self) -> None:
        """Erase all stored stats (session, daily history, all-time)."""
        with self._lock:
            self._days.clear()
            self._all_time = {"keys": 0, "peak_wpm": 0, "since": self._today()}
            self._session = _new_bucket()
            self._session_started = self._wall()
            self._last_char_mono = None
            self._dirty = True
        self.flush()
