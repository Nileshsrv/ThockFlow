"""Validated, atomic, schema-migrated configuration store for ThockFlow."""

import copy
import json
import os
import tempfile
import time
from typing import Any, Optional

SCHEMA_VERSION = 2

DEFAULT_APP_RULES: list[dict[str, Any]] = [
    {"id": "rule_vscode", "enabled": True, "match_type": "exe", "match": "code.exe", "label": "VS Code", "switch_id": "holy_panda"},
    {"id": "rule_cursor", "enabled": True, "match_type": "exe", "match": "cursor.exe", "label": "Cursor", "switch_id": "hmx_sonja"},
    {"id": "rule_terminal", "enabled": True, "match_type": "exe", "match": "windowsterminal.exe", "label": "Windows Terminal", "switch_id": "box_jade"},
    {"id": "rule_word", "enabled": True, "match_type": "exe", "match": "winword.exe", "label": "Microsoft Word", "switch_id": "boba_u4t"},
    {"id": "rule_notion", "enabled": True, "match_type": "exe", "match": "notion.exe", "label": "Notion", "switch_id": "topre_45g"},
    {"id": "rule_obsidian", "enabled": True, "match_type": "exe", "match": "obsidian.exe", "label": "Obsidian", "switch_id": "milky_yellow_pro"},
    {"id": "rule_zoom", "enabled": True, "match_type": "exe", "match": "zoom.exe", "label": "Zoom", "switch_id": "__SILENCE__"},
    {"id": "rule_teams", "enabled": True, "match_type": "exe", "match": "ms-teams.exe", "label": "Microsoft Teams", "switch_id": "__SILENCE__"},
    {"id": "rule_discord", "enabled": True, "match_type": "exe", "match": "discord.exe", "label": "Discord", "switch_id": "__SILENCE__"},
    {"id": "rule_meet", "enabled": True, "match_type": "title_contains", "match": "google meet", "label": "Google Meet (Browser)", "switch_id": "__SILENCE__"},
]

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": SCHEMA_VERSION,
    "enabled": True,
    "active_switch": "boba_u4t",
    "master_volume": 0.78,
    "spatial_enabled": True,
    "spatial_width": 0.85,
    "play_keyup": True,
    "per_app_enabled": True,
    "ambient_track": "none",
    "ambient_volume": 0.30,
    "wpm_widget_enabled": True,
    "wpm_idle_fade_sec": 0,
    "wpm_widget_pos": None,
    "mute_on_lock": True,
    "start_with_windows": False,
    "global_hotkey": "Ctrl+Alt+T",
    "onboarding_done": False,
    "window_bounds": None,
    "app_rules": copy.deepcopy(DEFAULT_APP_RULES),
}

VALID_AMBIENT = {"none", "rain", "ocean", "fire"}
VALID_MATCH_TYPES = {"exe", "path_glob", "title_contains", "title_regex"}


def get_config_path() -> str:
    appdata = os.environ.get("APPDATA") or os.path.expanduser("~")
    cfg_dir = os.path.join(appdata, "ThockFlow")
    os.makedirs(cfg_dir, exist_ok=True)
    return os.path.join(cfg_dir, "config.json")


def _clamp(val: Any, lo: float, hi: float, default: float) -> float:
    try:
        f = float(val)
        if f != f:  # NaN
            return default
        return max(lo, min(hi, f))
    except (TypeError, ValueError):
        return default


def sanitize_rule(rule: Any, valid_switches: Optional[set[str]] = None) -> Optional[dict[str, Any]]:
    if not isinstance(rule, dict):
        return None
    match_str = str(rule.get("match") or "").strip()
    if not match_str:
        return None
    match_type = str(rule.get("match_type") or "").strip()
    # Legacy v1 migration: "title:google meet" -> match_type="title_contains"
    if not match_type:
        if match_str.lower().startswith("title:"):
            match_type = "title_contains"
            match_str = match_str[6:].strip()
        else:
            match_type = "exe"
    if match_type not in VALID_MATCH_TYPES:
        match_type = "exe"

    sw_id = str(rule.get("switch_id") or "boba_u4t").strip()
    if valid_switches and sw_id != "__SILENCE__" and sw_id not in valid_switches:
        sw_id = "boba_u4t"

    return {
        "id": str(rule.get("id") or f"rule_{abs(hash(match_str)) % 1000000}"),
        "enabled": bool(rule.get("enabled", True)),
        "match_type": match_type,
        "match": match_str[:160],
        "label": str(rule.get("label") or match_str).strip()[:64],
        "switch_id": sw_id,
    }


