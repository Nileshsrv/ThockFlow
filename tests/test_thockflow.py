"""Cross-platform unit tests for ThockFlow (compatible with both unittest and pytest)."""

import json
import math
import os
import sys
import tempfile
import unittest

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(ROOT_DIR, "app")
ASSETS_DIR = os.path.join(ROOT_DIR, "assets")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

from app_profiles import resolve_switch_for_app
from config_store import DEFAULT_APP_RULES, SCHEMA_VERSION, load_config, save_config, validate_config
from spatial_map import get_key_info, is_typing_key_for_wpm, pan_to_stereo_gains, should_ignore_key
from wpm_tracker import WpmTracker


class TestSpatialMap(unittest.TestCase):
    def test_scan_code_layout_independence(self):
        # Scan code 0x10 is physical top-left alpha key (Q on QWERTY, A on AZERTY)
        lbl, pan, role = get_key_info(vk_code=0x41, scan_code=0x10, is_extended=False)
        self.assertEqual(lbl, "Q")
        self.assertLess(pan, -0.5)
        self.assertEqual(role, "normal")

        # Extended Enter (0x1C, True) = Numpad Enter on far right vs normal Enter (0x1C, False)
        lbl_ent, pan_ent, role_ent = get_key_info(0x0D, 0x1C, False)
        lbl_num, pan_num, role_num = get_key_info(0x0D, 0x1C, True)
        self.assertEqual(lbl_ent, "ENTER")
        self.assertEqual(lbl_num, "NUMENT")
        self.assertGreater(pan_num, pan_ent)
        self.assertEqual(role_ent, "space")
        self.assertEqual(role_num, "space")

    def test_equal_power_pan_law(self):
        for pan in (-1.0, -0.5, 0.0, 0.5, 1.0):
            l, r = pan_to_stereo_gains(pan, volume=0.8, spatial_enabled=True, width=1.0)
            power = math.sqrt(l * l + r * r)
            self.assertAlmostEqual(power, 0.8, places=2)
        l_off, r_off = pan_to_stereo_gains(-0.9, volume=0.75, spatial_enabled=False)
        self.assertEqual((l_off, r_off), (0.75, 0.75))

    def test_media_and_modifier_filters(self):
        self.assertTrue(should_ignore_key(0xAE))   # VK_VOLUME_DOWN
        self.assertTrue(should_ignore_key(0xB3))   # VK_MEDIA_PLAY_PAUSE
        self.assertFalse(should_ignore_key(0x41))  # 'A'
        self.assertFalse(is_typing_key_for_wpm(0xA0))  # LSHIFT
        self.assertTrue(is_typing_key_for_wpm(0x41))   # 'A'


class TestRuleResolver(unittest.TestCase):
    def test_ordered_first_match_and_disable(self):
        rules = [
            {"id": "r1", "enabled": False, "match_type": "exe", "match": "code.exe", "label": "Disabled", "switch_id": "alps_blue"},
            {"id": "r2", "enabled": True, "match_type": "exe", "match": "code.exe", "label": "VS Code", "switch_id": "holy_panda"},
            {"id": "r3", "enabled": True, "match_type": "title_regex", "match": r"meet\.google|google meet", "label": "Meet", "switch_id": "__SILENCE__"},
            {"id": "r4", "enabled": True, "match_type": "path_glob", "match": r"c:\users\*\appdata\local\discord\*", "label": "Discord", "switch_id": "__SILENCE__"},
        ]
        sw, lbl, rid = resolve_switch_for_app("code.exe", "main.py", rules, "boba_u4t", True)
        self.assertEqual((sw, lbl, rid), ("holy_panda", "VS Code", "r2"))

        sw_m, _, rid_m = resolve_switch_for_app("chrome.exe", "Standup - Google Meet", rules, "boba_u4t", True)
        self.assertEqual((sw_m, rid_m), ("__SILENCE__", "r3"))

        sw_p, _, rid_p = resolve_switch_for_app("discord.exe", "Discord", rules, "boba_u4t", True, exe_path=r"C:\Users\Alex\AppData\Local\Discord\Discord.exe")
        self.assertEqual((sw_p, rid_p), ("__SILENCE__", "r4"))


