"""ThockFlow main application entry point: single-instance, tray, WebView2 UI, hook worker, and clean shutdown."""

import json
import os
import sys
import threading
import time
from typing import Any, Optional

from app_profiles import ForegroundWatcher, list_running_apps, resolve_switch_for_app
from audio_engine import AudioEngine
from config_store import DEFAULT_APP_RULES, load_config, save_config
from keyboard_hook import GlobalKeyboardHook, KeyEvent
from logging_setup import setup_logging
from spatial_map import get_key_info, is_typing_key_for_wpm, should_ignore_key
from taskbar_widget import TaskbarWpmWidget
from typing_stats import TypingStats
from win32_utils import (
    GlobalHotkeyManager,
    acquire_single_instance_mutex,
    apply_dwm_glass,
    check_webview2_runtime,
    enable_per_monitor_dpi,
    focus_existing_window,
    get_default_audio_device_id,
    is_rect_visible_on_any_monitor,
    is_session_locked,
    is_start_with_windows_enabled,
    set_start_with_windows,
)
from wpm_tracker import WpmTracker

APP_VERSION = "1.0.0"


def resource_base_dir() -> str:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class ThockFlowBackend:
    def __init__(self, logger):
        self.logger = logger
        self.base_dir = resource_base_dir()
        self.assets_dir = os.path.join(self.base_dir, "assets")
        self.ui_dir = os.path.join(self.base_dir, "ui")

        with open(os.path.join(self.assets_dir, "switches_catalog.json"), "r", encoding="utf-8") as f:
            self.catalog: list[dict[str, Any]] = json.load(f)
        self.catalog_by_id: dict[str, dict[str, Any]] = {item["id"]: item for item in self.catalog}
        self.valid_switch_ids: set[str] = set(self.catalog_by_id.keys())

        self.config = load_config(valid_switches=self.valid_switch_ids)
        self._state_lock = threading.Lock()

        # The installer's "start automatically" option writes the Run key directly; make the
        # in-app toggle show the real state instead of a stale config value.
        actual_autostart = is_start_with_windows_enabled()
        if actual_autostart is not None and actual_autostart != bool(self.config.get("start_with_windows")):
            self.config = save_config(
                {**self.config, "start_with_windows": actual_autostart}, valid_switches=self.valid_switch_ids
            )

        self.audio = AudioEngine(self.assets_dir, logger=logger)
        self.audio.preload_switch(self.config["active_switch"])

        self.wpm = WpmTracker()
        self.stats = TypingStats(logger=logger)
        self.hook = GlobalKeyboardHook(self._on_key_event, logger=logger)
        self.fg_watcher = ForegroundWatcher(self._on_foreground_change)
        self.hotkey = GlobalHotkeyManager(self._toggle_master_sound, logger=logger)
        self.widget = TaskbarWpmWidget(
            on_user_close=self._on_pill_user_close,
            on_user_move=self._on_pill_user_move,
            initial_pos=self.config.get("wpm_widget_pos"),
        )
        self.main_window = None
        self.tray_icon = None

        self._active_exe = ""
        self._active_path = ""
        self._active_title = ""
        self._resolved_switch = self.config["active_switch"]
        self._matched_rule_label: Optional[str] = None
        self._matched_rule_id: Optional[str] = None
        self._session_locked = False
        self._last_key_event: Optional[dict[str, Any]] = None
        self._running = True
        self._quitting = False

        if self.config.get("ambient_track", "none") != "none":
            self.audio.set_ambient(self.config["ambient_track"], self.config.get("ambient_volume", 0.30))

    def _on_foreground_change(self, exe: str, path: str, title: str) -> None:
        with self._state_lock:
            self._active_exe = exe
            self._active_path = path
            self._active_title = title
            sw_id, rule_lbl, rule_id = resolve_switch_for_app(
                exe,
                title,
                self.config.get("app_rules", []),
                self.config.get("active_switch", "boba_u4t"),
                self.config.get("per_app_enabled", True),
                exe_path=path,
            )
            self._resolved_switch = sw_id
            self._matched_rule_label = rule_lbl
            self._matched_rule_id = rule_id

    def _on_key_event(self, ev: KeyEvent) -> None:
        if should_ignore_key(ev.vk_code):
            return

        if ev.is_down:
            count_wpm = is_typing_key_for_wpm(ev.vk_code)
            self.wpm.record_keystroke(count_for_wpm=count_wpm)
            # Counts only (never which key). Skip while the screen is locked (password entry).
            if not self._session_locked:
                self.stats.record_key(count_for_wpm=count_wpm)
            label, pan, _ = get_key_info(ev.vk_code, ev.scan_code, ev.is_extended)
            with self._state_lock:
                self._last_key_event = {"label": label, "pan": pan, "ts": ev.timestamp}

        with self._state_lock:
            enabled = self.config.get("enabled", True)
            locked_mute = self.config.get("mute_on_lock", True) and self._session_locked
            sw_id = self._resolved_switch
            vol = self.config.get("master_volume", 0.78)
            sp_en = self.config.get("spatial_enabled", True)
            sp_w = self.config.get("spatial_width", 0.85)
            keyup = self.config.get("play_keyup", True)

        if not enabled or locked_mute:
            return

        self.audio.play_key(
            switch_id=sw_id,
            vk_code=ev.vk_code,
            scan_code=ev.scan_code,
            is_extended=ev.is_extended,
            is_down=ev.is_down,
            volume=vol,
            spatial_enabled=sp_en,
            spatial_width=sp_w,
            play_keyup=keyup,
            hook_ts=ev.timestamp,
        )

    def _on_pill_user_close(self) -> None:
        with self._state_lock:
            self.config["wpm_widget_enabled"] = False
            self.config = save_config(self.config, valid_switches=self.valid_switch_ids)

    def _on_pill_user_move(self, pos: Optional[tuple[int, int]]) -> None:
        """Persist where the user dragged the WPM pill (None = docked next to the taskbar)."""
        with self._state_lock:
            self.config["wpm_widget_pos"] = {"x": int(pos[0]), "y": int(pos[1])} if pos else None
            self.config = save_config(self.config, valid_switches=self.valid_switch_ids)

    def _toggle_master_sound(self) -> None:
        with self._state_lock:
            self.config["enabled"] = not self.config.get("enabled", True)
            self.config = save_config(self.config, valid_switches=self.valid_switch_ids)

    def start_background_services(self) -> None:
        self.widget.start(self.config.get("wpm_widget_enabled", True))
        self.hook.start()
        self.fg_watcher.start()
        self.hotkey.start(self.config.get("global_hotkey", "Ctrl+Alt+T"))
        threading.Thread(target=self._monitor_loop, name="MonitorLoop", daemon=True).start()

    def _monitor_loop(self) -> None:
        last_audio_dev = get_default_audio_device_id()
        tick = 0
        while self._running:
            time.sleep(0.25)
            tick += 1

            # Check session lock & audio device changes every ~1.25s
            if tick % 5 == 0:
                self._session_locked = is_session_locked()
                cur_dev = get_default_audio_device_id()
                if cur_dev and last_audio_dev and cur_dev != last_audio_dev:
                    self.logger.info("Default audio device changed (%s -> %s); reinitializing mixer", last_audio_dev, cur_dev)
                    self.audio.reinit_mixer()
                if cur_dev:
                    last_audio_dev = cur_dev

            if tick % 12 == 0:
                self.widget.redock()

            with self._state_lock:
                sw_id = self._resolved_switch
                enabled = self.config.get("enabled", True)
                idle_fade = int(self.config.get("wpm_idle_fade_sec", 0))

            stats = self.wpm.get_stats()
            muted = (not enabled) or (sw_id == "__SILENCE__") or (self.config.get("mute_on_lock", True) and self._session_locked)
            sw_meta = self.catalog_by_id.get(sw_id, {})
            sw_name = "Muted (Call)" if sw_id == "__SILENCE__" else ("Muted" if muted else sw_meta.get("name", sw_id))
            accent = sw_meta.get("color", "#8b5cf6")

            self.widget.push_update(stats["wpm"], stats["cpm"], sw_name, muted, accent, stats["idle_sec"], idle_fade)

            try:
                self.stats.sample_wpm(stats["wpm"], stats.get("window_chars", 0))
                if tick % 120 == 0:  # persist typing stats every ~30s (and on quit)
                    self.stats.flush()
            except Exception:
                self.logger.exception("Typing stats update failed")

    def shutdown(self) -> None:
        self._quitting = True
        self._running = False
        try:
            self.stats.flush()
        except Exception:
            self.logger.exception("Failed to flush typing stats on shutdown")
        self.hotkey.stop()
        self.fg_watcher.stop()
        self.widget.stop()
        self.hook.stop()
        self.audio.shutdown()
        if self.tray_icon:
            try:
                self.tray_icon.stop()
            except Exception:
                pass


