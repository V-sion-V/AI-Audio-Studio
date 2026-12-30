"""Custom SourcePlugin: High-velocity stylized arrow aerodynamic Doppler zip & whip snap."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy import signal

from sfxforge.core.audio_utils import ensure_stereo
from sfxforge.core.plugin_base import ParamSpec, PluginKind, PluginMeta, SourcePlugin
from sfxforge.plugins.builtin.sources_synth import _pink_noise, _time_varying_bandpass


class ArrowSpeedZipSourcePlugin(SourcePlugin):
    """Generates a clean, ultra-fast stylized arrow departure/flyby Doppler streak with zero harsh static."""

    meta = PluginMeta(
        name="arrow_speed_zip",
        kind=PluginKind.SOURCE,
        category="custom_ranged",
        description="High-velocity stylized arrow Doppler swoosh + silky aerodynamic whistle + crisp whip release snap.",
        tags=["arrow", "bow", "speed", "zip", "doppler", "whoosh", "cartoon", "custom"],
        params=[
            ParamSpec("duration_ms", "float", 230.0, 40.0, 1200.0, 10.0, unit="ms", description="Streak duration"),
            ParamSpec("start_hz", "float", 3800.0, 900.0, 7500.0, 100.0, unit="Hz", description="Initial high-speed pitch"),
            ParamSpec("end_hz", "float", 680.0, 200.0, 3500.0, 50.0, unit="Hz", description="Doppler receding tail pitch"),
            ParamSpec("sweep_curve", "float", 1.8, 0.5, 4.0, 0.1, description="How rapidly pitch plunges (higher = faster feel)"),
            ParamSpec("whistle_mix", "float", 0.36, 0.0, 1.0, 0.05, description="Smooth aerodynamic fletching whistle blend"),
            ParamSpec("whip_snap", "float", 0.75, 0.0, 1.0, 0.05, description="Crisp release air-crack snap at start"),
            ParamSpec("resonance_q", "float", 3.2, 1.0, 8.0, 0.2, description="Air focus tightness"),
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
        rng = np.random.default_rng(seed + int(p.get("_variation_index", 0)) * 73)
        n = max(64, int(round(float(p["duration_ms"]) * sample_rate / 1000.0)))
        t = np.arange(n, dtype=np.float64) / float(sample_rate)
        tn = np.linspace(0.0, 1.0, n, dtype=np.float64)

        f0 = float(p["start_hz"]) * rng.uniform(0.96, 1.04)
        f1 = float(p["end_hz"]) * rng.uniform(0.96, 1.04)
        curve = float(p["sweep_curve"])

        # Rapid downward Doppler pitch trajectory
        freq_curve = f1 + (f0 - f1) * np.exp(-tn * curve * 2.1)

        # Smooth, non-scratchy aerodynamic air body (pink noise -> gentle lowpass -> swept bandpass)
        pink = _pink_noise(rng, n)
        sos_lp = signal.butter(2, 7200.0, btype="lowpass", fs=sample_rate, output="sos")
        silky_air = signal.sosfilt(sos_lp, pink).astype(np.float32)
        air_zip = _time_varying_bandpass(silky_air, sample_rate, freq_curve.astype(np.float32), q=float(p["resonance_q"]))

        # Smooth aerodynamic fletching Doppler whistle (clean sine + soft 2nd harmonic)
        whistle_amt = float(p["whistle_mix"])
        if whistle_amt > 0.01:
            w_freq = np.clip(freq_curve * 0.72, 240.0, 5200.0)
            phase = np.cumsum(2.0 * math.pi * w_freq / sample_rate)
            w_env = (1.0 - np.exp(-t / 0.008)) * np.exp(-tn * 2.6)
            whistle = (np.sin(phase) + 0.22 * np.sin(phase * 2.0)) * w_env * whistle_amt * 0.52
        else:
            whistle = np.zeros(n, dtype=np.float64)

        # Crisp supersonic air whip snap right at release (0-12ms)
        snap_amt = float(p["whip_snap"])
        if snap_amt > 0.01:
            sn = rng.standard_normal(n)
            sos_s = signal.butter(2, [950.0, 5400.0], btype="bandpass", fs=sample_rate, output="sos")
            snap = signal.sosfilt(sos_s, sn) * np.exp(-t / 0.0055) * (1.0 - np.exp(-t / 0.0005))
            snap /= max(1e-6, float(np.max(np.abs(snap))))
            snap_sig = snap * snap_amt * 0.85
        else:
            snap_sig = np.zeros(n, dtype=np.float64)

        env = (1.0 - np.exp(-t / 0.006)) * (np.maximum(0.0, np.cos(tn * math.pi * 0.5)) ** 1.65)
        sig = (air_zip.astype(np.float64) * 1.15 + whistle) * env + snap_sig
        # Final silky anti-harshness polish
        sos_out = signal.butter(2, 8200.0, btype="lowpass", fs=sample_rate, output="sos")
        sig = signal.sosfilt(sos_out, sig)

        peak = float(np.max(np.abs(sig)))
        if peak > 1e-6:
            sig = sig / peak * 0.90
        return ensure_stereo(sig.astype(np.float32)), {"source": "custom_plugin:arrow_speed_zip", "license": "CC0/Original"}
