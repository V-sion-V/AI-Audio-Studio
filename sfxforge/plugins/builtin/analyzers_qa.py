"""Built-in AnalyzerPlugins: objective DSP telemetry QA, visual spectrogram report, and variation diversity."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy import signal

from sfxforge.core.audio_utils import (
    ensure_stereo,
    linear_to_db,
    load_audio_file,
    measure_lufs,
    measure_true_peak_dbtp,
    save_wav,
    to_mono,
)
from sfxforge.core.plugin_base import AnalyzerPlugin, ParamSpec, PluginKind, PluginMeta


class TelemetryQAAnalyzer(AnalyzerPlugin):
    """Comprehensive objective game-audio DSP QA gate (LUFS, True Peak, 7-band spectrum, onset, loop seam)."""

    meta = PluginMeta(
        name="telemetry_qa",
        kind=PluginKind.ANALYZER,
        category="qa_metrics",
        description="Computes ITU-R BS.1770 LUFS, 4x True Peak dBTP, Crest Factor, 7-band spectrum, onset timing, phase, and hard-gate pass/fail.",
        params=[
            ParamSpec("target_lufs", "float", -16.0, -36.0, -6.0, 1.0, unit="LUFS"),
            ParamSpec("lufs_tolerance", "float", 3.0, 0.5, 10.0, 0.5, unit="LU"),
            ParamSpec("true_peak_max_dbtp", "float", -1.0, -6.0, 0.0, 0.1, unit="dBTP"),
            ParamSpec("hit_point_ms", "float", -1.0, -1.0, 10000.0, 5.0, unit="ms", description="Expected hit timestamp (-1 to skip)"),
            ParamSpec("is_loop", "bool", False, description="Enable seamless loop-seam click detection"),
        ],
    )

    def analyze(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> dict[str, Any]:
        p = self.meta.resolve_params(params)
        stereo = ensure_stereo(audio)
        mono = to_mono(stereo)
        n = len(mono)
        dur_ms = n * 1000.0 / float(sample_rate)

        lufs = measure_lufs(stereo, sample_rate)
        true_peak = measure_true_peak_dbtp(stereo)
        sample_peak = linear_to_db(float(np.max(np.abs(stereo))) if n else 0.0)
        rms = float(np.sqrt(np.mean(mono.astype(np.float64) ** 2))) if n else 0.0
        rms_db = linear_to_db(rms)
        crest_db = sample_peak - rms_db
        dc_offset = float(np.max(np.abs(np.mean(stereo, axis=0)))) if n else 0.0

        # Stereo phase correlation (+1 mono/in-phase, -1 out-of-phase cancellation)
        l_ch, r_ch = stereo[:, 0].astype(np.float64), stereo[:, 1].astype(np.float64)
        denom = math.sqrt(float(np.sum(l_ch ** 2) * np.sum(r_ch ** 2)))
        phase_corr = float(np.sum(l_ch * r_ch) / denom) if denom > 1e-12 else 1.0

        # First onset & primary peak timestamp
        abs_m = np.abs(mono)
        peak_val = float(np.max(abs_m)) if n else 0.0
        peak_ms = float(np.argmax(abs_m)) * 1000.0 / sample_rate if n else 0.0
        onset_idx = np.where(abs_m > max(1e-4, peak_val * 0.12))[0]
        first_onset_ms = float(onset_idx[0]) * 1000.0 / sample_rate if len(onset_idx) else 0.0

        # Tail hard-cut check (last 10ms RMS)
        tail_win = min(n, max(16, int(sample_rate * 0.010)))
        tail_end_db = linear_to_db(float(np.sqrt(np.mean(mono[-tail_win:] ** 2)))) if n else -120.0

        # 7-band spectral profile & spectral centroid
        spec = np.abs(np.fft.rfft(mono.astype(np.float64)))
        freqs = np.fft.rfftfreq(n, d=1.0 / sample_rate)
        power = spec ** 2
        total_pow = float(np.sum(power)) + 1e-12
        centroid_hz = float(np.sum(freqs * power) / total_pow)

        bands = {
            "sub_20_60": (20, 60),
            "bass_60_150": (60, 150),
            "low_mid_150_400": (150, 400),
            "mid_400_1500": (400, 1500),
            "high_mid_1500_4000": (1500, 4000),
            "presence_4000_10000": (4000, 10000),
            "air_10000_20000": (10000, 20000),
        }
        band_pct: dict[str, float] = {}
        for bname, (lo, hi) in bands.items():
            mask = (freqs >= lo) & (freqs < hi)
            band_pct[bname] = round(float(np.sum(power[mask]) / total_pow) * 100.0, 2)

        # Loop seam discontinuity check
        loop_seam_db: float | None = None
        if bool(p["is_loop"]) and n > 64:
            seam_jump = float(np.max(np.abs(stereo[-1] - stereo[0])))
            loop_seam_db = round(linear_to_db(seam_jump), 2)

        # Hard-gate pass/fail checks
        warnings: list[str] = []
        failures: list[str] = []

        if true_peak > float(p["true_peak_max_dbtp"]) + 0.05:
            failures.append(f"True Peak {true_peak:.2f} dBTP exceeds ceiling {p['true_peak_max_dbtp']} dBTP")
        if abs(lufs - float(p["target_lufs"])) > float(p["lufs_tolerance"]):
            warnings.append(f"LUFS {lufs:.1f} deviates from target {p['target_lufs']:.1f} (+/-{p['lufs_tolerance']})")
        if dc_offset > 0.005:
            failures.append(f"Excessive DC offset ({dc_offset:.4f})")
        if phase_corr < 0.0:
            failures.append(f"Negative stereo phase correlation ({phase_corr:.2f}); will cancel in mono 3D")
        if not bool(p["is_loop"]) and tail_end_db > -36.0:
            warnings.append(f"Tail may be abruptly cut (last 10ms RMS = {tail_end_db:.1f} dB)")
        if loop_seam_db is not None and loop_seam_db > -32.0:
            failures.append(f"Loop seam click detected ({loop_seam_db:.1f} dB jump)")
        if peak_val < 1e-4:
            failures.append("Rendered audio is silent")

        hit_err: float | None = None
        if float(p["hit_point_ms"]) >= 0.0:
            hit_err = round(peak_ms - float(p["hit_point_ms"]), 1)
            if abs(hit_err) > 45.0:
                warnings.append(f"Peak impact ({peak_ms:.1f}ms) differs from target hit_point ({p['hit_point_ms']}ms) by {hit_err:+.1f}ms")

        return {
            "passed": len(failures) == 0,
            "duration_ms": round(dur_ms, 1),
            "integrated_lufs": round(lufs, 2),
            "true_peak_dbtp": round(true_peak, 2),
            "sample_peak_dbfs": round(sample_peak, 2),
            "rms_dbfs": round(rms_db, 2),
            "crest_factor_db": round(crest_db, 2),
            "dc_offset": round(dc_offset, 6),
            "phase_correlation": round(phase_corr, 3),
            "first_onset_ms": round(first_onset_ms, 1),
            "peak_impact_ms": round(peak_ms, 1),
            "hit_point_error_ms": hit_err,
            "tail_end_rms_db": round(tail_end_db, 2),
            "loop_seam_jump_db": loop_seam_db,
            "spectral_centroid_hz": round(centroid_hz, 1),
            "band_energy_pct": band_pct,
            "warnings": warnings,
            "failures": failures,
        }


class VisualReportAnalyzer(AnalyzerPlugin):
    """Renders dark-theme multi-panel diagnostic PNG (Waveform + Transient Envelope + Spectrogram) for multimodal & human review."""

    meta = PluginMeta(
        name="visual_report",
        kind=PluginKind.ANALYZER,
        category="visualization",
        description="Generates a high-resolution Waveform + Envelope + Log-Frequency Spectrogram PNG.",
        params=[
            ParamSpec("output_path", "string", "report.png", description="Destination PNG path"),
            ParamSpec("title", "string", "SFXForge Acoustic Report", description="Chart title"),
            ParamSpec("hit_point_ms", "float", -1.0, -1.0, 10000.0, 5.0, unit="ms"),
        ],
    )

    def analyze(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> dict[str, Any]:
        p = self.meta.resolve_params(params)
        mono = to_mono(ensure_stereo(audio))
        n = len(mono)
        t_ms = np.arange(n, dtype=np.float64) * 1000.0 / sample_rate
        out_path = Path(str(p["output_path"]))
        out_path.parent.mkdir(parents=True, exist_ok=True)

        plt.style.use("dark_background")
        fig, axes = plt.subplots(3, 1, figsize=(11, 7.2), dpi=130, gridspec_kw={"height_ratios": [1.1, 0.8, 1.5]})
        fig.patch.set_facecolor("#11151c")
        for ax in axes:
            ax.set_facecolor("#171c26")
            ax.grid(color="#2a3242", alpha=0.5, linewidth=0.6)

        # Panel 1: Waveform
        axes[0].plot(t_ms, mono, color="#4fc3f7", linewidth=0.7)
        axes[0].axhline(0.0, color="#556070", linewidth=0.6)
        axes[0].set_ylim(-1.05, 1.05)
        axes[0].set_ylabel("Amplitude")
        axes[0].set_title(str(p["title"]), fontsize=12, fontweight="bold", color="#eef3fa")
        if float(p["hit_point_ms"]) >= 0.0:
            axes[0].axvline(float(p["hit_point_ms"]), color="#ff6b6b", linestyle="--", linewidth=1.3, label=f"Hit {p['hit_point_ms']}ms")
            axes[0].legend(loc="upper right", fontsize=8)

        # Panel 2: Smoothed dB Envelope
        win = max(16, int(sample_rate * 0.005))
        kernel = np.ones(win) / win
        rms_env = np.sqrt(np.convolve(mono.astype(np.float64) ** 2, kernel, mode="same") + 1e-12)
        env_db = 20.0 * np.log10(np.maximum(rms_env, 1e-5))
        axes[1].plot(t_ms, env_db, color="#ffd166", linewidth=1.2)
        axes[1].set_ylim(-70, 2)
        axes[1].set_ylabel("RMS (dBFS)")

        # Panel 3: Spectrogram
        nperseg = min(1024, max(64, n // 8))
        noverlap = int(nperseg * 0.75)
        f, ts, sxx = signal.spectrogram(mono, fs=sample_rate, nperseg=nperseg, noverlap=noverlap)
        sxx_db = 10.0 * np.log10(np.maximum(sxx, 1e-12))
        vmax = float(np.max(sxx_db))
        axes[2].pcolormesh(ts * 1000.0, f, sxx_db, shading="gouraud", cmap="magma", vmin=vmax - 75.0, vmax=vmax)
        axes[2].set_yscale("symlog", linthresh=200.0)
        axes[2].set_ylim(30, sample_rate / 2)
        axes[2].set_ylabel("Freq (Hz)")
        axes[2].set_xlabel("Time (ms)")

        for ax in axes:
            ax.set_xlim(0, max(10.0, t_ms[-1] if n else 10.0))

        plt.tight_layout()
        fig.savefig(str(out_path), facecolor=fig.get_facecolor())
        plt.close(fig)
        return {"png_path": str(out_path)}


class VariationDiversityAnalyzer(AnalyzerPlugin):
    """Checks anti-machine-gun variation diversity and builds a concatenated audition_reel.wav."""

    meta = PluginMeta(
        name="variation_diversity",
        kind=PluginKind.ANALYZER,
        category="qa_variations",
        description="Evaluates pairwise spectral similarity across variation WAVs and exports an Audition Reel WAV for batch listening.",
        params=[
            ParamSpec("file_paths", "string", "", description="Comma-separated list of variation WAV file paths"),
            ParamSpec("reel_output_path", "string", "", description="Optional output WAV path for concatenated audition reel"),
            ParamSpec("gap_ms", "float", 420.0, 50.0, 2000.0, 20.0, unit="ms"),
        ],
    )

    @staticmethod
    def _acoustic_fingerprint(audio: np.ndarray, sr: int) -> np.ndarray:
        mono = to_mono(audio).astype(np.float64)
        # 24 log-spaced frequency bands + 4 temporal quarter energies
        spec = np.abs(np.fft.rfft(mono)) ** 2
        freqs = np.fft.rfftfreq(len(mono), d=1.0 / sr)
        edges = np.geomspace(30.0, min(18000.0, sr * 0.48), 25)
        vec = []
        for i in range(24):
            mask = (freqs >= edges[i]) & (freqs < edges[i + 1])
            vec.append(math.log1p(float(np.mean(spec[mask])) if np.any(mask) else 0.0))
        q_edges = np.linspace(0, len(mono), 5, dtype=int)
        for i in range(4):
            seg = mono[q_edges[i] : max(q_edges[i] + 1, q_edges[i + 1])]
            vec.append(math.log1p(float(np.sqrt(np.mean(seg ** 2))) * 20.0))
        arr = np.array(vec, dtype=np.float64)
        # Mean-center (Pearson correlation) so cosine similarity reflects real timbral differences
        arr = arr - float(np.mean(arr))
        norm = float(np.linalg.norm(arr))
        return arr / norm if norm > 1e-12 else arr

    def analyze(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> dict[str, Any]:
        p = self.meta.resolve_params(params)
        raw_paths = [x.strip() for x in str(p["file_paths"]).split(",") if x.strip()]
        if not raw_paths:
            return {"count": 0, "warnings": ["No file paths provided"]}

        buffers = []
        fps = []
        for fp in raw_paths:
            buf, _ = load_audio_file(fp, target_sr=sample_rate)
            buffers.append(buf)
            fps.append(self._acoustic_fingerprint(buf, sample_rate))

        n = len(fps)
        pair_sims = []
        for i in range(n):
            for j in range(i + 1, n):
                sim = float(np.dot(fps[i], fps[j]))
                pair_sims.append({"pair": [Path(raw_paths[i]).name, Path(raw_paths[j]).name], "similarity": round(sim, 4)})

        sims_only = [x["similarity"] for x in pair_sims]
        reel_path = str(p["reel_output_path"]).strip()
        saved_reel: str | None = None
        if reel_path:
            gap = np.zeros((int(round(float(p["gap_ms"]) * sample_rate / 1000.0)), 2), dtype=np.float32)
            parts = []
            for idx, buf in enumerate(buffers):
                parts.append(buf)
                if idx < len(buffers) - 1:
                    parts.append(gap)
            reel_audio = np.concatenate(parts, axis=0)
            saved_reel = str(save_wav(reel_path, reel_audio, sample_rate, bit_depth=24, mono=False))

        return {
            "count": n,
            "min_similarity": round(min(sims_only), 4) if sims_only else 1.0,
            "max_similarity": round(max(sims_only), 4) if sims_only else 1.0,
            "mean_similarity": round(float(np.mean(sims_only)), 4) if sims_only else 1.0,
            "pairs": pair_sims,
            "audition_reel_wav": saved_reel,
        }
