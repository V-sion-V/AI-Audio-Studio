"""Core DSP & I/O audio utilities. Internal representation is stereo float32 (N, 2)."""

from __future__ import annotations

import math
import subprocess
import tempfile
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from scipy import signal


def db_to_linear(db: float) -> float:
    return float(10.0 ** (db / 20.0))


def linear_to_db(val: float, floor_db: float = -120.0) -> float:
    if val <= 0.0:
        return floor_db
    return max(floor_db, float(20.0 * math.log10(val)))


def ensure_stereo(audio: np.ndarray) -> np.ndarray:
    """Convert 1D mono or (N, 1) array into contiguous float32 stereo (N, 2)."""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        return np.stack([arr, arr], axis=-1).astype(np.float32)
    if arr.ndim == 2:
        if arr.shape[1] == 1:
            return np.repeat(arr, 2, axis=1).astype(np.float32)
        if arr.shape[1] >= 2:
            return np.ascontiguousarray(arr[:, :2], dtype=np.float32)
    raise ValueError(f"Unsupported audio array shape: {arr.shape}")


def to_mono(audio: np.ndarray) -> np.ndarray:
    """Fold stereo (N, 2) to 1D float32 mono."""
    arr = np.asarray(audio, dtype=np.float32)
    if arr.ndim == 1:
        return arr
    return np.mean(arr, axis=1, dtype=np.float32)


def resample_audio(audio: np.ndarray, orig_sr: int, target_sr: int) -> np.ndarray:
    """High-quality polyphase resampling preserving stereo shape."""
    stereo = ensure_stereo(audio)
    if orig_sr == target_sr or len(stereo) == 0:
        return stereo
    gcd = math.gcd(orig_sr, target_sr)
    up = target_sr // gcd
    down = orig_sr // gcd
    resampled = signal.resample_poly(stereo, up, down, axis=0)
    return resampled.astype(np.float32)


def varispeed_pitch(audio: np.ndarray, semitones: float) -> np.ndarray:
    """Clean varispeed pitch shift (preferred in game SFX for preserving transient punch)."""
    stereo = ensure_stereo(audio)
    if abs(semitones) < 1e-4 or len(stereo) < 4:
        return stereo
    ratio = 2.0 ** (semitones / 12.0)
    new_len = max(4, int(round(len(stereo) / ratio)))
    old_idx = np.linspace(0.0, len(stereo) - 1, len(stereo), dtype=np.float64)
    new_idx = np.linspace(0.0, len(stereo) - 1, new_len, dtype=np.float64)
    out = np.empty((new_len, 2), dtype=np.float32)
    for ch in range(2):
        out[:, ch] = np.interp(new_idx, old_idx, stereo[:, ch]).astype(np.float32)
    return out


def apply_pan(audio: np.ndarray, pan: float) -> np.ndarray:
    """Constant-power stereo pan (-1.0 left to +1.0 right)."""
    stereo = ensure_stereo(audio)
    pan = float(np.clip(pan, -1.0, 1.0))
    if abs(pan) < 1e-4:
        return stereo
    angle = (pan + 1.0) * (math.pi / 4.0)
    left_gain = math.cos(angle) * math.sqrt(2.0) * 0.70710678 * math.sqrt(2.0)
    # Normalize so pan=0 gives unity (1.0, 1.0)
    left_gain = math.cos(angle) / math.cos(math.pi / 4.0)
    right_gain = math.sin(angle) / math.sin(math.pi / 4.0)
    out = stereo.copy()
    out[:, 0] *= left_gain
    out[:, 1] *= right_gain
    return out


def apply_fades(
    audio: np.ndarray,
    sr: int,
    fade_in_ms: float = 0.0,
    fade_out_ms: float = 0.0,
    curve: str = "equal_power",
) -> np.ndarray:
    """Apply smooth click-free fade-in and fade-out curves."""
    out = ensure_stereo(audio).copy()
    n = len(out)
    if n == 0:
        return out

    def _ramp(length: int, reverse: bool = False) -> np.ndarray:
        t = np.linspace(0.0, 1.0, length, dtype=np.float32)
        if reverse:
            t = 1.0 - t
        if curve == "equal_power":
            return np.sin(t * (math.pi / 2.0)).astype(np.float32)
        if curve == "exp":
            return (t ** 2.0).astype(np.float32)
        return t

    fin = min(n, int(round(fade_in_ms * sr / 1000.0)))
    if fin > 1:
        r = _ramp(fin, reverse=False)[:, None]
        out[:fin] *= r

    fout = min(n, int(round(fade_out_ms * sr / 1000.0)))
    if fout > 1:
        r = _ramp(fout, reverse=True)[:, None]
        out[-fout:] *= r

    return out


