"""Deterministic DSP generator for ThockFlow's 48 mechanical switches, 3 ambient loops, and app icon."""

import json
import os
import wave
import numpy as np
from scipy.signal import butter, sosfilt
from PIL import Image, ImageDraw

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(ROOT_DIR, "assets")
SWITCHES_DIR = os.path.join(ASSETS_DIR, "switches")
AMBIENT_DIR = os.path.join(ASSETS_DIR, "ambient")

SR = 44100
TARGET_PRESS_RMS = 0.145   # Consistent loudness across all 48 switches (~ -16.8 dBFS)
TARGET_RELEASE_RMS = 0.072
TARGET_SPACE_RMS = 0.165
TARGET_AMBIENT_RMS = 0.085


def write_wav_16bit(path: str, audio: np.ndarray, channels: int = 1) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    # Remove DC offset
    if audio.ndim == 1:
        audio = audio - np.mean(audio)
    else:
        audio = audio - np.mean(audio, axis=0, keepdims=True)
    audio = np.clip(audio, -0.96, 0.96)
    pcm = (audio * 32767.0).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def apply_edge_fades(x: np.ndarray, fade_in_ms: float = 0.8, fade_out_ms: float = 6.0) -> np.ndarray:
    y = x.copy()
    fi = min(int(SR * fade_in_ms / 1000.0), len(y) // 8)
    fo = min(int(SR * fade_out_ms / 1000.0), len(y) // 3)
    if fi > 1:
        y[:fi] *= np.linspace(0.0, 1.0, fi)
    if fo > 1:
        y[-fo:] *= np.linspace(1.0, 0.0, fo)
    return y


def normalize_rms(x: np.ndarray, target_rms: float) -> np.ndarray:
    x = x - np.mean(x)
    rms = float(np.sqrt(np.mean(x ** 2)))
    if rms < 1e-8:
        return x
    y = x * (target_rms / rms)
    # Soft-saturate micro-peaks so crest factor never drags down perceived loudness
    y = np.tanh(y * 1.25) / 1.25
    rms2 = float(np.sqrt(np.mean(y ** 2)))
    if rms2 > 1e-8:
        y = y * (target_rms / rms2)
    return np.clip(y, -0.95, 0.95)


def bp_filter(x: np.ndarray, low_hz: float, high_hz: float, order: int = 2) -> np.ndarray:
    nyq = SR * 0.5
    lo = max(25.0, min(low_hz, nyq - 200.0)) / nyq
    hi = max(lo + 0.01, min(high_hz, nyq - 100.0) / nyq)
    sos = butter(order, [lo, hi], btype="bandpass", output="sos")
    return sosfilt(sos, x)


def lp_filter(x: np.ndarray, cutoff_hz: float, order: int = 2) -> np.ndarray:
    nyq = SR * 0.5
    wc = max(80.0, min(cutoff_hz, nyq - 150.0)) / nyq
    sos = butter(order, wc, btype="lowpass", output="sos")
    return sosfilt(sos, x)


def hp_filter(x: np.ndarray, cutoff_hz: float, order: int = 2) -> np.ndarray:
    nyq = SR * 0.5
    wc = max(25.0, min(cutoff_hz, nyq - 150.0)) / nyq
    sos = butter(order, wc, btype="highpass", output="sos")
    return sosfilt(sos, x)


def synth_mechanical_key(
    rng: np.random.Generator,
    brightness: int,
    category: str,
    is_release: bool = False,
    is_space: bool = False,
) -> np.ndarray:
    """
    Synthesize realistic mechanical switch acoustics ordered strictly by brightness (0..100):
    - Housing cavity resonance (deep 155 Hz thock -> 760 Hz bright clack)
    - Stem/plate impact transient (bandpassed impulse)
    - Tactile bump / click-bar / buckling-spring ping
    - Controlled lowpass rolloff so spectral centroid tracks brightness cleanly
    """
    b = brightness / 100.0  # 0.0 .. 1.0
    dur_ms = 94.0 if is_space else (54.0 if is_release else 76.0)
    n = int(SR * dur_ms / 1000.0)
    t = np.arange(n) / SR

    # Exponentially scaled fundamental housing & clack frequencies for smooth perceptual ordering
    body_f = 155.0 + 480.0 * (b ** 1.2)
    clack_f = 850.0 + 3300.0 * (b ** 1.15)
    lp_cutoff = 1400.0 + 6400.0 * (b ** 1.25)

    if is_space:
        body_f *= 0.70
        clack_f *= 0.78
        lp_cutoff *= 0.80
    elif is_release:
        body_f *= 1.16
        clack_f *= 1.14

    # 1. Bottom-out / Top-out impact impulse
    noise = rng.normal(0.0, 1.0, n)
    imp_tau = 0.0028 if is_space else (0.0016 if is_release else 0.0021)
    impulse = noise * np.exp(-t / imp_tau)

    # 2. Housing cavity resonance (fundamental + 1.63x + 2.41x modes)
    damping = 0.014 - 0.006 * b
    if is_space:
        damping *= 1.25
    pitch_drop = 1.0 + 0.14 * np.exp(-t / 0.003)
    mode1 = np.sin(2.0 * np.pi * body_f * pitch_drop * t) * np.exp(-t / damping)
    mode2 = np.sin(2.0 * np.pi * (body_f * 1.63) * t) * np.exp(-t / (damping * 0.62)) * 0.42
    mode3 = np.sin(2.0 * np.pi * (body_f * 2.41) * t) * np.exp(-t / (damping * 0.35)) * (0.15 + 0.25 * b)
    housing = (mode1 + mode2 + mode3) * (0.85 - 0.30 * b)

    # 3. Stem & keycap clack resonance
    clack_band = bp_filter(impulse, clack_f * 0.65, min(clack_f * 1.55, 16000.0), order=2)
    clack_ring = np.sin(2.0 * np.pi * clack_f * t) * np.exp(-t / 0.0026) * 0.22
    clack = (clack_band * 1.6 + clack_ring) * (0.28 + 1.15 * b)

    # 4. Category-specific physical traits
    extra = np.zeros(n)
    if category == "Tactile" and not is_release:
        idx = int(0.0042 * SR)
        if idx < n - 20:
            bt = np.arange(n - idx) / SR
            bump = bp_filter(rng.normal(0, 1, n - idx), clack_f * 0.5, clack_f * 1.2) * np.exp(-bt / 0.0024)
            extra[idx:] += bump * 0.55
    elif category == "Clicky":
        idx = int(0.0024 * SR)
        if idx < n - 20:
            ct = np.arange(n - idx) / SR
            snap_f = min(clack_f * 0.95, 5200.0)
            snap = bp_filter(rng.normal(0, 1, n - idx) * np.exp(-ct / 0.0026), snap_f * 0.65, min(snap_f * 1.30, 8500.0), order=2)
            spring_ping = np.sin(2.0 * np.pi * (body_f * 2.4) * ct) * np.exp(-ct / 0.012) * (0.22 if b > 0.9 else 0.08)
            extra[idx:] += (snap * 0.14 + spring_ping) * (0.45 if is_release else 1.0)
    elif category == "Creamy":
        # Smooth marbly mid-range emphasis
        marble = bp_filter(impulse, 850.0, 2200.0, order=2) * 0.45
        extra += marble

    # 5. Stabilizer wire subtle rattle on Spacebar
    if is_space:
        stab_idx = int(0.003 * SR)
        st = np.arange(n - stab_idx) / SR
        extra[stab_idx:] += np.sin(2.0 * np.pi * 118.0 * st) * np.exp(-st / 0.018) * 0.22

    mix = housing + clack + impulse * (0.18 + 0.35 * b) + extra

    # Shape overall spectral balance strictly by brightness
    mix = lp_filter(mix, lp_cutoff, order=2)
    if b > 0.55:
        # Gently tame sub-bass on bright clack/clicky switches so spectral centroid rises cleanly
        mix = hp_filter(mix, 90.0 + (b - 0.55) * 320.0, order=1)

    mix = apply_edge_fades(mix, fade_in_ms=0.6, fade_out_ms=6.5)
    target = TARGET_SPACE_RMS if is_space else (TARGET_RELEASE_RMS if is_release else TARGET_PRESS_RMS)
    return normalize_rms(mix, target)


SWITCH_SPECS = [
    # 1-12: Thock (brightness 4..24)
    ("boba_u4_silent", "Gazzew Boba U4 Silent", "Thock", 4, "#a78bfa", "Dampened tactile thock engineered for quiet late-night typing"),
    ("topre_45g", "Topre 45g", "Thock", 6, "#6366f1", "Electro-capacitive rubber dome with deep, muted thock"),
    ("niz_plum_35g", "Niz Plum 35g", "Thock", 8, "#818cf8", "Featherweight electro-capacitive thock with gentle raindrop feel"),
    ("oil_king", "Gateron Oil King", "Thock", 10, "#64748b", "Factory-lubed nylon linear with dark, dense bottom-out"),
    ("boba_u4t", "Gazzew Boba U4T", "Thock", 12, "#8b5cf6", "Long-pole tactile with signature deep, full-bodied thock"),
    ("black_ink_v2", "Gateron Black Ink V2", "Thock", 14, "#475569", "Smoky housing linear with warm, rounded bassy acoustics"),
    ("box_black_ink", "Kailh Box Black Ink", "Thock", 15, "#818cf8", "Box-stem linear with tight, low-resonance thock"),
    ("ws_morandi", "WS Morandi", "Thock", 16, "#38bdf8", "POM housing linear with smooth, low-pitched poppy thock"),
    ("hippo_linear", "Hippo Linear (UHMWPE)", "Thock", 17, "#c084fc", "Soft, low-friction housing with velvety low-end profile"),
    ("mx_black_filmed", "Cherry MX Black (Filmed)", "Thock", 18, "#6366f1", "Classic heavy linear, filmed and lubed for deep focus"),
    ("durock_pom_piano", "Durock POM Piano", "Thock", 20, "#3b82f6", "Full POM housing with rich, resonant mid-low thock"),
    ("akko_cream_black", "Akko V3 Cream Black Pro", "Thock", 22, "#60a5fa", "Dustproof stem linear with warm, cushioned thock"),

    # 13-24: Creamy (brightness 26..48)
    ("keygeek_y3", "Keygeek Y3", "Creamy", 26, "#fb923c", "Deep creamy linear bridging thock and marble"),
    ("milky_yellow_pro", "Gateron Milky Yellow Pro", "Creamy", 28, "#facc15", "Milky top housing delivering classic creamy, warm acoustics"),
    ("vertex_v1", "Vertex V1", "Creamy", 30, "#2dd4bf", "Pre-lubed nylon linear with lush, syrupy mid-range"),
    ("lavender_linear", "JWK Lavender Linear", "Creamy", 31, "#a855f7", "Full nylon housing with muted, velvety creamy tone"),
    ("ktt_kang_white", "KTT Kang White V3", "Creamy", 32, "#38bdf8", "Clean, light creamy linear with subtle marbly pop"),
    ("akko_cream_yellow", "Akko Cream Yellow V3", "Creamy", 34, "#fbbf24", "Balanced creamy linear with smooth upstroke"),
    ("alpaca_v2", "Alpaca V2 (Lubed)", "Creamy", 35, "#f43f5e", "JWK linear with smooth, refined creamy balance"),
    ("graywood_v4", "Leobog Graywood V4", "Creamy", 36, "#94a3b8", "Long-pole POM stem producing crisp, mahjong-tile marble"),
    ("ws_onion", "Wuque Studio Onion", "Creamy", 38, "#e879f9", "Pebbly, expressive creamy linear with lively return"),
    ("tangerine_67g", "C3 Tangerine 67g", "Creamy", 40, "#f97316", "UHMWPE linear with slick, bright-creamy snap"),
    ("hmx_xinhai", "HMX Xinhai", "Creamy", 42, "#f472b6", "Tight-tolerance PA12 linear with clean, focused marble"),
    ("baby_kangaroo", "Gateron Baby Kangaroo", "Creamy", 44, "#f59e0b", "Snappy early-bump tactile with bright, creamy bottom-out"),

    # 25-36: Tactile (brightness 48..70)
    ("outemu_silent_lemon", "Outemu Silent Lemon", "Tactile", 48, "#bef264", "Soft-damped tactile whisper for quiet focus"),
    ("mx_brown", "Cherry MX Brown (Broken-In)", "Tactile", 52, "#a16207", "Light, classic office tactile with gentle sandy feedback"),
    ("durock_t1", "Durock T1 Sunflower", "Tactile", 54, "#eab308", "POM-blend tactile with rounded, controlled mid-bump"),
    ("gateron_quinn", "Gateron Quinn", "Tactile", 55, "#6366f1", "Nylon tactile with rich, creamy-tactile cadence"),
    ("zealios_v2", "Zealios V2 67g", "Tactile", 56, "#8b5cf6", "Sharp, immediate tactile bump with crisp PC housing"),
    ("holy_panda", "Invyr Holy Panda", "Tactile", 58, "#fb7185", "Iconic rounded tactile bump with resonant, woody pop"),
    ("bbn_tactile", "BBN Tactile", "Tactile", 59, "#ec4899", "Balanced medium tactile with clean, focused snap"),
    ("glorious_panda", "Glorious Panda", "Tactile", 60, "#f59e0b", "Punchy, resonant tactile with pronounced mid-range snap"),
    ("akko_lavender_purple", "Akko Lavender Purple", "Tactile", 62, "#c084fc", "Lightweight, poppy tactile with lively clacky return"),
    ("kailh_polia", "Kailh Polia", "Tactile", 64, "#38bdf8", "Clean, crisp tactile with bright polycarbonate resonance"),
    ("moyu_hades", "Moyu Studio Hades", "Tactile", 66, "#ef4444", "Aggressive, snappy tactile with sharp bottom-out"),
    ("dark_jade", "Everglide Dark Jade", "Tactile", 68, "#10b981", "Long-pole tactile with sharp, unmistakable clack"),

    # 37-48: Clack & Clicky (brightness 72..100)
    ("silk_emerald", "NK Silk Emerald", "Clack", 72, "#34d399", "Crisp, lively linear with clean treble presence"),
    ("mx_red_stock", "Cherry MX Red (Stock)", "Clack", 74, "#ef4444", "Classic unlubed linear with bright, airy clack"),
    ("north_pole", "Gateron North Pole", "Clack", 76, "#bae6fd", "Crystal polycarbonate housing with bright, glassy clack"),
    ("mx_silver", "Cherry MX Speed Silver", "Clack", 78, "#cbd5e1", "Fast, light linear with snappy high-mid clack"),
    ("nk_cream", "NovelKeys Cream (Unlubed)", "Clack", 80, "#fef08a", "Full POM linear with signature dry, woody clack"),
    ("hmx_sonja", "HMX Sonja", "Clack", 82, "#f43f5e", "Ultra-clean, high-pitched modern clack with zero rattle"),
    ("box_white", "Kailh Box White", "Clicky", 86, "#e2e8f0", "Light, crisp click-bar with airy, precision feedback"),
    ("mx_blue", "Cherry MX Blue", "Clicky", 89, "#3b82f6", "Classic click-jacket mechanical snap with bright treble"),
    ("box_jade", "Kailh Box Jade", "Clicky", 92, "#10b981", "Thick click-bar with crisp, snappy double-click"),
    ("box_navy", "Kailh Box Navy", "Clicky", 95, "#2563eb", "Heavyweight click-bar delivering thunderous mechanical snap"),
    ("model_m", "IBM Model M Buckling Spring", "Clicky", 98, "#94a3b8", "Iconic metallic spring ping and authoritative vintage clack"),
    ("alps_blue", "Alps SKCM Blue", "Clicky", 100, "#0ea5e9", "Legendary tactile-click leaf with bright, musical clack"),
]


def generate_switches() -> None:
    catalog = []
    for idx, (sid, name, cat, brightness, color, desc) in enumerate(SWITCH_SPECS):
        rng = np.random.default_rng(202600 + idx * 97)
        sdir = os.path.join(SWITCHES_DIR, sid)
        os.makedirs(sdir, exist_ok=True)

        press = synth_mechanical_key(rng, brightness, cat, is_release=False, is_space=False)
        release = synth_mechanical_key(rng, brightness, cat, is_release=True, is_space=False)
        space = synth_mechanical_key(rng, brightness, cat, is_release=False, is_space=True)

        write_wav_16bit(os.path.join(sdir, "press.wav"), press, channels=1)
        write_wav_16bit(os.path.join(sdir, "release.wav"), release, channels=1)
        write_wav_16bit(os.path.join(sdir, "space.wav"), space, channels=1)

        catalog.append({
            "id": sid,
            "index": idx + 1,
            "name": name,
            "category": cat,
            "brightness": brightness,
            "color": color,
            "description": desc,
        })

    with open(os.path.join(ASSETS_DIR, "switches_catalog.json"), "w", encoding="utf-8") as f:
        json.dump(catalog, f, indent=2)
    print(f"Generated {len(catalog)} switches ({len(catalog) * 3} WAVs).")


def pink_noise(rng: np.random.Generator, n: int) -> np.ndarray:
    white = rng.normal(0.0, 1.0, n)
    fft = np.fft.rfft(white)
    freqs = np.fft.rfftfreq(n, 1.0 / SR)
    scale = 1.0 / np.maximum(freqs, 25.0) ** 0.58
    scale[0] = 0.0
    pink = np.fft.irfft(fft * scale, n=n)
    return pink / (np.max(np.abs(pink)) + 1e-8)


def equal_power_loop(stereo: np.ndarray, fade_sec: float = 2.0) -> np.ndarray:
    """Equal-power sin/cos crossfade at loop seam for seamless continuous playback."""
    fade_n = int(fade_sec * SR)
    n = stereo.shape[0]
    out = stereo[: n - fade_n].copy()
    theta = np.linspace(0.0, np.pi * 0.5, fade_n)[:, None]
    out[:fade_n] = out[:fade_n] * np.sin(theta) + stereo[n - fade_n :] * np.cos(theta)
    out = out - np.mean(out, axis=0, keepdims=True)
    rms = float(np.sqrt(np.mean(out ** 2)))
    if rms > 1e-8:
        out *= TARGET_AMBIENT_RMS / rms
    peak = float(np.max(np.abs(out)))
    if peak > 0.90:
        out *= 0.90 / peak
    return out


def generate_ambient() -> None:
    rng = np.random.default_rng(778899)
    dur_sec = 14.0
    n = int(dur_sec * SR)
    t = np.arange(n) / SR

    # 1. RAIN: warm low-mid roof patter + soft stereo droplets
    rain_l = lp_filter(pink_noise(rng, n), 2400.0, order=2) * 0.55
    rain_r = lp_filter(pink_noise(rng, n), 2400.0, order=2) * 0.55
    # Slow natural gust modulation
    gust = 0.85 + 0.15 * np.sin(2.0 * np.pi * (1.0 / 6.0) * t)
    rain_l *= gust
    rain_r *= gust
    for _ in range(260):
        pos = int(rng.integers(0, n - 500))
        pan = float(rng.uniform(0.15, 0.85))
        dt = np.arange(450) / SR
        f = float(rng.uniform(950.0, 2900.0))
        drop = np.sin(2.0 * np.pi * f * dt) * np.exp(-dt / 0.0055) * float(rng.uniform(0.04, 0.14))
        rain_l[pos : pos + 450] += drop * np.cos(pan * np.pi * 0.5)
        rain_r[pos : pos + 450] += drop * np.sin(pan * np.pi * 0.5)
    write_wav_16bit(os.path.join(AMBIENT_DIR, "rain.wav"), equal_power_loop(np.column_stack([rain_l, rain_r])), channels=2)

    # 2. OCEAN: deep surf swell (6s period -> 2 full cycles in 12s) + gentle shore wash
    lfo_l = (0.30 + 0.70 * (0.5 + 0.5 * np.sin(2.0 * np.pi * (1.0 / 6.0) * t)) ** 1.8)
    lfo_r = (0.30 + 0.70 * (0.5 + 0.5 * np.sin(2.0 * np.pi * (1.0 / 6.0) * t + 0.22)) ** 1.8)
    surf_l = lp_filter(pink_noise(rng, n), 1450.0, order=2) * lfo_l
    surf_r = lp_filter(pink_noise(rng, n), 1450.0, order=2) * lfo_r
    undertow_l = lp_filter(pink_noise(rng, n), 240.0, order=2) * 0.45
    undertow_r = lp_filter(pink_noise(rng, n), 240.0, order=2) * 0.45
    write_wav_16bit(os.path.join(AMBIENT_DIR, "ocean.wav"), equal_power_loop(np.column_stack([surf_l + undertow_l, surf_r + undertow_r])), channels=2)

    # 3. FIRE: warm hearth rumble + natural wood crackle & embers
    rumble_l = lp_filter(pink_noise(rng, n), 340.0, order=2) * 0.65
    rumble_r = lp_filter(pink_noise(rng, n), 340.0, order=2) * 0.65
    for _ in range(180):
        pos = int(rng.integers(0, n - 400))
        pan = float(rng.uniform(0.12, 0.88))
        dt = np.arange(320) / SR
        raw = rng.normal(0.0, 1.0, 320) * np.exp(-dt / float(rng.uniform(0.0011, 0.0032)))
        pop = bp_filter(raw, float(rng.uniform(1600.0, 3400.0)), float(rng.uniform(4200.0, 7500.0)), order=2) * float(rng.uniform(0.25, 0.72))
        rumble_l[pos : pos + 320] += pop * np.cos(pan * np.pi * 0.5)
        rumble_r[pos : pos + 320] += pop * np.sin(pan * np.pi * 0.5)
    write_wav_16bit(os.path.join(AMBIENT_DIR, "fire.wav"), equal_power_loop(np.column_stack([rumble_l, rumble_r])), channels=2)
    print("Generated 3 seamless stereo ambient loops.")


def generate_app_icon() -> None:
    """Generate a crisp multi-size .ico and tray PNG for ThockFlow."""
    sizes = [16, 24, 32, 48, 64, 128, 256]
    images = []
    for sz in sizes:
        img = Image.new("RGBA", (sz, sz), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        pad = max(1, sz // 16)
        r = max(3, sz // 4)
        draw.rounded_rectangle([pad, pad, sz - pad - 1, sz - pad - 1], radius=r, fill=(14, 17, 26, 255), outline=(139, 92, 246, 255), width=max(1, sz // 24))
        # Keycap glyph
        kx0, ky0 = int(sz * 0.24), int(sz * 0.26)
        kx1, ky1 = int(sz * 0.76), int(sz * 0.68)
        draw.rounded_rectangle([kx0, ky0, kx1, ky1], radius=max(2, sz // 10), fill=(139, 92, 246, 255))
        draw.rounded_rectangle([int(sz * 0.30), int(sz * 0.73), int(sz * 0.70), int(sz * 0.80)], radius=max(1, sz // 20), fill=(56, 189, 248, 255))
        images.append(img)

    ico_path = os.path.join(ASSETS_DIR, "icon.ico")
    images[-1].save(ico_path, format="ICO", sizes=[(s, s) for s in sizes])
    images[3].save(os.path.join(ASSETS_DIR, "icon_48.png"), format="PNG")
    print(f"Generated multi-size {ico_path}")


if __name__ == "__main__":
    generate_switches()
    generate_ambient()
    generate_app_icon()