def validate_config(raw: dict[str, Any], valid_switches: Optional[set[str]] = None) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_CONFIG)
    if not isinstance(raw, dict):
        return cfg

    cfg["enabled"] = bool(raw.get("enabled", cfg["enabled"]))
    sw = str(raw.get("active_switch") or cfg["active_switch"])
    if valid_switches and sw not in valid_switches:
        sw = cfg["active_switch"]
    cfg["active_switch"] = sw

    cfg["master_volume"] = round(_clamp(raw.get("master_volume"), 0.0, 1.0, cfg["master_volume"]), 3)
    cfg["spatial_enabled"] = bool(raw.get("spatial_enabled", cfg["spatial_enabled"]))
    cfg["spatial_width"] = round(_clamp(raw.get("spatial_width"), 0.0, 1.0, cfg["spatial_width"]), 3)
    cfg["play_keyup"] = bool(raw.get("play_keyup", cfg["play_keyup"]))
    cfg["per_app_enabled"] = bool(raw.get("per_app_enabled", cfg["per_app_enabled"]))

    amb = str(raw.get("ambient_track") or "none").lower()
    cfg["ambient_track"] = amb if amb in VALID_AMBIENT else "none"
    cfg["ambient_volume"] = round(_clamp(raw.get("ambient_volume"), 0.0, 1.0, cfg["ambient_volume"]), 3)

    cfg["wpm_widget_enabled"] = bool(raw.get("wpm_widget_enabled", cfg["wpm_widget_enabled"]))
    cfg["wpm_idle_fade_sec"] = int(_clamp(raw.get("wpm_idle_fade_sec"), 0, 60, 0))
    cfg["mute_on_lock"] = bool(raw.get("mute_on_lock", True))
    cfg["start_with_windows"] = bool(raw.get("start_with_windows", False))
    cfg["onboarding_done"] = bool(raw.get("onboarding_done", False))

    hk = str(raw.get("global_hotkey") or "Ctrl+Alt+T").strip()
    cfg["global_hotkey"] = hk[:32] if hk else "Ctrl+Alt+T"

    for pos_key in ("wpm_widget_pos", "window_bounds"):
        val = raw.get(pos_key)
        if isinstance(val, dict) and all(isinstance(v, (int, float)) for v in val.values()):
            cfg[pos_key] = {k: int(v) for k, v in val.items()}
        else:
            cfg[pos_key] = None

    # Rules + schema migration
    raw_rules = raw.get("app_rules")
    if isinstance(raw_rules, list):
        sanitized = []
        seen_ids = set()
        for r in raw_rules:
            sr = sanitize_rule(r, valid_switches)
            if sr:
                sanitized.append(sr)
                seen_ids.add(sr["id"])
        # Merge any newly added default rules on schema upgrade without overwriting user rules
        if int(raw.get("schema_version") or 1) < SCHEMA_VERSION:
            for dr in DEFAULT_APP_RULES:
                if dr["id"] not in seen_ids:
                    sanitized.append(copy.deepcopy(dr))
        cfg["app_rules"] = sanitized

    cfg["schema_version"] = SCHEMA_VERSION
    return cfg


def load_config(path: Optional[str] = None, valid_switches: Optional[set[str]] = None) -> dict[str, Any]:
    cfg_path = path or get_config_path()
    if os.path.exists(cfg_path):
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            return validate_config(raw, valid_switches)
        except Exception:
            # Backup corrupt config before resetting to defaults
            bak = f"{cfg_path}.corrupt.{int(time.time())}"
            try:
                os.replace(cfg_path, bak)
            except Exception:
                pass
    return copy.deepcopy(DEFAULT_CONFIG)


def save_config(cfg: dict[str, Any], path: Optional[str] = None, valid_switches: Optional[set[str]] = None) -> dict[str, Any]:
    cfg_path = path or get_config_path()
    os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
    clean = validate_config(cfg, valid_switches)
    fd, tmp_path = tempfile.mkstemp(prefix=".cfg_", suffix=".tmp", dir=os.path.dirname(cfg_path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(clean, f, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, cfg_path)
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass
    return clean
