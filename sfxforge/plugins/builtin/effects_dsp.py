"""Built-in DSP EffectPlugins (EQ, Transient Shaper, Compressor, Saturation, Reverb, Shimmer, Pitch, VST3 bridge)."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy import signal

from sfxforge.core.audio_utils import (
    apply_fades,
    db_to_linear,
    ensure_stereo,
    remove_dc_offset,
    soft_true_peak_limit,
    trim_trailing_silence,
    varispeed_pitch,
)
from sfxforge.core.plugin_base import EffectPlugin, ParamSpec, PluginKind, PluginMeta


def _biquad_coeffs(filter_type: str, sr: int, freq_hz: float, q: float, gain_db: float) -> tuple[np.ndarray, np.ndarray]:
    """Robert Bristow-Johnson Audio EQ Cookbook exact biquad coefficients."""
    fc = float(np.clip(freq_hz, 20.0, sr * 0.46))
    q = max(0.25, float(q))
    w0 = 2.0 * math.pi * fc / sr
    cos_w0 = math.cos(w0)
    sin_w0 = math.sin(w0)
    alpha = sin_w0 / (2.0 * q)
    a_amp = 10.0 ** (gain_db / 40.0)

    if filter_type == "highpass":
        b0 = (1.0 + cos_w0) / 2.0
        b1 = -(1.0 + cos_w0)
        b2 = (1.0 + cos_w0) / 2.0
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha
    elif filter_type == "lowpass":
        b0 = (1.0 - cos_w0) / 2.0
        b1 = 1.0 - cos_w0
        b2 = (1.0 - cos_w0) / 2.0
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha
    elif filter_type == "bandpass":
        b0 = alpha
        b1 = 0.0
        b2 = -alpha
        a0 = 1.0 + alpha
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha
    elif filter_type == "peak":
        b0 = 1.0 + alpha * a_amp
        b1 = -2.0 * cos_w0
        b2 = 1.0 - alpha * a_amp
        a0 = 1.0 + alpha / a_amp
        a1 = -2.0 * cos_w0
        a2 = 1.0 - alpha / a_amp
    elif filter_type == "lowshelf":
        sq = 2.0 * math.sqrt(a_amp) * alpha
        b0 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cos_w0 + sq)
        b1 = 2.0 * a_amp * ((a_amp - 1.0) - (a_amp + 1.0) * cos_w0)
        b2 = a_amp * ((a_amp + 1.0) - (a_amp - 1.0) * cos_w0 - sq)
        a0 = (a_amp + 1.0) + (a_amp - 1.0) * cos_w0 + sq
        a1 = -2.0 * ((a_amp - 1.0) + (a_amp + 1.0) * cos_w0)
        a2 = (a_amp + 1.0) + (a_amp - 1.0) * cos_w0 - sq
    elif filter_type == "highshelf":
        sq = 2.0 * math.sqrt(a_amp) * alpha
        b0 = a_amp * ((a_amp + 1.0) + (a_amp - 1.0) * cos_w0 + sq)
        b1 = -2.0 * a_amp * ((a_amp - 1.0) + (a_amp + 1.0) * cos_w0)
        b2 = a_amp * ((a_amp + 1.0) + (a_amp - 1.0) * cos_w0 - sq)
        a0 = (a_amp + 1.0) - (a_amp - 1.0) * cos_w0 + sq
        a1 = 2.0 * ((a_amp - 1.0) - (a_amp + 1.0) * cos_w0)
        a2 = (a_amp + 1.0) - (a_amp - 1.0) * cos_w0 - sq
    else:
        raise ValueError(f"Unsupported filter_type: {filter_type}")

    return np.array([b0 / a0, b1 / a0, b2 / a0], dtype=np.float64), np.array([1.0, a1 / a0, a2 / a0], dtype=np.float64)


class EQFilterEffect(EffectPlugin):
    """Surgical parametric & shelving biquad EQ."""

    meta = PluginMeta(
        name="eq_filter",
        kind=PluginKind.EFFECT,
        category="eq_filter",
        description="Biquad EQ supporting highpass, lowpass, bandpass, peak bell, lowshelf, and highshelf.",
        params=[
            ParamSpec("filter_type", "choice", "highpass", choices=["highpass", "lowpass", "bandpass", "peak", "lowshelf", "highshelf"]),
            ParamSpec("freq_hz", "float", 120.0, 25.0, 18000.0, 10.0, unit="Hz"),
            ParamSpec("q", "float", 0.707, 0.25, 12.0, 0.1),
            ParamSpec("gain_db", "float", 0.0, -24.0, 24.0, 0.5, unit="dB"),
            ParamSpec("passes", "int", 1, 1, 2, 1, description="Filter slope passes (1=12dB/oct, 2=24dB/oct)"),
        ],
    )

    def process(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> np.ndarray:
        p = self.meta.resolve_params(params)
        buf = ensure_stereo(audio).astype(np.float64)
        b, a = _biquad_coeffs(str(p["filter_type"]), sample_rate, float(p["freq_hz"]), float(p["q"]), float(p["gain_db"]))
        for _ in range(max(1, int(p["passes"]))):
            buf = signal.lfilter(b, a, buf, axis=0)
        return buf.astype(np.float32)


class TransientShaperEffect(EffectPlugin):
    """Dual-envelope attack/sustain transient shaper for crisp game SFX punch."""

    meta = PluginMeta(
        name="transient_shaper",
        kind=PluginKind.EFFECT,
        category="dynamics",
        description="Shapes impact punch (attack) and ring/body tail (sustain) via dual-speed envelope detection.",
        params=[
            ParamSpec("attack", "float", 0.35, -1.0, 1.0, 0.05, description="Positive sharpens punch, negative softens attack"),
            ParamSpec("sustain", "float", 0.0, -1.0, 1.0, 0.05, description="Positive extends body, negative tightens tail"),
            ParamSpec("fast_ms", "float", 3.5, 0.5, 15.0, 0.5, unit="ms"),
            ParamSpec("slow_ms", "float", 42.0, 15.0, 180.0, 5.0, unit="ms"),
        ],
    )

    def process(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> np.ndarray:
        p = self.meta.resolve_params(params)
        buf = ensure_stereo(audio)
        mag = np.max(np.abs(buf), axis=1).astype(np.float64)

        def _env(x: np.ndarray, ms: float) -> np.ndarray:
            a = math.exp(-1.0 / max(1.0, ms * sample_rate / 1000.0))
            return signal.lfilter([1.0 - a], [1.0, -a], x)

        env_fast = _env(mag, float(p["fast_ms"]))
        env_slow = _env(mag, float(p["slow_ms"]))
        diff = env_fast - env_slow

        att = float(p["attack"])
        sus = float(p["sustain"])
        att_env = np.maximum(0.0, diff) / (env_slow + 0.025)
        sus_env = np.maximum(0.0, -diff) / (env_slow + 0.025)

        gain_db = np.clip(att * 9.0 * np.tanh(att_env * 2.2) + sus * 8.0 * np.tanh(sus_env * 2.0), -14.0, 14.0)
        gain_lin = (10.0 ** (gain_db / 20.0)).astype(np.float32)
        return (buf * gain_lin[:, None]).astype(np.float32)


class CompressorEffect(EffectPlugin):
    """Feed-forward glue dynamics compressor for fusing multi-layer SFX."""

    meta = PluginMeta(
        name="compressor",
        kind=PluginKind.EFFECT,
        category="dynamics",
        description="Smooth feed-forward compressor to glue layered SFX tracks together.",
        params=[
            ParamSpec("threshold_db", "float", -14.0, -45.0, 0.0, 1.0, unit="dB"),
            ParamSpec("ratio", "float", 3.2, 1.0, 20.0, 0.2),
            ParamSpec("attack_ms", "float", 8.0, 0.5, 80.0, 0.5, unit="ms"),
            ParamSpec("release_ms", "float", 85.0, 10.0, 600.0, 5.0, unit="ms"),
            ParamSpec("makeup_db", "float", 2.0, -12.0, 24.0, 0.5, unit="dB"),
        ],
    )

    def process(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> np.ndarray:
        p = self.meta.resolve_params(params)
        buf = ensure_stereo(audio)
        thresh = float(p["threshold_db"])
        ratio = max(1.0, float(p["ratio"]))
        att_a = math.exp(-1.0 / max(1.0, float(p["attack_ms"]) * sample_rate / 1000.0))
        rel_a = math.exp(-1.0 / max(1.0, float(p["release_ms"]) * sample_rate / 1000.0))

        peak_env = np.max(np.abs(buf), axis=1).astype(np.float64)
        env = np.empty(len(peak_env), dtype=np.float64)
        cur = 0.0
        for i in range(len(peak_env)):
            x = peak_env[i]
            if x > cur:
                cur = att_a * cur + (1.0 - att_a) * x
            else:
                cur = rel_a * cur + (1.0 - rel_a) * x
            env[i] = cur

        env_db = 20.0 * np.log10(np.maximum(env, 1e-7))
        over = np.maximum(0.0, env_db - thresh)
        gr_db = -over * (1.0 - 1.0 / ratio)
        gain = (10.0 ** ((gr_db + float(p["makeup_db"])) / 20.0)).astype(np.float32)
        return (buf * gain[:, None]).astype(np.float32)


class SaturationEffect(EffectPlugin):
    """Harmonic saturation / distortion waveshaper (adds bite, grit, and perceived loudness)."""

    meta = PluginMeta(
        name="saturation",
        kind=PluginKind.EFFECT,
        category="distortion",
        description="Adds analog-style harmonic saturation (tanh, tube asymmetric, or hard clip).",
        params=[
            ParamSpec("mode", "choice", "tanh", choices=["tanh", "tube_asym", "hard_clip"]),
            ParamSpec("drive_db", "float", 6.0, 0.0, 30.0, 0.5, unit="dB"),
            ParamSpec("mix", "float", 0.65, 0.0, 1.0, 0.05),
        ],
    )

    def process(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> np.ndarray:
        p = self.meta.resolve_params(params)
        dry = ensure_stereo(audio)
        drive = db_to_linear(float(p["drive_db"]))
        driven = dry * drive
        mode = str(p["mode"])
        if mode == "tube_asym":
            wet = np.where(driven >= 0.0, np.tanh(driven * 1.15), np.tanh(driven * 0.85)) / max(1.0, math.tanh(drive))
        elif mode == "hard_clip":
            wet = np.clip(driven, -0.85, 0.85)
        else:
            wet = np.tanh(driven) / max(0.2, math.tanh(drive))
        mix = float(np.clip(p["mix"], 0.0, 1.0))
        return (dry * (1.0 - mix) + wet * mix).astype(np.float32)


class ReverbConvEffect(EffectPlugin):
    """Synthetic impulse convolution reverb / body resonator (kept dry-friendly for game SFX)."""

    meta = PluginMeta(
        name="reverb_conv",
        kind=PluginKind.EFFECT,
        category="space",
        description="Convolution space & resonant body effect (tight room, stone hall, cathedral, metal/wood body).",
        params=[
            ParamSpec("preset", "choice", "tight_room", choices=["tight_room", "stone_hall", "cathedral", "metal_body", "wood_body"]),
            ParamSpec("decay_ms", "float", 420.0, 40.0, 4000.0, 20.0, unit="ms"),
            ParamSpec("pre_delay_ms", "float", 8.0, 0.0, 120.0, 2.0, unit="ms"),
            ParamSpec("damping_hz", "float", 4800.0, 600.0, 16000.0, 200.0, unit="Hz"),
            ParamSpec("mix", "float", 0.18, 0.0, 1.0, 0.02, description="Dry/wet mix (keep low for 3D game SFX!)"),
        ],
    )

    def process(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> np.ndarray:
        p = self.meta.resolve_params(params)
        dry = ensure_stereo(audio)
        mix = float(np.clip(p["mix"], 0.0, 1.0))
        if mix < 1e-4 or len(dry) == 0:
            return dry

        preset = str(p["preset"])
        decay_s = float(p["decay_ms"]) / 1000.0
        ir_len = max(64, int(round(decay_s * sample_rate * 1.35)))
        rng = np.random.default_rng(4242)
        t = np.arange(ir_len, dtype=np.float64) / sample_rate

        ir_l = rng.standard_normal(ir_len) * np.exp(-t / max(0.02, decay_s * 0.35))
        ir_r = rng.standard_normal(ir_len) * np.exp(-t / max(0.02, decay_s * 0.35))

        if preset == "metal_body":
            for f in (640.0, 1180.0, 2340.0, 3890.0):
                ir_l += 0.35 * np.sin(2.0 * math.pi * f * t) * np.exp(-t / max(0.02, decay_s * 0.4))
                ir_r += 0.35 * np.sin(2.0 * math.pi * (f * 1.01) * t) * np.exp(-t / max(0.02, decay_s * 0.4))
        elif preset == "wood_body":
            for f in (210.0, 440.0, 890.0):
                ir_l += 0.4 * np.sin(2.0 * math.pi * f * t) * np.exp(-t / max(0.015, decay_s * 0.25))
                ir_r += 0.4 * np.sin(2.0 * math.pi * (f * 0.99) * t) * np.exp(-t / max(0.015, decay_s * 0.25))
        elif preset in ("stone_hall", "cathedral"):
            # Add distinct early stone reflections
            for ms, g in ((14, 0.7), (27, 0.55), (43, 0.42), (69, 0.3)):
                idx = int(ms * sample_rate / 1000.0)
                if idx < ir_len:
                    ir_l[idx] += g
                    ir_r[min(ir_len - 1, idx + int(0.004 * sample_rate))] += g * 0.95

        damp_hz = float(np.clip(p["damping_hz"], 300.0, sample_rate * 0.45))
        sos_lp = signal.butter(2, damp_hz, btype="lowpass", fs=sample_rate, output="sos")
        ir_l = signal.sosfilt(sos_lp, ir_l)
        ir_r = signal.sosfilt(sos_lp, ir_r)

        # Normalize IR energy
        ir_norm = math.sqrt(float(np.sum(ir_l ** 2) + np.sum(ir_r ** 2)) * 0.5) + 1e-8
        ir_l /= ir_norm
        ir_r /= ir_norm

        wet_l = signal.fftconvolve(dry[:, 0].astype(np.float64), ir_l, mode="full")
        wet_r = signal.fftconvolve(dry[:, 1].astype(np.float64), ir_r, mode="full")

        pre = int(round(float(p["pre_delay_ms"]) * sample_rate / 1000.0))
        out_len = max(len(dry), len(wet_l) + pre)
        out = np.zeros((out_len, 2), dtype=np.float32)
        out[: len(dry)] += dry * (1.0 - mix)
        out[pre : pre + len(wet_l), 0] += (wet_l * mix).astype(np.float32)
        out[pre : pre + len(wet_r), 1] += (wet_r * mix).astype(np.float32)
        return out


class DelayShimmerEffect(EffectPlugin):
    """Stereo modulated delay with crystalline octave shimmer (ideal for mage spells & holy heals)."""

    meta = PluginMeta(
        name="delay_shimmer",
        kind=PluginKind.EFFECT,
        category="modulation",
        description="Ping-pong stereo delay with optional upward octave shimmer for ethereal fantasy spells and heals.",
        params=[
            ParamSpec("delay_ms", "float", 135.0, 20.0, 600.0, 5.0, unit="ms"),
            ParamSpec("feedback", "float", 0.38, 0.0, 0.85, 0.05),
            ParamSpec("shimmer_amount", "float", 0.35, 0.0, 1.0, 0.05, description="Octave-up sparkle fed into repeats"),
            ParamSpec("mix", "float", 0.28, 0.0, 1.0, 0.05),
        ],
    )

    def process(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> np.ndarray:
        p = self.meta.resolve_params(params)
        dry = ensure_stereo(audio)
        mix = float(np.clip(p["mix"], 0.0, 1.0))
        if mix < 1e-4 or len(dry) == 0:
            return dry
        d_samp = max(16, int(round(float(p["delay_ms"]) * sample_rate / 1000.0)))
        fb = float(np.clip(p["feedback"], 0.0, 0.85))
        shim = float(np.clip(p["shimmer_amount"], 0.0, 1.0))

        taps = 5
        out_len = len(dry) + d_samp * taps
        wet = np.zeros((out_len, 2), dtype=np.float32)

        # Prepare octave-up shimmer layer (2x varispeed tiled softly)
        if shim > 0.01:
            up = varispeed_pitch(dry, 12.0)
            sos_hp = signal.butter(2, 900.0, btype="highpass", fs=sample_rate, output="sos")
            up = signal.sosfilt(sos_hp, up, axis=0).astype(np.float32)
        else:
            up = np.zeros((1, 2), dtype=np.float32)

        gain = fb
        for k in range(1, taps + 1):
            offset = d_samp * k
            seg = dry.copy()
            if k % 2 == 1:
                seg = seg[:, ::-1]  # ping-pong
            end = min(out_len, offset + len(seg))
            wet[offset:end] += seg[: end - offset] * gain
            if shim > 0.01 and offset < out_len:
                u_end = min(out_len, offset + len(up))
                wet[offset:u_end] += up[: u_end - offset] * (gain * shim * 0.65)
            gain *= fb

        out = np.zeros((out_len, 2), dtype=np.float32)
        out[: len(dry)] += dry * (1.0 - mix)
        out += wet * mix
        return out


class PitchVarispeedEffect(EffectPlugin):
    """Static or dynamic pitch-envelope varispeed processor."""

    meta = PluginMeta(
        name="pitch_varispeed",
        kind=PluginKind.EFFECT,
        category="pitch_time",
        description="Clean varispeed pitch shift or dynamic pitch-bend sweep (preserves transient punch).",
        params=[
            ParamSpec("start_semitones", "float", 0.0, -24.0, 24.0, 0.5, unit="st"),
            ParamSpec("end_semitones", "float", 0.0, -24.0, 24.0, 0.5, unit="st"),
        ],
    )

    def process(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> np.ndarray:
        p = self.meta.resolve_params(params)
        s0, s1 = float(p["start_semitones"]), float(p["end_semitones"])
        if abs(s0 - s1) < 1e-4:
            return varispeed_pitch(audio, s0)
        stereo = ensure_stereo(audio)
        n = len(stereo)
        if n < 8:
            return stereo
        # Dynamic read-pointer rate curve
        t = np.linspace(0.0, 1.0, n, dtype=np.float64)
        rates = 2.0 ** ((s0 + (s1 - s0) * t) / 12.0)
        pos = np.cumsum(rates)
        valid = pos < (n - 1)
        pos = pos[valid]
        if len(pos) < 8:
            return stereo
        idx = np.arange(n, dtype=np.float64)
        out = np.empty((len(pos), 2), dtype=np.float32)
        for ch in range(2):
            out[:, ch] = np.interp(pos, idx, stereo[:, ch]).astype(np.float32)
        return out


class TrimCleanEffect(EffectPlugin):
    """DC offset removal, silence trim, and zero-crossing fade guard."""

    meta = PluginMeta(
        name="trim_clean",
        kind=PluginKind.EFFECT,
        category="utility",
        description="Removes DC offset, trims dead trailing silence, and applies click-free edge fades.",
        params=[
            ParamSpec("tail_threshold_db", "float", -56.0, -80.0, -24.0, 2.0, unit="dB"),
            ParamSpec("fade_in_ms", "float", 1.5, 0.0, 100.0, 0.5, unit="ms"),
            ParamSpec("fade_out_ms", "float", 12.0, 0.0, 300.0, 2.0, unit="ms"),
        ],
    )

    def process(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> np.ndarray:
        p = self.meta.resolve_params(params)
        buf = remove_dc_offset(audio)
        buf = trim_trailing_silence(buf, sample_rate, threshold_db=float(p["tail_threshold_db"]), fade_out_ms=float(p["fade_out_ms"]))
        return apply_fades(buf, sample_rate, fade_in_ms=float(p["fade_in_ms"]), fade_out_ms=0.0)


class LimiterEffect(EffectPlugin):
    """True-peak brickwall ceiling limiter."""

    meta = PluginMeta(
        name="limiter",
        kind=PluginKind.EFFECT,
        category="dynamics",
        description="Transparent soft-knee true-peak limiter ensuring broadcast/game codec safety.",
        params=[
            ParamSpec("ceiling_dbtp", "float", -1.5, -6.0, -0.1, 0.1, unit="dBTP"),
        ],
    )

    def process(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> np.ndarray:
        p = self.meta.resolve_params(params)
        return soft_true_peak_limit(audio, ceiling_dbtp=float(p["ceiling_dbtp"]))


class VST3PedalboardEffect(EffectPlugin):
    """Headless VST3/AU plugin host bridge powered by Spotify pedalboard."""

    meta = PluginMeta(
        name="vst3_pedalboard",
        kind=PluginKind.EFFECT,
        category="external_vst3",
        description="Loads any third-party VST3/AU audio plugin headlessly via Spotify pedalboard.",
        params=[
            ParamSpec("plugin_path", "string", "", description="Path to .vst3 or .component plugin bundle"),
            ParamSpec("plugin_params_json", "string", "{}", description="JSON dict of VST3 parameter name->value overrides"),
        ],
    )

    def process(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> np.ndarray:
        import json
        from pedalboard import load_plugin

        p = self.meta.resolve_params(params)
        path = str(p["plugin_path"]).strip()
        if not path:
            return ensure_stereo(audio)
        vst = load_plugin(path)
        overrides = json.loads(str(p["plugin_params_json"] or "{}"))
        for k, v in overrides.items():
            if hasattr(vst, k):
                setattr(vst, k, v)
        buf = ensure_stereo(audio)
        # pedalboard expects (channels, samples)
        processed = vst(buf.T, sample_rate)
        return ensure_stereo(processed.T)