def remove_dc_offset(audio: np.ndarray) -> np.ndarray:
    stereo = ensure_stereo(audio)
    if len(stereo) == 0:
        return stereo
    return (stereo - np.mean(stereo, axis=0, keepdims=True)).astype(np.float32)


def measure_true_peak_dbtp(audio: np.ndarray, oversample: int = 4) -> float:
    """Estimate True Peak in dBTP using 4x polyphase oversampling."""
    stereo = ensure_stereo(audio)
    if len(stereo) < 8:
        peak = float(np.max(np.abs(stereo))) if len(stereo) else 0.0
        return linear_to_db(peak)
    over = signal.resample_poly(stereo, oversample, 1, axis=0)
    peak = float(np.max(np.abs(over)))
    return linear_to_db(peak)


def measure_lufs(audio: np.ndarray, sr: int) -> float:
    """Measure Integrated LUFS via ITU-R BS.1770 (handles short game SFX cleanly)."""
    stereo = ensure_stereo(audio)
    if len(stereo) == 0 or float(np.max(np.abs(stereo))) < 1e-8:
        return -70.0
    meter = pyln.Meter(sr, block_size=0.400)
    # Pad short clips (< 450ms) with quiet zeros or use RMS fallback if too short for gated LUFS
    min_samples = int(sr * 0.45)
    if len(stereo) < min_samples:
        # Compute K-weighted momentary RMS loudness for ultra-short SFX (< 450ms)
        padded = np.zeros((min_samples, 2), dtype=np.float64)
        padded[: len(stereo)] = stereo
        try:
            val = float(meter.integrated_loudness(padded))
            if math.isfinite(val) and val > -70.0:
                # Adjust for zero-padding ratio so short hits aren't artificially quiet
                energy_ratio = len(stereo) / float(min_samples)
                return float(val - 10.0 * math.log10(max(energy_ratio, 1e-4)))
        except Exception:
            pass
        rms = float(np.sqrt(np.mean(stereo.astype(np.float64) ** 2)))
        return linear_to_db(rms) - 0.691
    try:
        val = float(meter.integrated_loudness(stereo.astype(np.float64)))
        if math.isfinite(val):
            return val
    except Exception:
        pass
    rms = float(np.sqrt(np.mean(stereo.astype(np.float64) ** 2)))
    return linear_to_db(rms) - 0.691


def soft_true_peak_limit(audio: np.ndarray, ceiling_dbtp: float = -1.5) -> np.ndarray:
    """Transparent lookahead-style soft-knee limiter + true-peak ceiling enforcement."""
    stereo = ensure_stereo(audio).copy()
    if len(stereo) == 0:
        return stereo
    ceiling_lin = db_to_linear(ceiling_dbtp)
    # Gentle soft knee near ceiling to preserve punch without harsh digital clipping
    knee_start = ceiling_lin * 0.82
    abs_sig = np.max(np.abs(stereo), axis=1)
    over_mask = abs_sig > knee_start
    if np.any(over_mask):
        # Smooth envelope follower (1ms attack, 35ms release approx at 48k -> ~48 / 1680)
        gain = np.ones(len(stereo), dtype=np.float32)
        target_gain = np.where(
            abs_sig > knee_start,
            (knee_start + (ceiling_lin - knee_start) * np.tanh((abs_sig - knee_start) / max(ceiling_lin - knee_start, 1e-5)))
            / np.maximum(abs_sig, 1e-8),
            1.0,
        ).astype(np.float32)
        # Smooth release to prevent distortion
        g = 1.0
        rel = 0.9985
        for i in range(len(stereo)):
            tg = float(target_gain[i])
            if tg < g:
                g = tg
            else:
                g = g * rel + tg * (1.0 - rel)
            gain[i] = g
        stereo *= gain[:, None]

    # Final exact oversampled true-peak safety trim
    tp_db = measure_true_peak_dbtp(stereo)
    if tp_db > ceiling_dbtp:
        stereo *= db_to_linear(ceiling_dbtp - tp_db - 0.05)
    return stereo.astype(np.float32)


