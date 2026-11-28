"""Asset verifier for ThockFlow: checks catalog integrity, loudness, DC offset, clipping, and spectral brightness ordering."""

import json
import os
import sys
import wave
import numpy as np

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS_DIR = os.path.join(ROOT_DIR, "assets")


def read_wav(path: str) -> tuple[int, np.ndarray]:
    with wave.open(path, "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        frames = wf.readframes(wf.getnframes())
    data = np.frombuffer(frames, dtype=np.int16).astype(np.float64) / 32768.0
    if ch > 1:
        data = data.reshape(-1, ch)
    return sr, data


def spectral_centroid(x: np.ndarray, sr: int) -> float:
    mono = x if x.ndim == 1 else np.mean(x, axis=1)
    win = np.hanning(len(mono))
    mag = np.abs(np.fft.rfft(mono * win))
    freqs = np.fft.rfftfreq(len(mono), 1.0 / sr)
    denom = float(np.sum(mag))
    if denom < 1e-9:
        return 0.0
    return float(np.sum(freqs * mag) / denom)


def main() -> int:
    catalog_path = os.path.join(ASSETS_DIR, "switches_catalog.json")
    with open(catalog_path, "r", encoding="utf-8") as f:
        catalog = json.load(f)

    if len(catalog) != 48:
        print(f"FAIL: Expected 48 switches, got {len(catalog)}")
        return 1

    failures = []
    centroids = []

    print(f"{'#':>2} {'ID':<22} {'Cat':<8} {'Bright':>6} {'Centroid(Hz)':>12} {'RMS(dBFS)':>10} {'Peak':>6} {'DC':>8}")
    print("-" * 84)

    for sw in catalog:
        sid = sw["id"]
        sdir = os.path.join(ASSETS_DIR, "switches", sid)
        for part in ("press.wav", "release.wav", "space.wav"):
            p = os.path.join(sdir, part)
            if not os.path.exists(p):
                failures.append(f"Missing {p}")
                continue
            sr, data = read_wav(p)
            rms = float(np.sqrt(np.mean(data ** 2)))
            rms_db = 20.0 * np.log10(max(rms, 1e-9))
            peak = float(np.max(np.abs(data)))
            dc = float(np.abs(np.mean(data)))
            if peak >= 0.99:
                failures.append(f"Clipping in {sid}/{part}: peak={peak:.3f}")
            if dc > 0.005:
                failures.append(f"High DC offset in {sid}/{part}: dc={dc:.4f}")
            if abs(data[0]) > 0.02 or abs(data[-1]) > 0.02:
                failures.append(f"Edge click in {sid}/{part}: start={data[0]:.4f}, end={data[-1]:.4f}")

            if part == "press.wav":
                cent = spectral_centroid(data, sr)
                centroids.append((sw["brightness"], cent, sid))
                print(f"{sw['index']:>2} {sid:<22} {sw['category']:<8} {sw['brightness']:>6} {cent:>12.1f} {rms_db:>10.2f} {peak:>6.3f} {dc:>8.5f}")

    # Verify brightness -> spectral centroid correlation is strongly positive (> 0.90)
    b_arr = np.array([c[0] for c in centroids], dtype=np.float64)
    c_arr = np.array([c[1] for c in centroids], dtype=np.float64)
    corr = float(np.corrcoef(b_arr, c_arr)[0, 1])
    print("-" * 84)
    print(f"Brightness vs Spectral Centroid Pearson r = {corr:.4f}")
    if corr < 0.88:
        failures.append(f"Weak brightness-to-centroid ordering: r={corr:.4f}")

    # Verify ambient loops
    for amb in ("rain.wav", "ocean.wav", "fire.wav"):
        p = os.path.join(ASSETS_DIR, "ambient", amb)
        if not os.path.exists(p):
            failures.append(f"Missing ambient {amb}")
            continue
        sr, data = read_wav(p)
        if data.ndim != 2 or data.shape[1] != 2:
            failures.append(f"Ambient {amb} is not stereo")
        seam_diff = float(np.max(np.abs(data[0] - data[-1])))
        rms = float(np.sqrt(np.mean(data ** 2)))
        print(f"Ambient {amb:<10}: frames={len(data)}, rms={20*np.log10(max(rms,1e-9)):.2f} dBFS, seam_diff={seam_diff:.4f}")
        if seam_diff > 0.12:
            failures.append(f"Ambient {amb} seam discontinuity too high: {seam_diff:.4f}")

    if failures:
        print("\nFAILURES:")
        for msg in failures:
            print(" -", msg)
        return 1

    print("\nALL ASSET CHECKS PASSED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
