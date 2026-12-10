"""Low-latency polyphonic stereo audio engine (stdlib-only resampling, zero numpy runtime dependency)."""

import array
import io
import os
import random
import threading
import time
import wave
from typing import Optional

from spatial_map import get_key_info, pan_to_stereo_gains


class AudioEngine:
    """
    Uses pygame-ce mixer (44.1kHz, 16-bit stereo, 256-sample buffer ~5.8ms) with:
    - Channel 0 reserved for seamless looping ambient soundscapes
    - Channels 1..31 for polyphonic keystrokes with post-play equal-power stereo panning
    - 3 round-robin pitch/timbre variants per sample built in memory via stdlib array/wave
    - Automatic mixer re-initialization on audio device change / sleep resume
    """

    BUFFER_SAMPLES = 256
    SAMPLE_RATE = 44100

    def __init__(self, assets_dir: str, logger=None):
        self.assets_dir = assets_dir
        self._logger = logger
        self._lock = threading.Lock()
        self._mixer_ready = False
        self.init_error: Optional[str] = None
        self._pygame = None

        self._switch_cache: dict[str, dict[str, list]] = {}
        self._last_used: dict[str, float] = {}
        self._ambient_cache: dict[str, object] = {}
        self._ambient_channel = None
        self._current_ambient = "none"
        self._ambient_volume = 0.30
        self._rr_idx = 0
        self._last_latency_ms: float = 0.0

        self._init_mixer()

    def _init_mixer(self) -> bool:
        with self._lock:
            # Stop play_key() from touching the mixer while it is being torn down/rebuilt
            # (otherwise a keystroke mid-reinit raises and triggers another reinit storm)
            self._mixer_ready = False
            try:
                import pygame
                if pygame.mixer.get_init():
                    pygame.mixer.quit()
                pygame.mixer.pre_init(frequency=self.SAMPLE_RATE, size=-16, channels=2, buffer=self.BUFFER_SAMPLES)
                pygame.mixer.init()
                pygame.mixer.set_num_channels(32)
                pygame.mixer.set_reserved(1)
                self._ambient_channel = pygame.mixer.Channel(0)
                self._pygame = pygame
                self._mixer_ready = True
                self.init_error = None
                self._switch_cache.clear()
                self._last_used.clear()
                self._ambient_cache.clear()
                return True
            except Exception as exc:
                self._mixer_ready = False
                self.init_error = str(exc)
                if self._logger:
                    self._logger.error("Audio mixer init failed: %s", exc)
                return False

    def reinit_mixer(self) -> bool:
        """Re-initialize audio device (e.g., after headphones plugged/unplugged or sleep)."""
        amb = self._current_ambient
        vol = self._ambient_volume
        ok = self._init_mixer()
        if ok and amb != "none":
            self._current_ambient = "none"
            self.set_ambient(amb, vol)
        return ok

    def preload_switch(self, switch_id: str) -> None:
        self._load_switch(switch_id)

    def is_loaded(self, switch_id: str) -> bool:
        return switch_id in self._switch_cache

    def _build_variants(self, wav_path: str) -> list:
        """Create 3 subtle pitch-shifted stereo Sound variants (+/- 1.2%) using stdlib only."""
        with wave.open(wav_path, "rb") as wf:
            sr = wf.getframerate()
            raw = wf.readframes(wf.getnframes())

        mono = array.array("h")
        mono.frombytes(raw)
        n = len(mono)

        variants = []
        for ratio in (0.988, 1.0, 1.012):
            stereo = array.array("h")
            if ratio == 1.0:
                # Interleave L/R via C-level slice assignment (byte-identical to a per-sample loop)
                stereo = array.array("h", bytes(4 * n))
                stereo[0::2] = mono
                stereo[1::2] = mono
            else:
                pos = 0.0
                limit = n - 1
                while pos < limit:
                    i0 = int(pos)
                    frac = pos - i0
                    val = int(mono[i0] * (1.0 - frac) + mono[i0 + 1] * frac)
                    if val > 32767:
                        val = 32767
                    elif val < -32768:
                        val = -32768
                    stereo.append(val)
                    stereo.append(val)
                    pos += ratio

            bio = io.BytesIO()
            with wave.open(bio, "wb") as out_wf:
                out_wf.setnchannels(2)
                out_wf.setsampwidth(2)
                out_wf.setframerate(sr)
                out_wf.writeframes(stereo.tobytes())
            bio.seek(0)
            variants.append(self._pygame.mixer.Sound(file=bio))
        return variants

    def _load_switch(self, switch_id: str) -> Optional[dict[str, list]]:
        if not self._mixer_ready or not switch_id or switch_id == "__SILENCE__":
            return None
        # Lock-free fast path for the hot keystroke path (dict reads are atomic under the GIL)
        cached = self._switch_cache.get(switch_id)
        if cached is not None:
            # LRU recency stamp (single atomic dict store) so the switch being typed on is never evicted
            self._last_used[switch_id] = time.monotonic()
            return cached
        with self._lock:
            if switch_id in self._switch_cache:
                self._last_used[switch_id] = time.monotonic()
                return self._switch_cache[switch_id]
            sdir = os.path.join(self.assets_dir, "switches", switch_id)
            if not os.path.isdir(sdir):
                return None
            pack: dict[str, list] = {}
            for key in ("press", "release", "space"):
                wav_path = os.path.join(sdir, f"{key}.wav")
                if os.path.exists(wav_path):
                    try:
                        pack[key] = self._build_variants(wav_path)
                    except Exception:
                        pack[key] = [self._pygame.mixer.Sound(wav_path)]
            if pack:
                if len(self._switch_cache) >= 12:
                    oldest = min(self._switch_cache, key=lambda k: self._last_used.get(k, 0.0))
                    del self._switch_cache[oldest]
                    self._last_used.pop(oldest, None)
                self._switch_cache[switch_id] = pack
                self._last_used[switch_id] = time.monotonic()
            return pack or None

    def play_key(
        self,
        switch_id: str,
        vk_code: int,
        scan_code: int,
        is_extended: bool,
        is_down: bool,
        volume: float = 0.78,
        spatial_enabled: bool = True,
        spatial_width: float = 0.85,
        play_keyup: bool = True,
        hook_ts: Optional[float] = None,
    ) -> None:
        if not self._mixer_ready or switch_id == "__SILENCE__":
            return
        if not is_down and not play_keyup:
            return

        pack = self._load_switch(switch_id)
        if not pack:
            return

        _, pan, role = get_key_info(vk_code, scan_code, is_extended)
        if is_down:
            variants = pack.get("space" if role == "space" else "press") or pack.get("press")
        else:
            variants = pack.get("release")
        if not variants:
            return

        self._rr_idx = (self._rr_idx + 1) % len(variants)
        snd = variants[self._rr_idx]

        jitter = random.uniform(0.94, 1.03)
        left_g, right_g = pan_to_stereo_gains(pan, volume * jitter, spatial_enabled, spatial_width)

        try:
            ch = self._pygame.mixer.find_channel(True)
            if ch is not None:
                ch.play(snd)
                ch.set_volume(left_g, right_g)
            if hook_ts is not None:
                dispatch_ms = (time.perf_counter() - hook_ts) * 1000.0
                buffer_ms = (self.BUFFER_SAMPLES / self.SAMPLE_RATE) * 1000.0
                self._last_latency_ms = round(dispatch_ms + buffer_ms, 2)
        except Exception as exc:
            if self._logger:
                self._logger.warning("Audio playback error, attempting reinit: %s", exc)
            self.reinit_mixer()

    def set_ambient(self, track: str, volume: float) -> None:
        self._ambient_volume = max(0.0, min(1.0, float(volume)))
        track = (track or "none").lower()
        if not self._mixer_ready or not self._ambient_channel:
            self._current_ambient = track
            return

        if track == "none":
            self._ambient_channel.stop()
            self._current_ambient = "none"
            return

        if track not in self._ambient_cache:
            wav_path = os.path.join(self.assets_dir, "ambient", f"{track}.wav")
            if not os.path.exists(wav_path):
                return
            self._ambient_cache[track] = self._pygame.mixer.Sound(wav_path)

        if track != self._current_ambient or not self._ambient_channel.get_busy():
            self._ambient_channel.stop()
            self._ambient_channel.play(self._ambient_cache[track], loops=-1, fade_ms=400)
            self._ambient_channel.set_volume(self._ambient_volume)
            self._current_ambient = track
        else:
            self._ambient_channel.set_volume(self._ambient_volume)

    def get_diagnostics(self) -> dict:
        return {
            "mixer_ready": self._mixer_ready,
            "init_error": self.init_error,
            "last_latency_ms": self._last_latency_ms,
            "buffer_ms": round((self.BUFFER_SAMPLES / self.SAMPLE_RATE) * 1000.0, 2),
        }

    def shutdown(self) -> None:
        if self._mixer_ready:
            try:
                self._pygame.mixer.quit()
            except Exception:
                pass
            self._mixer_ready = False