class TestConfigStore(unittest.TestCase):
    def test_clamping_and_validation(self):
        valid = {"boba_u4t", "holy_panda"}
        cfg = validate_config({
            "master_volume": 5.2,
            "ambient_volume": -1.0,
            "spatial_width": "bad",
            "active_switch": "nonexistent_switch",
            "ambient_track": "thunderstorm",
        }, valid_switches=valid)
        self.assertEqual(cfg["master_volume"], 1.0)
        self.assertEqual(cfg["ambient_volume"], 0.0)
        self.assertEqual(cfg["spatial_width"], 0.85)
        self.assertEqual(cfg["active_switch"], "boba_u4t")
        self.assertEqual(cfg["ambient_track"], "none")
        self.assertEqual(cfg["schema_version"], SCHEMA_VERSION)

    def test_corrupt_backup_and_atomic_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("{corrupt json")
            loaded = load_config(path)
            self.assertEqual(loaded["active_switch"], "boba_u4t")
            backups = [x for x in os.listdir(tmp) if x.startswith("config.json.corrupt.")]
            self.assertEqual(len(backups), 1)

            loaded["master_volume"] = 0.55
            save_config(loaded, path)
            reloaded = load_config(path)
            self.assertEqual(reloaded["master_volume"], 0.55)

    def test_schema_v1_migration_preserves_user_rules(self):
        v1 = {
            "schema_version": 1,
            "app_rules": [{"id": "custom_1", "match": "title:google meet", "label": "Meet", "switch_id": "__SILENCE__"}],
        }
        migrated = validate_config(v1)
        ids = {r["id"] for r in migrated["app_rules"]}
        self.assertIn("custom_1", ids)
        self.assertIn("rule_vscode", ids)
        custom = next(r for r in migrated["app_rules"] if r["id"] == "custom_1")
        self.assertEqual(custom["match_type"], "title_contains")
        self.assertEqual(custom["match"], "google meet")


class TestWpmTracker(unittest.TestCase):
    def test_rolling_window_and_idle_decay(self):
        wpm = WpmTracker(window_sec=5.0)
        t0 = 100.0
        for i in range(15):
            wpm.record_keystroke(now=t0 + i * 0.15, count_for_wpm=True)
        wpm.record_keystroke(now=t0 + 2.2, count_for_wpm=False)  # modifier ignored for WPM
        st = wpm.get_stats(now=t0 + 2.25)
        self.assertGreater(st["wpm"], 40)
        self.assertEqual(st["total_keys"], 16)
        self.assertTrue(st["active"])

        # After 6 seconds idle -> decays to 0
        st_idle = wpm.get_stats(now=t0 + 9.0)
        self.assertEqual(st_idle["wpm"], 0)
        self.assertFalse(st_idle["active"])


class _FakeClock:
    def __init__(self, wall: float, mono: float = 1000.0):
        self.wall = wall
        self.mono = mono

    def advance(self, sec: float) -> None:
        self.wall += sec
        self.mono += sec