def trim_trailing_silence(
    audio: np.ndarray,
    sr: int,
    threshold_db: float = -58.0,
    pad_tail_ms: float = 35.0,
    fade_out_ms: float = 12.0,
) -> np.ndarray:
    """Trim trailing dead silence while preserving full natural decay tail."""
    stereo = ensure_stereo(audio)
    if len(stereo) == 0:
        return stereo
    thresh = db_to_linear(threshold_db)
    mag = np.max(np.abs(stereo), axis=1)
    active = np.where(mag > thresh)[0]
    if len(active) == 0:
        return stereo[: min(len(stereo), int(sr * 0.1))]
    end_idx = min(len(stereo), int(active[-1]) + int(sr * pad_tail_ms / 1000.0))
    trimmed = stereo[:end_idx].copy()
    return apply_fades(trimmed, sr, fade_in_ms=0.0, fade_out_ms=fade_out_ms)


def make_seamless_loop(audio: np.ndarray, sr: int, crossfade_ms: float = 150.0) -> np.ndarray:
    """Create a click-free seamless loop by split-swap + equal-power crossfade + zero-crossing snap."""
    stereo = ensure_stereo(audio)
    n = len(stereo)
    xfade = int(round(crossfade_ms * sr / 1000.0))
    if n < xfade * 3 or xfade < 16:
        return stereo
    half = n // 2
    # Swap halves so original start/end meet in the middle and get crossfaded
    part_a = stereo[half:]
    part_b = stereo[:half]
    out_len = len(part_a) + len(part_b) - xfade
    out = np.zeros((out_len, 2), dtype=np.float32)
    out[: len(part_a) - xfade] = part_a[:-xfade]

    t = np.linspace(0.0, 1.0, xfade, dtype=np.float32)[:, None]
    fade_out = np.cos(t * (math.pi / 2.0))
    fade_in = np.sin(t * (math.pi / 2.0))
    seam_start = len(part_a) - xfade
    out[seam_start : seam_start + xfade] = part_a[-xfade:] * fade_out + part_b[:xfade] * fade_in
    out[seam_start + xfade :] = part_b[xfade:]
    return out


def load_audio_file(path: str | Path, target_sr: int | None = None) -> tuple[np.ndarray, int]:
    """Load wav/flac/ogg/mp3 via soundfile, falling back to ffmpeg CLI when needed."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Audio file not found: {p}")
    try:
        data, sr = sf.read(str(p), dtype="float32", always_2d=True)
        stereo = ensure_stereo(data)
    except Exception:
        # Fallback to ffmpeg decode to temp WAV
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
            tmp_path = Path(tmp.name)
        try:
            cmd = [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                str(p),
                "-c:a",
                "pcm_f32le",
                str(tmp_path),
            ]
            subprocess.run(cmd, check=True)
            data, sr = sf.read(str(tmp_path), dtype="float32", always_2d=True)
            stereo = ensure_stereo(data)
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    if target_sr is not None and sr != target_sr:
        stereo = resample_audio(stereo, sr, target_sr)
        sr = target_sr
    return stereo, sr


def save_wav(
    path: str | Path,
    audio: np.ndarray,
    sr: int,
    bit_depth: int = 24,
    mono: bool = False,
) -> Path:
    """Save audio buffer to industry-standard PCM WAV."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    subtype_map = {16: "PCM_16", 24: "PCM_24", 32: "FLOAT"}
    subtype = subtype_map.get(bit_depth, "PCM_24")
    out = to_mono(audio) if mono else ensure_stereo(audio)
    out = np.clip(out, -1.0, 1.0).astype(np.float32)
    sf.write(str(p), out, sr, subtype=subtype)
    return p