class JsApi:
    """Minimal, validated API surface exposed to window.pywebview.api."""

    def __init__(self, app: ThockFlowBackend):
        # Private (underscore) on purpose: pywebview recursively exposes every public
        # attribute of js_api to JavaScript. A public backend reference made it walk the
        # window, logger and .NET WinForms object graph on the UI thread at page load,
        # which froze startup (Window.x/.y/.width/.height each block up to 15s).
        self._app = app

    def get_initial_state(self) -> dict:
        return {
            "version": APP_VERSION,
            "catalog": self._app.catalog,
            "config": self._app.config,
            "status": self.get_live_status(),
            "diagnostics": self._app.audio.get_diagnostics(),
            "hotkey_ok": self._app.hotkey.registration_ok,
        }

    def get_live_status(self) -> dict:
        stats = self._app.wpm.get_stats()
        with self._app._state_lock:
            sw_id = self._app._resolved_switch
            exe = self._app._active_exe
            title = self._app._active_title
            rule_lbl = self._app._matched_rule_label
            rule_id = self._app._matched_rule_id
            last_key = self._app._last_key_event
            enabled = self._app.config.get("enabled", True)
            locked = self._app._session_locked

        muted = (not enabled) or (sw_id == "__SILENCE__") or (self._app.config.get("mute_on_lock", True) and locked)
        return {
            "wpm": stats["wpm"],
            "cpm": stats["cpm"],
            "total_keys": stats["total_keys"],
            "active_exe": exe,
            "active_title": title,
            "resolved_switch": sw_id,
            "matched_rule": rule_lbl,
            "matched_rule_id": rule_id,
            "muted": muted,
            "enabled": enabled,
            "wpm_widget_enabled": self._app.config.get("wpm_widget_enabled", True),
            "last_key": last_key,
            "diagnostics": self._app.audio.get_diagnostics(),
        }

    def set_config(self, patch: dict) -> dict:
        if not isinstance(patch, dict):
            return self._app.config

        allowed_keys = {
            "enabled", "active_switch", "master_volume", "spatial_enabled", "spatial_width",
            "play_keyup", "per_app_enabled", "ambient_track", "ambient_volume",
            "wpm_widget_enabled", "wpm_idle_fade_sec", "mute_on_lock",
            "start_with_windows", "global_hotkey", "onboarding_done",
        }
        filtered = {k: v for k, v in patch.items() if k in allowed_keys}

        with self._app._state_lock:
            merged = {**self._app.config, **filtered}
            clean = save_config(merged, valid_switches=self._app.valid_switch_ids)
            self._app.config = clean
            # Re-resolve foreground app rule immediately
            sw_id, rule_lbl, rule_id = resolve_switch_for_app(
                self._app._active_exe,
                self._app._active_title,
                clean.get("app_rules", []),
                clean.get("active_switch", "boba_u4t"),
                clean.get("per_app_enabled", True),
                exe_path=self._app._active_path,
            )
            self._app._resolved_switch = sw_id
            self._app._matched_rule_label = rule_lbl
            self._app._matched_rule_id = rule_id

        if "ambient_track" in filtered or "ambient_volume" in filtered:
            self._app.audio.set_ambient(clean["ambient_track"], clean["ambient_volume"])
        if "wpm_widget_enabled" in filtered:
            self._app.widget.set_visible(bool(clean["wpm_widget_enabled"]))
        if "start_with_windows" in filtered:
            set_start_with_windows(bool(clean["start_with_windows"]))
        if "global_hotkey" in filtered:
            self._app.hotkey.update_hotkey(clean["global_hotkey"])

        return clean

    def preview_switch(self, switch_id: str) -> bool:
        if switch_id not in self._app.valid_switch_ids:
            return False
        vol = self._app.config.get("master_volume", 0.78)
        self._app.audio.preload_switch(switch_id)
        self._app.audio.play_key(switch_id, 0x46, 0x21, False, True, vol, True, 0.85, True)
        return True

    def preload_switch(self, switch_id: str) -> bool:
        if switch_id in self._app.valid_switch_ids:
            # Hovering across the grid fires this for every card; skip work already done
            if self._app.audio.is_loaded(switch_id):
                return True
            threading.Thread(target=self._app.audio.preload_switch, args=(switch_id,), daemon=True).start()
            return True
        return False

    def save_app_rules(self, rules: list) -> list:
        if not isinstance(rules, list):
            return self._app.config.get("app_rules", [])
        with self._app._state_lock:
            merged = {**self._app.config, "app_rules": rules}
            clean = save_config(merged, valid_switches=self._app.valid_switch_ids)
            self._app.config = clean
        return clean["app_rules"]

    def get_running_apps(self) -> list:
        return list_running_apps()

    def retry_audio_init(self) -> dict:
        self._app.audio.reinit_mixer()
        return self._app.audio.get_diagnostics()

    def hide_wpm_widget(self) -> bool:
        self.set_config({"wpm_widget_enabled": False})
        return True

    def get_typing_stats(self) -> dict:
        return self._app.stats.snapshot(days=7)

    def reset_typing_stats(self) -> dict:
        self._app.stats.reset()
        return self._app.stats.snapshot(days=7)

    def reset_wpm_pill_position(self) -> bool:
        self._app.widget.reset_position()
        return True


