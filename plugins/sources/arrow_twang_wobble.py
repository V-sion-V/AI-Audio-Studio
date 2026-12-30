"""Custom SourcePlugin: Stylized cartoon/action arrow shaft impact wobble & elastic wooden twang."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy import signal

from sfxforge.core.audio_utils import ensure_stereo
from sfxforge.core.plugin_base import ParamSpec, PluginKind, PluginMeta, SourcePlugin


class ArrowTwangWobbleSourcePlugin(SourcePlugin):
    """Simulates the iconic stylized wooden arrow shaft wobble ('thwack-boioioing!') after a high-speed hit."""

    meta = PluginMeta(
        name="arrow_twang_wobble",
        kind=PluginKind.SOURCE,
        category="custom_ranged",
        description="Clean stylized wooden arrow embed knock + accelerating elastic shaft wobble (cartoon/action archery impact).",
        tags=["arrow", "bow", "impact", "wobble", "twang", "wood", "cartoon", "custom"],
        params=[
            ParamSpec("duration_ms", "float", 300.0, 80.0, 1200.0, 10.0, unit="ms", description="Total shaft vibration length"),
            ParamSpec("base_hz", "float", 175.0, 80.0, 480.0, 5.0, unit="Hz", description="Wooden shaft resonant fundamental"),
            ParamSpec("pitch_rise", "float", 0.22, -0.3, 0.6, 0.02, description="Pitch rise as oscillation tightens"),
            ParamSpec("wobble_hz_start", "float", 18.0, 6.0, 40.0, 1.0, unit="Hz", description="Initial shaft flex flutter rate"),
            ParamSpec("wobble_hz_end", "float", 32.0, 8.0, 60.0, 1.0, unit="Hz", description="Ending tightened flutter rate"),
            ParamSpec("wobble_depth", "float", 0.62, 0.0, 1.0, 0.05, description="Cartoon elastic wobble intensity"),
            ParamSpec("wood_knock", "float", 0.78, 0.0, 1.0, 0.05, description="Initial crisp wooden embed knock"),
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
        rng = np.random.default_rng(seed + int(p.get("_variation_index", 0)) * 59)
        n = max(64, int(round(float(p["duration_ms"]) * sample_rate / 1000.0)))
        t = np.arange(n, dtype=np.float64) / float(sample_rate)
        tn = np.linspace(0.0, 1.0, n, dtype=np.float64)

        f0 = float(p["base_hz"]) * rng.uniform(0.97, 1.03)
        rise = float(p["pitch_rise"])
        w0, w1 = float(p["wobble_hz_start"]), float(p["wobble_hz_end"])
        w_depth = float(p["wobble_depth"])

        # Accelerating cantilever flex wobble LFO
        w_freq = w0 + (w1 - w0) * (tn ** 1.2)
        w_phase = np.cumsum(2.0 * math.pi * w_freq / sample_rate)
        wobble_am = 1.0 - w_depth * 0.5 + w_depth * 0.5 * np.cos(w_phase)
        wobble_fm = 1.0 + 0.085 * w_depth * np.sin(w_phase) * np.exp(-tn * 2.2)

        # Clean damped wooden shaft harmonics (warm wood, zero harsh highs)
        f_inst = f0 * (1.0 + rise * (1.0 - np.exp(-tn * 2.8))) * wobble_fm
        ph = np.cumsum(2.0 * math.pi * f_inst / sample_rate)
        tau = max(0.035, (float(p["duration_ms"]) / 1000.0) * 0.38)
        env = (1.0 - np.exp(-t / 0.0018)) * np.exp(-t / tau)
        shaft = (
            1.0 * np.sin(ph)
            + 0.42 * np.sin(ph * 2.02) * np.exp(-t / (tau * 0.65))
            + 0.22 * np.sin(ph * 3.18) * np.exp(-t / (tau * 0.38))
        ) * env * wobble_am

        # Crisp wooden arrow-head embed knock at 0-16ms
        knock_amt = float(p["wood_knock"])
        if knock_amt > 0.01:
            kn = rng.standard_normal(n)
            sos = signal.butter(2, [280.0, 2200.0], btype="bandpass", fs=sample_rate, output="sos")
            knock = signal.sosfilt(sos, kn) * np.exp(-t / 0.0085)
            knock /= max(1e-6, float(np.max(np.abs(knock))))
            # Add warm hollow wood thock mode
            thock = np.sin(2.0 * math.pi * (f0 * 1.95) * t) * np.exp(-t / 0.014)
            sig = shaft * 0.85 + (knock * 0.65 + thock * 0.55) * knock_amt
        else:
            sig = shaft

        peak = float(np.max(np.abs(sig)))
        if peak > 1e-6:
            sig = sig / peak * 0.90
        return ensure_stereo(sig.astype(np.float32)), {"source": "custom_plugin:arrow_twang_wobble", "license": "CC0/Original"}