class TestTypingStats(unittest.TestCase):
    def _make(self, tmp, clock):
        from typing_stats import TypingStats
        return TypingStats(path=os.path.join(tmp, "stats.json"), wall_clock=lambda: clock.wall, mono_clock=lambda: clock.mono)

    def _type(self, stats, clock, n, gap):
        for _ in range(n):
            stats.record_key(count_for_wpm=True)
            clock.advance(gap)

    def test_average_wpm_over_active_time_excludes_pauses(self):
        import datetime
        noon = datetime.datetime(2026, 12, 10, 12, 0, 0).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            clock = _FakeClock(noon)
            st = self._make(tmp, clock)
            # 60 WPM = 5 chars/sec -> 0.2s gaps. Two bursts separated by a long coffee break.
            self._type(st, clock, 101, 0.2)
            clock.advance(300)  # 5 min pause must not drag the average down
            self._type(st, clock, 101, 0.2)
            st.record_key(count_for_wpm=False)  # Shift: a key, but not a character
            snap = st.snapshot()
            self.assertEqual(snap["session"]["avg_wpm"], 60)
            self.assertEqual(snap["today"]["avg_wpm"], 60)
            self.assertEqual(snap["session"]["keys"], 203)
            self.assertEqual(snap["session"]["chars"], 202)
            self.assertAlmostEqual(snap["session"]["active_sec"], 40.0, places=0)

    def test_average_hidden_until_enough_typing(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = _FakeClock(1_765_000_000.0)
            st = self._make(tmp, clock)
            self._type(st, clock, 10, 0.1)  # ~1s of typing: too little for a fair average
            self.assertIsNone(st.snapshot()["session"]["avg_wpm"])

    def test_peak_requires_enough_chars_and_only_increases(self):
        with tempfile.TemporaryDirectory() as tmp:
            clock = _FakeClock(1_765_000_000.0)
            st = self._make(tmp, clock)
            st.sample_wpm(240, window_chars=4)    # tiny burst: ignored
            st.sample_wpm(85, window_chars=40)
            st.sample_wpm(70, window_chars=40)    # lower: peak stays
            snap = st.snapshot()
            self.assertEqual(snap["session"]["peak_wpm"], 85)
            self.assertEqual(snap["today"]["peak_wpm"], 85)
            self.assertEqual(snap["all_time"]["peak_wpm"], 85)

    def test_daily_rollover_week_view_and_persistence(self):
        import datetime
        day1 = datetime.datetime(2026, 12, 9, 23, 59, 0).timestamp()
        with tempfile.TemporaryDirectory() as tmp:
            clock = _FakeClock(day1)
            st = self._make(tmp, clock)
            self._type(st, clock, 5, 0.2)
            clock.advance(120)  # past midnight
            self._type(st, clock, 7, 0.2)
            st.sample_wpm(90, window_chars=20)
            st.flush()

            snap = st.snapshot()
            week = snap["days"]
            self.assertEqual(len(week), 7)
            self.assertTrue(week[-1]["is_today"])
            self.assertEqual(week[-1]["date"], "2026-12-10")
            self.assertEqual(week[-1]["keys"], 7)
            self.assertEqual(week[-2]["keys"], 5)
            self.assertEqual(week[-2]["peak_wpm"], 0)

            # A new app run (new session) reloads daily + all-time, with a fresh session
            st2 = self._make(tmp, clock)
            snap2 = st2.snapshot()
            self.assertEqual(snap2["today"]["keys"], 7)
            self.assertEqual(snap2["all_time"]["keys"], 12)
            self.assertEqual(snap2["all_time"]["peak_wpm"], 90)
            self.assertEqual(snap2["session"]["keys"], 0)

            # Saved file holds counts only
            with open(os.path.join(tmp, "stats.json"), encoding="utf-8") as f:
                saved = json.load(f)
            self.assertEqual(set(saved["days"]["2026-12-10"].keys()), {"keys", "chars", "timed_chars", "active_sec", "peak_wpm"})

    def test_reset_and_corrupt_file_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "stats.json")
            with open(path, "w", encoding="utf-8") as f:
                f.write("{not json")
            clock = _FakeClock(1_765_000_000.0)
            st = self._make(tmp, clock)  # must not raise
            self.assertTrue(any(n.startswith("stats.json.corrupt.") for n in os.listdir(tmp)))
            self._type(st, clock, 3, 0.2)
            st.reset()
            snap = st.snapshot()
            self.assertEqual((snap["session"]["keys"], snap["today"]["keys"], snap["all_time"]["keys"]), (0, 0, 0))

    def test_wpm_tracker_reports_window_chars(self):
        wpm = WpmTracker(window_sec=5.0)
        for i in range(20):
            wpm.record_keystroke(now=100.0 + i * 0.1)
        self.assertEqual(wpm.get_stats(now=102.0)["window_chars"], 20)
        self.assertEqual(wpm.get_stats(now=200.0)["window_chars"], 0)


class TestCatalogIntegrity(unittest.TestCase):
    def test_48_switches_and_assets(self):
        with open(os.path.join(ASSETS_DIR, "switches_catalog.json"), "r", encoding="utf-8") as f:
            catalog = json.load(f)
        self.assertEqual(len(catalog), 48)
        ids = set()
        for sw in catalog:
            sid = sw["id"]
            self.assertNotIn(sid, ids)
            ids.add(sid)
            for part in ("press.wav", "release.wav", "space.wav"):
                self.assertTrue(os.path.exists(os.path.join(ASSETS_DIR, "switches", sid, part)))
        for amb in ("rain.wav", "ocean.wav", "fire.wav"):
            self.assertTrue(os.path.exists(os.path.join(ASSETS_DIR, "ambient", amb)))


if __name__ == "__main__":
    unittest.main()