def start_tray_icon(app: ThockFlowBackend) -> None:
    try:
        import pystray
        from PIL import Image
    except Exception:
        return

    icon_path = os.path.join(app.assets_dir, "icon_48.png")
    if os.path.exists(icon_path):
        img = Image.open(icon_path)
    else:
        img = Image.new("RGBA", (48, 48), (139, 92, 246, 255))

    def on_show(_icon, _item):
        if app.main_window:
            app.main_window.show()
            app.main_window.restore()

    def on_toggle_sound(_icon, _item):
        app._toggle_master_sound()

    def on_toggle_wpm(_icon, _item):
        with app._state_lock:
            new_val = not app.config.get("wpm_widget_enabled", True)
            app.config = save_config({**app.config, "wpm_widget_enabled": new_val}, valid_switches=app.valid_switch_ids)
        app.widget.set_visible(new_val)

    def on_toggle_autostart(_icon, _item):
        with app._state_lock:
            new_val = not app.config.get("start_with_windows", False)
            app.config = save_config({**app.config, "start_with_windows": new_val}, valid_switches=app.valid_switch_ids)
        set_start_with_windows(new_val)

    def on_quit(_icon, _item):
        def _exit_bg():
            app.shutdown()
            try:
                if app.widget and app.widget.window:
                    app.widget.window.destroy()
            except Exception:
                pass
            try:
                if app.main_window:
                    app.main_window.destroy()
            except Exception:
                pass
            os._exit(0)
        threading.Thread(target=_exit_bg, daemon=True).start()

    menu = pystray.Menu(
        pystray.MenuItem("Open ThockFlow", on_show, default=True),
        pystray.MenuItem("Sound On / Off", on_toggle_sound, checked=lambda _i: app.config.get("enabled", True)),
        pystray.MenuItem("WPM Pill On / Off", on_toggle_wpm, checked=lambda _i: app.config.get("wpm_widget_enabled", True)),
        pystray.MenuItem("Reset WPM Pill Position", lambda _icon, _item: app.widget.reset_position()),
        pystray.MenuItem("Start with Windows", on_toggle_autostart, checked=lambda _i: app.config.get("start_with_windows", False)),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Quit", on_quit),
    )
    app.tray_icon = pystray.Icon("ThockFlow", img, "ThockFlow", menu)
    threading.Thread(target=app.tray_icon.run, name="TrayIcon", daemon=True).start()


