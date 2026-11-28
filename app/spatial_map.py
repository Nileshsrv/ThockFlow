"""Layout-independent scan-code spatial keyboard map and equal-power stereo panning."""

import math
from typing import Tuple

# Virtual keys that should NOT produce mechanical typing clicks (media, volume, browser, launch)
IGNORED_VK_CODES: frozenset[int] = frozenset({
    0xA6, 0xA7, 0xA8, 0xA9, 0xAA, 0xAB, 0xAC,  # Browser keys
    0xAD, 0xAE, 0xAF,                          # Volume Mute / Down / Up
    0xB0, 0xB1, 0xB2, 0xB3,                    # Media Next / Prev / Stop / Play-Pause
    0xB4, 0xB5, 0xB6, 0xB7,                    # Launch Mail / Media / App1 / App2
    0x5F,                                      # VK_SLEEP
})

# Modifier & navigation keys excluded from WPM character counting
NON_WPM_VK_CODES: frozenset[int] = frozenset({
    0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5,  # Shift, Ctrl, Alt
    0x5B, 0x5C, 0x5D,                                      # Win, Apps
    0x14, 0x90, 0x91,                                      # Caps, Num, Scroll Lock
    0x1B, 0x2C, 0x13,                                      # Esc, PrtSc, Pause
    0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28,        # Nav & Arrows
    0x2D, 0x2E,                                            # Ins, Del
    0x70, 0x71, 0x72, 0x73, 0x74, 0x75, 0x76, 0x77, 0x78, 0x79, 0x7A, 0x7B,  # F1-F12
})

# (scan_code, is_extended) -> (label, pan [-1.0 left .. +1.0 right], role ["normal"|"space"])
# Scan codes are physical hardware positions on PS/2 Set 1 / Windows keyboards, independent of OS layout.
SCAN_SPATIAL_MAP: dict[tuple[int, bool], tuple[str, float, str]] = {
    # Row 0: Esc & F1-F12
    (0x01, False): ("ESC", -0.90, "normal"),
    (0x3B, False): ("F1", -0.78, "normal"),
    (0x3C, False): ("F2", -0.66, "normal"),
    (0x3D, False): ("F3", -0.54, "normal"),
    (0x3E, False): ("F4", -0.42, "normal"),
    (0x3F, False): ("F5", -0.24, "normal"),
    (0x40, False): ("F6", -0.10, "normal"),
    (0x41, False): ("F7", 0.06, "normal"),
    (0x42, False): ("F8", 0.20, "normal"),
    (0x43, False): ("F9", 0.36, "normal"),
    (0x44, False): ("F10", 0.48, "normal"),
    (0x57, False): ("F11", 0.60, "normal"),
    (0x58, False): ("F12", 0.72, "normal"),
    (0x37, True): ("PRTSC", 0.82, "normal"),
    (0x46, False): ("SCRLK", 0.86, "normal"),

    # Row 1: Number row
    (0x29, False): ("`", -0.90, "normal"),
    (0x02, False): ("1", -0.80, "normal"),
    (0x03, False): ("2", -0.68, "normal"),
    (0x04, False): ("3", -0.56, "normal"),
    (0x05, False): ("4", -0.44, "normal"),
    (0x06, False): ("5", -0.30, "normal"),
    (0x07, False): ("6", -0.14, "normal"),
    (0x08, False): ("7", 0.04, "normal"),
    (0x09, False): ("8", 0.18, "normal"),
    (0x0A, False): ("9", 0.32, "normal"),
    (0x0B, False): ("0", 0.46, "normal"),
    (0x0C, False): ("-", 0.58, "normal"),
    (0x0D, False): ("=", 0.70, "normal"),
    (0x0E, False): ("BKSP", 0.84, "space"),

    # Row 2: Top alpha row (QWERTY positions)
    (0x0F, False): ("TAB", -0.88, "space"),
    (0x10, False): ("Q", -0.76, "normal"),
    (0x11, False): ("W", -0.62, "normal"),
    (0x12, False): ("E", -0.48, "normal"),
    (0x13, False): ("R", -0.34, "normal"),
    (0x14, False): ("T", -0.18, "normal"),
    (0x15, False): ("Y", 0.04, "normal"),
    (0x16, False): ("U", 0.18, "normal"),
    (0x17, False): ("I", 0.32, "normal"),
    (0x18, False): ("O", 0.46, "normal"),
    (0x19, False): ("P", 0.60, "normal"),
    (0x1A, False): ("[", 0.72, "normal"),
    (0x1B, False): ("]", 0.82, "normal"),
    (0x2B, False): ("\\", 0.90, "normal"),

    # Row 3: Home row
    (0x3A, False): ("CAPS", -0.88, "normal"),
    (0x1E, False): ("A", -0.74, "normal"),
    (0x1F, False): ("S", -0.60, "normal"),
    (0x20, False): ("D", -0.46, "normal"),
    (0x21, False): ("F", -0.30, "normal"),
    (0x22, False): ("G", -0.14, "normal"),
    (0x23, False): ("H", 0.06, "normal"),
    (0x24, False): ("J", 0.20, "normal"),
    (0x25, False): ("K", 0.34, "normal"),
    (0x26, False): ("L", 0.48, "normal"),
    (0x27, False): (";", 0.62, "normal"),
    (0x28, False): ("'", 0.74, "normal"),
    (0x1C, False): ("ENTER", 0.84, "space"),

    # Row 4: Bottom alpha row
    (0x2A, False): ("LSHIFT", -0.86, "space"),
    (0x56, False): ("ISO\\", -0.78, "normal"),
    (0x2C, False): ("Z", -0.68, "normal"),
    (0x2D, False): ("X", -0.54, "normal"),
    (0x2E, False): ("C", -0.40, "normal"),
    (0x2F, False): ("V", -0.24, "normal"),
    (0x30, False): ("B", -0.08, "normal"),
    (0x31, False): ("N", 0.10, "normal"),
    (0x32, False): ("M", 0.24, "normal"),
    (0x33, False): (",", 0.38, "normal"),
    (0x34, False): (".", 0.52, "normal"),
    (0x35, False): ("/", 0.66, "normal"),
    (0x36, False): ("RSHIFT", 0.84, "space"),

    # Row 5: Modifiers & Space
    (0x1D, False): ("LCTRL", -0.90, "normal"),
    (0x5B, True): ("LWIN", -0.76, "normal"),
    (0x38, False): ("LALT", -0.60, "normal"),
    (0x39, False): ("SPACE", 0.0, "space"),
    (0x38, True): ("RALT", 0.56, "normal"),
    (0x5C, True): ("RWIN", 0.68, "normal"),
    (0x5D, True): ("MENU", 0.76, "normal"),
    (0x1D, True): ("RCTRL", 0.86, "normal"),

    # Navigation & Arrows (Right cluster)
    (0x52, True): ("INS", 0.72, "normal"),
    (0x47, True): ("HOME", 0.80, "normal"),
    (0x49, True): ("PGUP", 0.88, "normal"),
    (0x53, True): ("DEL", 0.72, "normal"),
    (0x4F, True): ("END", 0.80, "normal"),
    (0x51, True): ("PGDN", 0.88, "normal"),
    (0x48, True): ("UP", 0.80, "normal"),
    (0x4B, True): ("LEFT", 0.72, "normal"),
    (0x50, True): ("DOWN", 0.80, "normal"),
    (0x4D, True): ("RIGHT", 0.88, "normal"),

    # Numpad (Far right)
    (0x45, True): ("NUMLK", 0.86, "normal"),
    (0x35, True): ("NUM/", 0.90, "normal"),
    (0x37, False): ("NUM*", 0.94, "normal"),
    (0x4A, False): ("NUM-", 0.96, "normal"),
    (0x47, False): ("NUM7", 0.86, "normal"),
    (0x48, False): ("NUM8", 0.90, "normal"),
    (0x49, False): ("NUM9", 0.94, "normal"),
    (0x4E, False): ("NUM+", 0.96, "space"),
    (0x4B, False): ("NUM4", 0.86, "normal"),
    (0x4C, False): ("NUM5", 0.90, "normal"),
    (0x4D, False): ("NUM6", 0.94, "normal"),
    (0x4F, False): ("NUM1", 0.86, "normal"),
    (0x50, False): ("NUM2", 0.90, "normal"),
    (0x51, False): ("NUM3", 0.94, "normal"),
    (0x1C, True): ("NUMENT", 0.96, "space"),
    (0x52, False): ("NUM0", 0.88, "space"),
    (0x53, False): ("NUM.", 0.94, "normal"),
}

