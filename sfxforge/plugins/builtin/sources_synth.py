"""Built-in physical-modeling & procedural SourcePlugins tailored for game SFX."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
from scipy import signal

from sfxforge.core.audio_utils import apply_pan, ensure_stereo
from sfxforge.core.plugin_base import ParamSpec, PluginKind, PluginMeta, SourcePlugin


def _pink_noise(rng: np.random.Generator, n: int) -> np.ndarray:
    """Generate Voss-McCartney / spectral-shaped pink noise (1/f)."""
    white = rng.standard_normal(n).astype(np.float64)
    freqs = np.fft.rfftfreq(n)
    scale = np.ones_like(freqs)
    scale[1:] = 1.0 / np.sqrt(freqs[1:])
    pink = np.fft.irfft(np.fft.rfft(white) * scale, n=n)
    peak = np.max(np.abs(pink))
    if peak > 1e-8:
        pink /= peak
    return pink.astype(np.float32)


def _brown_noise(rng: np.random.Generator, n: int) -> np.ndarray:
    white = rng.standard_normal(n).astype(np.float64)
    brown = np.cumsum(white)
    brown -= np.mean(brown)
    # Remove ultra-low DC drift
    sos = signal.butter(2, 18.0, btype="highpass", fs=48000, output="sos")
    brown = signal.sosfilt(sos, brown)
    peak = np.max(np.abs(brown))
    if peak > 1e-8:
        brown /= peak
    return brown.astype(np.float32)


def _time_varying_bandpass(
    x: np.ndarray,
    sr: int,
    freq_curve: np.ndarray,
    q: float = 2.0,
    block_size: int = 128,
) -> np.ndarray:
    """Block-processed state-variable bandpass filter for smooth resonant sweeps."""
    n = len(x)
    out = np.zeros(n, dtype=np.float32)
    low = 0.0
    band = 0.0
    damp = 1.0 / max(0.5, float(q))
    nyq_limit = sr * 0.42
    # Sample-accurate Chamberlin SVF (fast enough in chunked Python or sub-stepped)
    # Use vectorized block IIR with overlap-add for high speed and crisp sweep
    hop = max(64, block_size // 2)
    win = np.hanning(block_size).astype(np.float32)
    norm = np.zeros(n + block_size, dtype=np.float32)
    acc = np.zeros(n + block_size, dtype=np.float32)
    x_pad = np.pad(x.astype(np.float32), (0, block_size))
    f_pad = np.pad(freq_curve.astype(np.float32), (0, block_size), mode="edge")

    for pos in range(0, n, hop):
        seg = x_pad[pos : pos + block_size]
        fc = float(np.clip(f_pad[pos + block_size // 2], 45.0, nyq_limit))
        w0 = 2.0 * math.pi * fc / sr
        alpha = math.sin(w0) / (2.0 * max(0.4, q))
        b0 = alpha
        b1 = 0.0
        b2 = -alpha
        a0 = 1.0 + alpha
        a1 = -2.0 * math.cos(w0)
        a2 = 1.0 - alpha
        b = np.array([b0 / a0, b1 / a0, b2 / a0], dtype=np.float64)
        a = np.array([1.0, a1 / a0, a2 / a0], dtype=np.float64)
        filt = signal.lfilter(b, a, seg).astype(np.float32)
        acc[pos : pos + block_size] += filt * win
        norm[pos : pos + block_size] += win

    valid = norm[:n] > 1e-6
    out[valid] = acc[:n][valid] / norm[:n][valid]
    return out


class WhooshSynthPlugin(SourcePlugin):
    """Aerodynamic whoosh & blade air-slice synthesizer (swords, arrows, staves, swings)."""

    meta = PluginMeta(
        name="whoosh_synth",
        kind=PluginKind.SOURCE,
        category="combat_motion",
        description="Synthesizes organic aerodynamic whooshes with sweeping resonant wind and optional steel blade edge whistle.",
        tags=["whoosh", "slash", "swing", "wind", "arrow", "sword"],
        params=[
            ParamSpec("duration_ms", "float", 360.0, 60.0, 4000.0, 10.0, unit="ms", description="Total swing length"),
            ParamSpec("peak_pos", "float", 0.45, 0.1, 0.9, 0.05, description="Normalized time of peak velocity"),
            ParamSpec("start_hz", "float", 220.0, 60.0, 4000.0, 20.0, unit="Hz", description="Initial sweep frequency"),
            ParamSpec("peak_hz", "float", 1650.0, 200.0, 9000.0, 50.0, unit="Hz", description="Apex sweep frequency"),
            ParamSpec("end_hz", "float", 320.0, 60.0, 4000.0, 20.0, unit="Hz", description="Tail sweep frequency"),
            ParamSpec("resonance_q", "float", 2.2, 0.5, 10.0, 0.1, description="Filter focus / air tightness"),
            ParamSpec("blade_edge", "float", 0.35, 0.0, 1.0, 0.05, description="High-frequency metallic steel air-slice amount"),
            ParamSpec("pan_sweep", "float", 0.4, -1.0, 1.0, 0.1, description="Stereo left-to-right motion intensity"),
            ParamSpec("weight", "float", 0.4, 0.0, 1.0, 0.05, description="Low-end heavy mass body amount"),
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
        rng = np.random.default_rng(seed + int(p.get("_variation_index", 0)) * 31)
        n = max(64, int(round(float(p["duration_ms"]) * sample_rate / 1000.0)))
        t = np.linspace(0.0, 1.0, n, dtype=np.float32)
        pk = float(np.clip(p["peak_pos"], 0.1, 0.9))

        # Asymmetric aerodynamic velocity envelope
        env = np.where(
            t < pk,
            np.maximum(0.0, np.sin((t / pk) * (math.pi / 2.0))) ** 1.6,
            np.maximum(0.0, np.cos(((t - pk) / max(1e-4, 1.0 - pk)) * (math.pi / 2.0))) ** 2.1,
        ).astype(np.float32)

        # Sweeping resonant frequency curve
        f_start, f_peak, f_end = float(p["start_hz"]), float(p["peak_hz"]), float(p["end_hz"])
        freq_curve = np.where(
            t < pk,
            f_start + (f_peak - f_start) * (np.maximum(0.0, t / pk) ** 1.5),
            f_peak + (f_end - f_peak) * (np.maximum(0.0, (t - pk) / max(1e-4, 1.0 - pk)) ** 0.9),
        )

        # Primary aerodynamic air turbulence (pink + white blend)
        pink = _pink_noise(rng, n)
        white = rng.standard_normal(n).astype(np.float32)
        air_src = 0.72 * pink + 0.28 * white
        whoosh_main = _time_varying_bandpass(air_src, sample_rate, freq_curve, q=float(p["resonance_q"]))

        # Heavy low-mid mass displacement
        weight = float(p["weight"])
        if weight > 0.01:
            low_curve = np.clip(freq_curve * 0.28, 70.0, 600.0)
            whoosh_low = _time_varying_bandpass(_brown_noise(rng, n), sample_rate, low_curve, q=1.1)
        else:
            whoosh_low = np.zeros(n, dtype=np.float32)

        # Steel blade high-frequency edge whistle (subtle Doppler whine)
        blade = float(p["blade_edge"])
        if blade > 0.01:
            edge_curve = np.clip(freq_curve * 2.6, 1200.0, 11000.0)
            edge_noise = _time_varying_bandpass(white, sample_rate, edge_curve, q=4.5)
            # Subtle harmonic shear tone
            inst_freq = np.clip(freq_curve * 1.9, 900.0, 6500.0)
            phase = np.cumsum(2.0 * math.pi * inst_freq / sample_rate)
            blade_tone = np.sin(phase).astype(np.float32) * (0.12 * env ** 2.2)
            edge_layer = (edge_noise * 0.8 + blade_tone) * blade
        else:
            edge_layer = np.zeros(n, dtype=np.float32)

        mono = (whoosh_main * 1.2 + whoosh_low * weight * 0.9 + edge_layer) * env
        peak = float(np.max(np.abs(mono)))
        if peak > 1e-6:
            mono = (mono / peak * 0.88).astype(np.float32)

        # Dynamic stereo pan sweep
        pan_amt = float(np.clip(p["pan_sweep"], -1.0, 1.0))
        pan_curve = pan_amt * (t * 2.0 - 1.0)
        angles = (pan_curve + 1.0) * (math.pi / 4.0)
        left = mono * (np.cos(angles) / math.cos(math.pi / 4.0))
        right = mono * (np.sin(angles) / math.cos(math.pi / 4.0))
        stereo = np.stack([left, right], axis=-1).astype(np.float32)
        return stereo, {"source": "procedural:whoosh_synth", "license": "CC0/Original"}


class MetallicModalSynthPlugin(SourcePlugin):
    """Physical modal synthesis for steel blades, sword parries, armor clangs, and chimes."""

    meta = PluginMeta(
        name="metallic_modal_synth",
        kind=PluginKind.SOURCE,
        category="combat_metal",
        description="Inharmonic modal resonator bank simulating steel sword strikes, parries, armor impacts, and blade scrapes.",
        tags=["metal", "sword", "parry", "armor", "clang", "steel", "bell"],
        params=[
            ParamSpec("duration_ms", "float", 950.0, 80.0, 5000.0, 20.0, unit="ms", description="Ring decay length"),
            ParamSpec("base_hz", "float", 520.0, 120.0, 3200.0, 10.0, unit="Hz", description="Primary blade fundamental"),
            ParamSpec("num_modes", "int", 22, 6, 40, 1, description="Number of resonant metallic modes"),
            ParamSpec("inharmonicity", "float", 1.38, 0.95, 2.2, 0.02, description="Stiff-bar inharmonic stretch"),
            ParamSpec("ring_decay_ms", "float", 480.0, 30.0, 3500.0, 10.0, unit="ms", description="Sustain ring decay"),
            ParamSpec("brightness", "float", 0.72, 0.1, 1.0, 0.05, description="High-frequency shimmer energy"),
            ParamSpec("strike_hardness", "float", 0.85, 0.1, 1.0, 0.05, description="Attack exciter crispness"),
            ParamSpec("scrape_ms", "float", 0.0, 0.0, 450.0, 10.0, unit="ms", description="Blade-on-blade sliding scrape duration (great for parries!)"),
            ParamSpec("chatter_hits", "int", 1, 1, 6, 1, description="Micro-bounce contacts during clash"),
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
        rng = np.random.default_rng(seed + int(p.get("_variation_index", 0)) * 53)
        n = max(128, int(round(float(p["duration_ms"]) * sample_rate / 1000.0)))
        t = np.arange(n, dtype=np.float64) / float(sample_rate)

        base_hz = float(p["base_hz"])
        num_modes = int(p["num_modes"])
        inharm = float(p["inharmonicity"])
        decay_sec = max(0.025, float(p["ring_decay_ms"]) / 1000.0)
        bright = float(p["brightness"])
        hardness = float(p["strike_hardness"])

        # Stiff bar / sword blade ratio progression with organic mode splitting (doublets -> natural metallic shimmer)
        ratios = [1.0, 1.58, 2.34, 2.76, 3.61, 4.42, 5.40, 6.28, 7.51, 8.93]
        while len(ratios) < num_modes:
            ratios.append(ratios[-1] * rng.uniform(1.12, 1.24))

        left = np.zeros(n, dtype=np.float64)
        right = np.zeros(n, dtype=np.float64)
        nyq = sample_rate * 0.46

        chatter = max(1, int(p["chatter_hits"]))
        hit_times = [0.0]
        for c in range(1, chatter):
            hit_times.append(c * rng.uniform(0.011, 0.028))

        for h_idx, h_t in enumerate(hit_times):
            h_amp = 1.0 if h_idx == 0 else (0.52 / h_idx)
            shift = int(round(h_t * sample_rate))
            if shift >= n:
                continue
            tl = t[: n - shift]
            for k in range(num_modes):
                r = ratios[k] ** inharm
                fk = base_hz * r * rng.uniform(0.985, 1.015)
                if fk >= nyq:
                    continue
                # Higher modes decay faster, controlled by brightness
                mode_tau = decay_sec / ((fk / base_hz) ** (0.85 - 0.38 * bright))
                mode_amp = h_amp * (1.0 / ((k + 1) ** (1.05 - 0.55 * bright))) * rng.uniform(0.65, 1.25)
                # Mode doublet for realistic sword shimmer/beating
                detune_hz = rng.uniform(1.5, 9.0) * (1.0 + 0.15 * k)
                phase1 = rng.uniform(0.0, 2.0 * math.pi)
                phase2 = rng.uniform(0.0, 2.0 * math.pi)
                env = np.exp(-tl / max(0.008, mode_tau)) * (1.0 - np.exp(-tl / (0.0004 + (1.0 - hardness) * 0.003)))
                osc_l = np.sin(2.0 * math.pi * fk * tl + phase1) + 0.45 * np.sin(2.0 * math.pi * (fk + detune_hz) * tl + phase2)
                osc_r = np.sin(2.0 * math.pi * (fk + detune_hz * 0.4) * tl + phase1 + 0.3) + 0.45 * np.sin(
                    2.0 * math.pi * (fk - detune_hz * 0.6) * tl + phase2
                )
                left[shift:] += osc_l * env * mode_amp
                right[shift:] += osc_r * env * mode_amp

        # Sharp metallic impact exciter transient (0-8ms)
        exc_len = min(n, int(sample_rate * (0.004 + (1.0 - hardness) * 0.010)))
        exc_noise = rng.standard_normal(exc_len)
        sos_hp = signal.butter(2, 1800.0 + hardness * 2500.0, btype="highpass", fs=sample_rate, output="sos")
        exc = signal.sosfilt(sos_hp, exc_noise) * np.exp(-np.arange(exc_len) / max(1.0, exc_len * 0.25))
        exc_gain = 1.6 * hardness * max(0.5, float(np.std(left[: min(n, 2400)])))
        left[:exc_len] += exc * exc_gain
        right[:exc_len] += exc * exc_gain

        # Optional blade-on-blade friction scrape (critical for sword parries!)
        scrape_ms = float(p["scrape_ms"])
        if scrape_ms > 5.0:
            s_len = min(n, int(round(scrape_ms * sample_rate / 1000.0)))
            st = np.linspace(0.0, 1.0, s_len, dtype=np.float32)
            scrape_env = (np.maximum(0.0, np.sin(st * math.pi)) ** 0.7) * np.exp(-st * 1.4)
            f_sweep = np.linspace(base_hz * 3.8, base_hz * 6.2, s_len)
            scrape_raw = rng.standard_normal(s_len).astype(np.float32)
            scrape_bp = _time_varying_bandpass(scrape_raw, sample_rate, f_sweep, q=7.5) * scrape_env
            s_scale = 0.55 * max(0.4, float(np.max(np.abs(left))))
            left[:s_len] += scrape_bp * s_scale
            right[:s_len] += scrape_bp * s_scale * 0.92

        stereo = np.stack([left, right], axis=-1).astype(np.float32)
        peak = float(np.max(np.abs(stereo)))
        if peak > 1e-6:
            stereo = (stereo / peak * 0.9).astype(np.float32)
        return stereo, {"source": "procedural:metallic_modal_synth", "license": "CC0/Original"}


class ImpactSubSynthPlugin(SourcePlugin):
    """Low-end physical impact punch, sub-drop weight, and blunt armor/shield thud."""

    meta = PluginMeta(
        name="impact_sub_synth",
        kind=PluginKind.SOURCE,
        category="combat_impact",
        description="Generates heavy sub-bass pitch-drop weight and mid-low physical knock for strikes, shields, and explosions.",
        tags=["impact", "sub", "punch", "thud", "hit", "boom"],
        params=[
            ParamSpec("duration_ms", "float", 280.0, 40.0, 2000.0, 10.0, unit="ms", description="Total sub decay"),
            ParamSpec("start_hz", "float", 135.0, 50.0, 400.0, 5.0, unit="Hz", description="Initial impact pitch"),
            ParamSpec("end_hz", "float", 38.0, 20.0, 120.0, 2.0, unit="Hz", description="Settled sub frequency"),
            ParamSpec("pitch_drop_ms", "float", 95.0, 10.0, 600.0, 5.0, unit="ms", description="Pitch sweep speed"),
            ParamSpec("body_knock", "float", 0.45, 0.0, 1.0, 0.05, description="Mid-low wooden/armor thump transient"),
            ParamSpec("drive", "float", 1.8, 1.0, 8.0, 0.2, description="Harmonic punch saturation"),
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
        rng = np.random.default_rng(seed + int(p.get("_variation_index", 0)) * 17)
        n = max(64, int(round(float(p["duration_ms"]) * sample_rate / 1000.0)))
        t = np.arange(n, dtype=np.float64) / float(sample_rate)

        f0 = float(p["start_hz"])
        f1 = float(p["end_hz"])
        tau_p = max(0.008, float(p["pitch_drop_ms"]) / 1000.0)
        freq = f1 + (f0 - f1) * np.exp(-t / tau_p)
        phase = np.cumsum(2.0 * math.pi * freq / sample_rate)

        amp_tau = max(0.02, (float(p["duration_ms"]) / 1000.0) * 0.36)
        env = (1.0 - np.exp(-t / 0.0012)) * np.exp(-t / amp_tau)
        sub = np.sin(phase) * env
        sub = np.tanh(sub * float(p["drive"])) / math.tanh(float(p["drive"]))

        knock_amt = float(p["body_knock"])
        if knock_amt > 0.01:
            k_noise = rng.standard_normal(n)
            sos = signal.butter(2, [140.0, 780.0], btype="bandpass", fs=sample_rate, output="sos")
            knock = signal.sosfilt(sos, k_noise) * np.exp(-t / 0.024)
            knock /= max(1e-6, float(np.max(np.abs(knock))))
            sig = sub + knock * knock_amt * 0.72
        else:
            sig = sub

        peak = float(np.max(np.abs(sig)))
        if peak > 1e-6:
            sig = sig / peak * 0.92
        return ensure_stereo(sig.astype(np.float32)), {"source": "procedural:impact_sub_synth", "license": "CC0/Original"}


class BowStringSynthPlugin(SourcePlugin):
    """Physical Karplus-Strong bowstring twang + wooden limb thump + arrow air release."""

    meta = PluginMeta(
        name="bow_string_synth",
        kind=PluginKind.SOURCE,
        category="combat_ranged",
        description="Simulates medieval longbow/crossbow release using Karplus-Strong plucked string, wooden riser knock, and arrow zip.",
        tags=["bow", "arrow", "archer", "twang", "string", "crossbow"],
        params=[
            ParamSpec("duration_ms", "float", 480.0, 120.0, 2000.0, 10.0, unit="ms", description="Total release duration"),
            ParamSpec("string_hz", "float", 118.0, 65.0, 320.0, 2.0, unit="Hz", description="Bowstring fundamental pitch"),
            ParamSpec("tension_drop", "float", 0.24, 0.0, 0.6, 0.02, description="Pitch drop as string releases tension"),
            ParamSpec("damping", "float", 0.965, 0.85, 0.996, 0.005, description="String sustain damping factor"),
            ParamSpec("wood_thump", "float", 0.65, 0.0, 1.0, 0.05, description="Wooden bow riser knock weight"),
            ParamSpec("arrow_zip", "float", 0.55, 0.0, 1.0, 0.05, description="High-velocity arrow fletching air rush"),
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
        rng = np.random.default_rng(seed + int(p.get("_variation_index", 0)) * 41)
        n = max(128, int(round(float(p["duration_ms"]) * sample_rate / 1000.0)))
        t = np.arange(n, dtype=np.float64) / float(sample_rate)

        f_base = float(p["string_hz"])
        drop = float(p["tension_drop"])
        damp = float(p["damping"])

        # Plucked Karplus-Strong delay line with slight initial pitch sharpening (high tension)
        period = max(24, int(round(sample_rate / (f_base * (1.0 + drop)))))
        buf = rng.standard_normal(period).astype(np.float64)
        # Soften exciter (leather glove / bowstring nock)
        buf = signal.lfilter([0.35, 0.35, 0.3], [1.0], buf)
        ks = np.zeros(n, dtype=np.float64)
        ptr = 0
        prev = 0.0
        for i in range(n):
            val = buf[ptr]
            ks[i] = val
            new_val = damp * 0.5 * (val + prev)
            prev = val
            buf[ptr] = new_val
            ptr = (ptr + 1) % period

        # Add tension-drop twang body harmonic
        twang_f = f_base * (1.0 + drop * np.exp(-t / 0.045))
        twang_phase = np.cumsum(2.0 * math.pi * twang_f / sample_rate)
        twang = (np.sin(twang_phase) + 0.45 * np.sin(2.0 * twang_phase) + 0.2 * np.sin(3.0 * twang_phase)) * np.exp(-t / 0.09)
        string_sig = (ks / max(1e-6, float(np.max(np.abs(ks))))) * 0.65 + twang * 0.45

        # Wooden bow limb thump
        wood_amt = float(p["wood_thump"])
        wood = (
            np.sin(2.0 * math.pi * 240.0 * t) * np.exp(-t / 0.022)
            + 0.5 * np.sin(2.0 * math.pi * 590.0 * t) * np.exp(-t / 0.012)
        ) * wood_amt

        # Leather snap + arrow fletching zip
        zip_amt = float(p["arrow_zip"])
        if zip_amt > 0.01:
            zip_len = min(n, int(sample_rate * 0.19))
            zt = np.linspace(0.0, 1.0, zip_len, dtype=np.float32)
            z_env = (np.maximum(0.0, np.sin(zt * math.pi)) ** 0.8) * np.exp(-zt * 2.2)
            z_curve = np.linspace(3800.0, 1100.0, zip_len)
            z_raw = rng.standard_normal(zip_len).astype(np.float32)
            z_sig = _time_varying_bandpass(z_raw, sample_rate, z_curve, q=2.6) * z_env
            z_sig /= max(1e-6, float(np.max(np.abs(z_sig))))
            arrow = np.zeros(n, dtype=np.float64)
            arrow[:zip_len] = z_sig * zip_amt * 0.75
        else:
            arrow = np.zeros(n, dtype=np.float64)

        sig = string_sig + wood * 0.55 + arrow
        peak = float(np.max(np.abs(sig)))
        if peak > 1e-6:
            sig = sig / peak * 0.90
        return ensure_stereo(sig.astype(np.float32)), {"source": "procedural:bow_string_synth", "license": "CC0/Original"}


class BlackpowderSynthPlugin(SourcePlugin):
    """Medieval arquebus / flintlock musket black-powder firearm generator."""

    meta = PluginMeta(
        name="blackpowder_synth",
        kind=PluginKind.SOURCE,
        category="combat_firearm",
        description="Multi-stage black-powder musket/arquebus shot: flintlock snap, supersonic crack, iron barrel boom, and rolling outdoor tail.",
        tags=["musket", "gun", "arquebus", "blackpowder", "firearm", "cannon"],
        params=[
            ParamSpec("duration_ms", "float", 1250.0, 300.0, 4000.0, 50.0, unit="ms", description="Total gunshot + tail duration"),
            ParamSpec("flint_delay_ms", "float", 22.0, 0.0, 90.0, 2.0, unit="ms", description="Flintlock pan ignition delay before blast"),
            ParamSpec("caliber_weight", "float", 0.72, 0.2, 1.0, 0.05, description="Barrel size & low-end boom weight (0.3 pistol, 0.7 musket, 1.0 blunderbuss)"),
            ParamSpec("crack_bite", "float", 0.85, 0.2, 1.0, 0.05, description="Initial supersonic muzzle crack intensity"),
            ParamSpec("outdoor_tail", "float", 0.6, 0.0, 1.0, 0.05, description="Rolling distant low-passed echo tail"),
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
        rng = np.random.default_rng(seed + int(p.get("_variation_index", 0)) * 71)
        n = max(256, int(round(float(p["duration_ms"]) * sample_rate / 1000.0)))
        flint_samp = min(n // 4, int(round(float(p["flint_delay_ms"]) * sample_rate / 1000.0)))
        weight = float(p["caliber_weight"])
        bite = float(p["crack_bite"])
        tail_amt = float(p["outdoor_tail"])

        out_l = np.zeros(n, dtype=np.float64)
        out_r = np.zeros(n, dtype=np.float64)

        # Stage 1: Flintlock mechanical hammer strike + flash pan fizz
        if flint_samp > 20:
            ft = np.arange(flint_samp, dtype=np.float64) / sample_rate
            click = (
                np.sin(2.0 * math.pi * 2400.0 * ft) * np.exp(-ft / 0.0025)
                + 0.6 * np.sin(2.0 * math.pi * 4900.0 * ft) * np.exp(-ft / 0.0018)
            ) * 0.28
            fizz = rng.standard_normal(flint_samp)
            sos_f = signal.butter(2, [3200.0, 9500.0], btype="bandpass", fs=sample_rate, output="sos")
            fizz = signal.sosfilt(sos_f, fizz) * (1.0 - np.exp(-ft / 0.005)) * 0.14
            out_l[:flint_samp] += click + fizz
            out_r[:flint_samp] += click + fizz

        # Stage 2 & 3: Main blast starting at flint_samp
        m = n - flint_samp
        t = np.arange(m, dtype=np.float64) / sample_rate

        # Supersonic muzzle crack (ultra-fast asymmetric spike)
        crack_noise = rng.standard_normal(m)
        sos_crack = signal.butter(2, 900.0, btype="highpass", fs=sample_rate, output="sos")
        crack = signal.sosfilt(sos_crack, crack_noise) * np.exp(-t / 0.011) * (1.0 - np.exp(-t / 0.0003))
        crack = np.tanh(crack * 3.5) * bite * 1.15

        # Dense black-powder explosion body + resonant iron barrel
        body_noise = _pink_noise(rng, m).astype(np.float64)
        sos_body = signal.butter(2, [95.0, 2600.0 - weight * 900.0], btype="bandpass", fs=sample_rate, output="sos")
        body = signal.sosfilt(sos_body, body_noise) * np.exp(-t / (0.065 + weight * 0.085))
        body = np.tanh(body * 2.4) * 1.1

        # Sub punch boom
        sub_f = (42.0 + (1.0 - weight) * 28.0) + 120.0 * np.exp(-t / 0.045)
        sub_phase = np.cumsum(2.0 * math.pi * sub_f / sample_rate)
        sub = np.sin(sub_phase) * np.exp(-t / (0.11 + weight * 0.12)) * (0.65 + 0.55 * weight)

        # Stage 4: Rolling outdoor lowpass-closing tail (decorrelated L/R for spatial breadth)
        if tail_amt > 0.01:
            t_norm = np.linspace(0.0, 1.0, m, dtype=np.float32)
            tail_cutoff = 1400.0 * np.exp(-t_norm * 3.4) + 160.0
            tail_l = _time_varying_bandpass(_pink_noise(rng, m), sample_rate, tail_cutoff, q=0.75)
            tail_r = _time_varying_bandpass(_pink_noise(rng, m), sample_rate, tail_cutoff * 0.96, q=0.75)
            tail_env = (1.0 - np.exp(-t / 0.035)) * np.exp(-t / (0.28 + tail_amt * 0.35))
            # Subtle outdoor terrain reflection rumble
            slap_delay = int(sample_rate * rng.uniform(0.055, 0.085))
            slap_l = np.zeros(m, dtype=np.float64)
            slap_r = np.zeros(m, dtype=np.float64)
            if slap_delay < m:
                slap_l[slap_delay:] = tail_l[: m - slap_delay] * tail_env[: m - slap_delay] * 0.45
                slap_r[slap_delay:] = tail_r[: m - slap_delay] * tail_env[: m - slap_delay] * 0.45
            tail_sig_l = (tail_l * tail_env + slap_l) * tail_amt * 0.62
            tail_sig_r = (tail_r * tail_env + slap_r) * tail_amt * 0.62
        else:
            tail_sig_l = np.zeros(m)
            tail_sig_r = np.zeros(m)

        out_l[flint_samp:] += crack + body + sub + tail_sig_l
        out_r[flint_samp:] += crack * 0.96 + body + sub + tail_sig_r

        stereo = np.stack([out_l, out_r], axis=-1).astype(np.float32)
        peak = float(np.max(np.abs(stereo)))
        if peak > 1e-6:
            stereo = (stereo / peak * 0.92).astype(np.float32)
        return stereo, {"source": "procedural:blackpowder_synth", "license": "CC0/Original"}


class MagicArcaneSynthPlugin(SourcePlugin):
    """Fantasy spellcasting synthesizer (Mage fire/arcane/frost & Priest holy healing)."""

    meta = PluginMeta(
        name="magic_arcane_synth",
        kind=PluginKind.SOURCE,
        category="fantasy_magic",
        description="Synthesizes fantasy spells: fire/arcane surge, crystalline frost, warm angelic holy heal, or dark void.",
        tags=["magic", "spell", "mage", "fireball", "priest", "heal", "holy", "arcane"],
        params=[
            ParamSpec("style", "choice", "fire_arcane", choices=["fire_arcane", "holy_heal", "frost_crystal", "dark_void"], description="Magical school timbre"),
            ParamSpec("duration_ms", "float", 1300.0, 200.0, 6000.0, 50.0, unit="ms", description="Spell duration"),
            ParamSpec("root_hz", "float", 261.63, 65.0, 1200.0, 5.0, unit="Hz", description="Harmonic root pitch (261.63 = C4)"),
            ParamSpec("shimmer", "float", 0.7, 0.0, 1.0, 0.05, description="Crystalline sparkle / harmonic chimes amount"),
            ParamSpec("energy_sweep", "float", 0.65, 0.0, 1.0, 0.05, description="Ethereal wind / plasma vortex sweep amount"),
            ParamSpec("bloom_pos", "float", 0.4, 0.1, 0.85, 0.05, description="Normalized time of spell climax"),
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
        rng = np.random.default_rng(seed + int(p.get("_variation_index", 0)) * 89)
        style = str(p["style"])
        n = max(256, int(round(float(p["duration_ms"]) * sample_rate / 1000.0)))
        t = np.arange(n, dtype=np.float64) / float(sample_rate)
        tn = np.linspace(0.0, 1.0, n, dtype=np.float64)
        root = float(p["root_hz"])
        shimmer = float(p["shimmer"])
        sweep = float(p["energy_sweep"])
        bloom = float(np.clip(p["bloom_pos"], 0.1, 0.85))

        env_main = np.where(
            tn < bloom,
            (tn / bloom) ** 1.4,
            np.exp(-((tn - bloom) / max(0.08, 1.0 - bloom)) * 3.2),
        )
        left = np.zeros(n, dtype=np.float64)
        right = np.zeros(n, dtype=np.float64)

        if style == "holy_heal":
            # Warm major-9th sacred choir/pad + ascending angelic bell-harp arpeggio
            chord_ratios = [1.0, 1.25, 1.5, 1.875, 2.0, 2.25, 3.0]
            for idx, r in enumerate(chord_ratios):
                f = root * r
                det = rng.uniform(0.6, 2.4)
                lfo = 1.0 + 0.004 * np.sin(2.0 * math.pi * rng.uniform(3.2, 5.4) * t)
                ph_l = np.cumsum(2.0 * math.pi * (f * lfo) / sample_rate)
                ph_r = np.cumsum(2.0 * math.pi * ((f + det) * lfo) / sample_rate)
                w = (0.55 if idx < 3 else 0.28) * (1.0 - np.exp(-t / (0.08 + idx * 0.04)))
                left += np.sin(ph_l) * env_main * w
                right += np.sin(ph_r) * env_main * w

            # Ascending holy harp/chime sparkles
            if shimmer > 0.01:
                pentatonic = [2.0, 2.25, 2.5, 3.0, 3.375, 4.0, 4.5, 5.0, 6.0]
                num_chimes = int(8 + shimmer * 12)
                for c in range(num_chimes):
                    start_s = int((0.04 + 0.58 * (c / max(1, num_chimes))) * n)
                    if start_s >= n - 32:
                        continue
                    cf = root * pentatonic[c % len(pentatonic)] * rng.uniform(0.997, 1.003)
                    ct = t[: n - start_s]
                    c_env = (1.0 - np.exp(-ct / 0.003)) * np.exp(-ct / rng.uniform(0.18, 0.45))
                    bell = np.sin(2.0 * math.pi * cf * ct) + 0.25 * np.sin(2.0 * math.pi * cf * 2.0 * ct) * np.exp(-ct / 0.08)
                    pan = rng.uniform(-0.7, 0.7)
                    c_st = apply_pan((bell * c_env * 0.24 * shimmer).astype(np.float32), pan)
                    left[start_s:] += c_st[:, 0]
                    right[start_s:] += c_st[:, 1]

            # Warm airy uplift breath
            if sweep > 0.01:
                f_curve = (600.0 + 2400.0 * (tn ** 1.2)).astype(np.float32)
                air_l = _time_varying_bandpass(_pink_noise(rng, n), sample_rate, f_curve, q=1.8)
                air_r = _time_varying_bandpass(_pink_noise(rng, n), sample_rate, f_curve * 1.03, q=1.8)
                left += air_l * env_main * sweep * 0.35
                right += air_r * env_main * sweep * 0.35

        elif style == "fire_arcane":
            # Rising arcane plasma vortex + FM ignition bloom + bright fire crackle
            pitch_rise = root * (0.65 + 1.45 * (tn ** 1.35))
            mod = np.sin(2.0 * math.pi * (pitch_rise * 1.5) * t) * (2.5 * env_main)
            ph = np.cumsum(2.0 * math.pi * pitch_rise / sample_rate)
            fm_core = np.sin(ph + mod) * env_main * 0.55
            left += fm_core
            right += np.sin(ph * 1.004 + mod * 0.95) * env_main * 0.55

            # Sweeping fiery vortex noise
            if sweep > 0.01:
                f_curve = np.where(
                    tn < bloom,
                    280.0 + 2800.0 * ((tn / bloom) ** 1.6),
                    3080.0 * np.exp(-((tn - bloom) / max(0.1, 1.0 - bloom)) * 2.2) + 260.0,
                ).astype(np.float32)
                vort_l = _time_varying_bandpass(_pink_noise(rng, n), sample_rate, f_curve, q=1.9)
                vort_r = _time_varying_bandpass(_pink_noise(rng, n), sample_rate, f_curve * 0.95, q=1.9)
                left += vort_l * env_main * sweep * 1.25
                right += vort_r * env_main * sweep * 1.25

            # Arcane spark shimmer
            if shimmer > 0.01:
                num_sparks = int(14 + shimmer * 22)
                for _ in range(num_sparks):
                    s0 = int(rng.uniform(0.05, 0.78) * n)
                    slen = min(n - s0, int(sample_rate * rng.uniform(0.012, 0.055)))
                    if slen < 16:
                        continue
                    st = np.arange(slen) / sample_rate
                    sfreq = rng.uniform(1800.0, 6200.0)
                    sp = np.sin(2.0 * math.pi * sfreq * st) * np.exp(-st / 0.015) * shimmer * 0.22
                    pan = rng.uniform(-0.8, 0.8)
                    c_st = apply_pan(sp.astype(np.float32), pan)
                    left[s0 : s0 + slen] += c_st[:, 0]
                    right[s0 : s0 + slen] += c_st[:, 1]

        elif style == "frost_crystal":
            ratios = [2.0, 2.756, 4.12, 5.404, 6.89, 8.32]
            for r in ratios:
                f = root * r
                env = env_main * np.exp(-tn * rng.uniform(1.0, 2.5))
                left += np.sin(2.0 * math.pi * f * t) * env * 0.25
                right += np.sin(2.0 * math.pi * (f + rng.uniform(2.0, 8.0)) * t) * env * 0.25
            f_curve = (1800.0 + 4500.0 * env_main).astype(np.float32)
            ice = _time_varying_bandpass(rng.standard_normal(n).astype(np.float32), sample_rate, f_curve, q=4.2)
            left += ice * env_main * sweep * 0.6
            right += ice * env_main * sweep * 0.6

        else:  # dark_void
            ratios = [0.5, 0.707, 1.0, 1.059, 1.414]
            for r in ratios:
                f = root * r * (1.0 - 0.18 * tn)
                ph = np.cumsum(2.0 * math.pi * f / sample_rate)
                left += np.sin(ph) * env_main * 0.35
                right += np.sin(ph * 1.006) * env_main * 0.35
            f_curve = (900.0 * (1.0 - 0.7 * tn) + 120.0).astype(np.float32)
            void_n = _time_varying_bandpass(_brown_noise(rng, n), sample_rate, f_curve, q=2.5)
            left += void_n * env_main * sweep * 0.8
            right += void_n * env_main * sweep * 0.8

        stereo = np.stack([left, right], axis=-1).astype(np.float32)
        peak = float(np.max(np.abs(stereo)))
        if peak > 1e-6:
            stereo = (stereo / peak * 0.88).astype(np.float32)
        return stereo, {"source": f"procedural:magic_arcane_synth({style})", "license": "CC0/Original"}


class NoiseTextureSynthPlugin(SourcePlugin):
    """Granular crackle, sparks, debris, fire hiss, and armor rattle texture synthesizer."""

    meta = PluginMeta(
        name="noise_texture_synth",
        kind=PluginKind.SOURCE,
        category="texture_foley",
        description="Generates colored noise and stochastic impulse crackles for fire sparks, stone debris, leather/cloth rustle, and ambient beds.",
        tags=["noise", "crackle", "sparks", "fire", "debris", "stone", "texture"],
        params=[
            ParamSpec("duration_ms", "float", 750.0, 50.0, 10000.0, 20.0, unit="ms", description="Texture duration"),
            ParamSpec("color", "choice", "pink", choices=["white", "pink", "brown"], description="Base noise spectrum"),
            ParamSpec("crackle_density", "float", 35.0, 0.0, 200.0, 5.0, unit="hits/s", description="Impulse crackle/debris density"),
            ParamSpec("band_low_hz", "float", 300.0, 30.0, 8000.0, 50.0, unit="Hz", description="Lower frequency bound"),
            ParamSpec("band_high_hz", "float", 6500.0, 200.0, 18000.0, 100.0, unit="Hz", description="Upper frequency bound"),
            ParamSpec("attack_ms", "float", 25.0, 1.0, 2000.0, 5.0, unit="ms", description="Envelope attack"),
            ParamSpec("decay_ms", "float", 420.0, 20.0, 8000.0, 20.0, unit="ms", description="Envelope decay"),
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
        rng = np.random.default_rng(seed + int(p.get("_variation_index", 0)) * 113)
        n = max(64, int(round(float(p["duration_ms"]) * sample_rate / 1000.0)))
        t = np.arange(n, dtype=np.float32) / float(sample_rate)

        color = str(p["color"])
        if color == "pink":
            base_l, base_r = _pink_noise(rng, n), _pink_noise(rng, n)
        elif color == "brown":
            base_l, base_r = _brown_noise(rng, n), _brown_noise(rng, n)
        else:
            base_l = rng.standard_normal(n).astype(np.float32)
            base_r = rng.standard_normal(n).astype(np.float32)

        # Stochastic crackles/sparks/gravel impacts
        density = float(p["crackle_density"])
        if density > 0.1:
            num_pops = int(density * (float(p["duration_ms"]) / 1000.0))
            for _ in range(num_pops):
                pos = int(rng.integers(0, max(1, n - 64)))
                plen = min(n - pos, int(sample_rate * rng.uniform(0.002, 0.014)))
                pt = np.arange(plen, dtype=np.float32) / sample_rate
                amp = float(rng.uniform(0.35, 1.4))
                pop = rng.standard_normal(plen).astype(np.float32) * np.exp(-pt / max(0.0008, plen / (sample_rate * 3.5))) * amp
                pan = float(rng.uniform(-0.75, 0.75))
                st = apply_pan(pop, pan)
                base_l[pos : pos + plen] += st[:, 0]
                base_r[pos : pos + plen] += st[:, 1]

        lo = float(np.clip(p["band_low_hz"], 25.0, sample_rate * 0.44))
        hi = float(np.clip(p["band_high_hz"], lo + 50.0, sample_rate * 0.47))
        sos = signal.butter(2, [lo, hi], btype="bandpass", fs=sample_rate, output="sos")
        fl = signal.sosfilt(sos, base_l).astype(np.float32)
        fr = signal.sosfilt(sos, base_r).astype(np.float32)

        att = max(0.001, float(p["attack_ms"]) / 1000.0)
        dec = max(0.015, float(p["decay_ms"]) / 1000.0)
        env = (1.0 - np.exp(-t / att)) * np.exp(-np.maximum(0.0, t - att * 0.6) / dec)

        stereo = np.stack([fl * env, fr * env], axis=-1).astype(np.float32)
        peak = float(np.max(np.abs(stereo)))
        if peak > 1e-6:
            stereo = (stereo / peak * 0.85).astype(np.float32)
        return stereo, {"source": f"procedural:noise_texture_synth({color})", "license": "CC0/Original"}