def main() -> None:
    logger = setup_logging()
    enable_per_monitor_dpi()

    is_primary, _mutex = acquire_single_instance_mutex()
    if not is_primary:
        focus_existing_window("ThockFlow")
        return

    if not check_webview2_runtime():
        if sys.platform == "win32":
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None,
                "ThockFlow requires the Microsoft Edge WebView2 Runtime.\n\n"
                "Please install it from:\nhttps://developer.microsoft.com/en-us/microsoft-edge/webview2/",
                "ThockFlow — WebView2 Required",
                0x10,
            )
        return

    import webview

    start_minimized = "--minimized" in sys.argv
    backend = ThockFlowBackend(logger)
    api = JsApi(backend)

    bounds = backend.config.get("window_bounds") or {}
    win_w = max(860, int(bounds.get("w", 1000)))
    win_h = max(620, int(bounds.get("h", 700)))
    win_x, win_y = bounds.get("x"), bounds.get("y")
    # Never restore onto a monitor that is gone (or minimized -32000 coords): the window
    # would open off-screen and look like the app never started.
    if win_x is None or win_y is None or not is_rect_visible_on_any_monitor(int(win_x), int(win_y), win_w, win_h):
        win_x, win_y = None, None
    main_url = os.path.join(backend.ui_dir, "index.html")
    backend.main_window = webview.create_window(
        "ThockFlow",
        url=main_url,
        js_api=api,
        width=win_w,
        height=win_h,
        x=win_x,
        y=win_y,
        min_size=(860, 620),
        hidden=start_minimized,
        background_color="#0b0d13",
    )

    def on_closing():
        # Hide to system tray instead of exiting; only Tray -> Quit exits cleanly
        if not backend._quitting:
            try:
                w = backend.main_window
                x, y, ww, hh = w.x, w.y, w.width, w.height
                # Skip minimized (-32000) or degenerate geometry so the next launch stays on-screen
                if x > -10000 and y > -10000 and ww > 0 and hh > 0:
                    with backend._state_lock:
                        # Keep in-memory config in sync, otherwise the next save_config overwrites the bounds
                        backend.config = save_config(
                            {**backend.config, "window_bounds": {"x": x, "y": y, "w": ww, "h": hh}},
                            valid_switches=backend.valid_switch_ids,
                        )
            except Exception:
                backend.logger.exception("Failed to save window bounds")
            backend.main_window.hide()
            return False
        return True

    backend.main_window.events.closing += on_closing

    def on_loaded():
        apply_dwm_glass("ThockFlow")
        backend.start_background_services()
        start_tray_icon(backend)

    webview.start(on_loaded, debug=False)
    backend.shutdown()


if __name__ == "__main__":
    main()
