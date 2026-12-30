"""Custom SourcePlugin dynamically added during medieval SFX production: steel blade stick-slip scrape."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy import signal

from sfxforge.core.audio_utils import ensure_stereo
from sfxforge.core.plugin_base import ParamSpec, PluginKind, PluginMeta, SourcePlugin


class BladeScrapeSynthSourcePlugin(SourcePlugin):
    """Simulates realistic steel-on-steel parry slide & sword draw stick-slip friction."""

    meta = PluginMeta(
        name="blade_scrape_synth",
        kind=PluginKind.SOURCE,
        category="custom_medieval",
        description="Physical stick-slip friction & multi-band steel scrape resonator for heroic sword parries and blade draws.",
        tags=["sword", "blade", "scrape", "parry", "steel", "custom"],
        params=[
            ParamSpec("duration_ms", "float", 320.0, 60.0, 2000.0, 10.0, unit="ms", description="Scrape duration"),
            ParamSpec("start_hz", "float", 2200.0, 600.0, 7000.0, 50.0, unit="Hz", description="Initial scrape resonance"),
            ParamSpec("end_hz", "float", 4800.0, 900.0, 11000.0, 50.0, unit="Hz", description="Ending scrape pitch"),
            ParamSpec("grit", "float", 0.72, 0.1, 1.0, 0.05, description="Micro-impulse stick-slip roughness"),
            ParamSpec("ring_mix", "float", 0.35, 0.0, 1.0, 0.05, description="Harmonic steel singing overtone blend"),
        ],
    )

    def generate(
        self,
        params: dict[str, Any],
        sample_rate: int,
        seed: int = 0,
        workspace_root: Path | None = None,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        p = self.meta.resolve_params(params)
        rng = np.random.default_rng(seed + int(p.get("_variation_index", 0)) * 67)
        n = max(64, int(round(float(p["duration_ms"]) * sample_rate / 1000.0)))
        t = np.arange(n, dtype=np.float64) / float(sample_rate)
        tn = np.linspace(0.0, 1.0, n, dtype=np.float64)

        f0, f1 = float(p["start_hz"]), float(p["end_hz"])
        grit = float(p["grit"])
        ring = float(p["ring_mix"])

        # Stick-slip impulse exciter (micro-friction ridges along forged blade)
        exc = rng.standard_normal(n) * 0.45
        num_ridges = int(45 + grit * 140)
        ridge_pos = rng.integers(0, max(1, n - 4), size=num_ridges)
        exc[ridge_pos] += rng.uniform(1.2, 3.5, size=num_ridges) * rng.choice([-1.0, 1.0], size=num_ridges)

        # Swept multi-mode narrow resonant filters approximating sliding blade formants
        out = np.zeros(n, dtype=np.float64)
        for mult, gain, q in ((1.0, 1.0, 9.0), (1.47, 0.72, 11.0), (2.18, 0.48, 12.0)):
            fc_mid = float(np.clip(((f0 + f1) * 0.5) * mult, 300.0, sample_rate * 0.45))
            bw = max(60.0, fc_mid / q)
            lo = max(80.0, fc_mid - bw * 0.5)
            hi = min(sample_rate * 0.47, fc_mid + bw * 0.5)
            sos = signal.butter(2, [lo, hi], btype="bandpass", fs=sample_rate, output="sos")
            out += signal.sosfilt(sos, exc) * gain

        # Subtle rising steel singing harmonic
        freq_sweep = f0 + (f1 - f0) * (tn ** 1.15)
        phase = np.cumsum(2.0 * math.pi * freq_sweep / sample_rate)
        sing = (np.sin(phase) + 0.35 * np.sin(phase * 1.53)) * ring * (0.25 + 0.75 * np.abs(signal.sosfilt(signal.butter(2, 120.0, btype="lowpass", fs=sample_rate, output="sos"), np.abs(exc))))

        env = (1.0 - np.exp(-t / 0.006)) * (np.maximum(0.0, np.cos(tn * math.pi * 0.5)) ** 1.4)
        sig = (out + sing * max(0.5, float(np.std(out)))) * env
        peak = float(np.max(np.abs(sig)))
        if peak > 1e-6:
            sig = sig / peak * 0.88
        return ensure_stereo(sig.astype(np.float32)), {"source": "custom_plugin:blade_scrape_synth", "license": "CC0/Original"}