# Fallback VK map for software/audition triggers where scan_code == 0
VK_FALLBACK_MAP: dict[int, tuple[str, float, str]] = {
    0x20: ("SPACE", 0.0, "space"),
    0x0D: ("ENTER", 0.84, "space"),
    0x08: ("BKSP", 0.84, "space"),
    0x09: ("TAB", -0.88, "space"),
    0x46: ("F", -0.30, "normal"),
}


def should_ignore_key(vk_code: int) -> bool:
    return vk_code in IGNORED_VK_CODES


def is_typing_key_for_wpm(vk_code: int) -> bool:
    return vk_code not in NON_WPM_VK_CODES and vk_code not in IGNORED_VK_CODES


def get_key_info(vk_code: int, scan_code: int = 0, is_extended: bool = False) -> Tuple[str, float, str]:
    if scan_code:
        hit = SCAN_SPATIAL_MAP.get((scan_code, bool(is_extended)))
        if hit is not None:
            return hit
        # Retry without extended flag for keyboards that omit it on some keys
        hit2 = SCAN_SPATIAL_MAP.get((scan_code, False))
        if hit2 is not None:
            return hit2
    return VK_FALLBACK_MAP.get(vk_code, (f"KEY_{vk_code}", 0.0, "normal"))


def pan_to_stereo_gains(
    pan: float,
    volume: float,
    spatial_enabled: bool = True,
    width: float = 0.85,
) -> Tuple[float, float]:
    """Equal-power stereo panning law: L^2 + R^2 = V^2."""
    vol = max(0.0, min(1.0, float(volume)))
    if not spatial_enabled:
        return (round(vol, 4), round(vol, 4))
    w = max(0.0, min(1.0, float(width)))
    clamped = max(-1.0, min(1.0, float(pan) * w))
    angle = (clamped + 1.0) * 0.25 * math.pi
    left = math.cos(angle) * vol
    right = math.sin(angle) * vol
    return (round(left, 4), round(right, 4))
