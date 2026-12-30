"""REAPER-inspired multi-track timeline audio engine with caching, variations, and JSON Patch support."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from sfxforge.core.audio_utils import (
    apply_fades,
    apply_pan,
    db_to_linear,
    ensure_stereo,
    make_seamless_loop,
    measure_lufs,
    remove_dc_offset,
    soft_true_peak_limit,
    to_mono,
    trim_trailing_silence,
    varispeed_pitch,
)
from sfxforge.core.models import (
    ClipSpec,
    FXNodeSpec,
    ProjectPatch,
    SFXProject,
    TrackSpec,
)
from sfxforge.core.registry import PluginRegistry, get_registry


@dataclass
class RenderResult:
    audio: np.ndarray
    sample_rate: int
    track_stems: dict[str, np.ndarray] = field(default_factory=dict)
    clip_waveforms: dict[str, list[float]] = field(default_factory=dict)
    provenance: list[dict[str, Any]] = field(default_factory=list)
    duration_ms: float = 0.0


class SFXEngine:
    """Pure-Python multi-track timeline rendering & patch engine."""

    def __init__(self, registry: PluginRegistry | None = None, workspace_root: Path | None = None) -> None:
        self.workspace_root = (workspace_root or Path.cwd()).resolve()
        self.registry = registry or get_registry(self.workspace_root)
        self._source_cache: dict[str, tuple[np.ndarray, dict[str, Any]]] = {}

    def clear_cache(self) -> None:
        self._source_cache.clear()

    def _source_cache_key(self, clip: ClipSpec, sr: int, seed: int) -> str:
        payload = json.dumps(
            {"plugin": clip.source.plugin, "params": clip.source.params, "sr": sr, "seed": seed},
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def _run_fx_chain(self, audio: np.ndarray, sr: int, chain: list[FXNodeSpec]) -> np.ndarray:
        buf = ensure_stereo(audio)
        for node in chain:
            if not node.enabled:
                continue
            fx = self.registry.get_effect(node.plugin)
            buf = ensure_stereo(fx.process(buf, sr, node.params))
        return buf

    def _render_clip(self, clip: ClipSpec, sr: int, seed: int) -> tuple[np.ndarray, dict[str, Any]]:
        key = self._source_cache_key(clip, sr, seed)
        if key in self._source_cache:
            raw, prov = self._source_cache[key]
            raw = raw.copy()
        else:
            src_plugin = self.registry.get_source(clip.source.plugin)
            raw, prov = src_plugin.generate(
                clip.source.params,
                sample_rate=sr,
                seed=seed,
                workspace_root=self.workspace_root,
            )
            raw = ensure_stereo(raw)
            self._source_cache[key] = (raw.copy(), dict(prov))

        # Offset and duration slicing
        offset_samp = int(round(clip.offset_ms * sr / 1000.0))
        if offset_samp > 0:
            raw = raw[min(offset_samp, len(raw)) :]
        if clip.duration_ms is not None:
            max_samp = max(1, int(round(clip.duration_ms * sr / 1000.0)))
            raw = raw[:max_samp]

        # Pitch shift (varispeed)
        if abs(clip.pitch_semitones) > 1e-4:
            raw = varispeed_pitch(raw, clip.pitch_semitones)

        # Clip FX chain
        if clip.fx_chain:
            raw = self._run_fx_chain(raw, sr, clip.fx_chain)

        # Fades, gain, pan
        raw = apply_fades(raw, sr, clip.fade_in_ms, clip.fade_out_ms, curve=clip.fade_curve)
        raw = raw * db_to_linear(clip.gain_db)
        raw = apply_pan(raw, clip.pan)
        return raw.astype(np.float32), prov

    @staticmethod
    def _downsample_peaks(audio: np.ndarray, bins: int = 120) -> list[float]:
        mono = np.abs(to_mono(audio))
        if len(mono) == 0:
            return [0.0] * bins
        idx = np.linspace(0, len(mono), bins + 1, dtype=int)
        peaks = []
        for i in range(bins):
            seg = mono[idx[i] : max(idx[i] + 1, idx[i + 1])]
            peaks.append(round(float(np.max(seg)) if len(seg) else 0.0, 4))
        return peaks

    def render(
        self,
        project: SFXProject,
        variation_index: int = 0,
        solo_track_id: str | None = None,
        collect_waveforms: bool = False,
    ) -> RenderResult:
        """Render the complete multi-track project timeline into stereo float32 buffer."""
        sr = project.spec.sample_rate
        proj = self._build_variation_project(project, variation_index) if variation_index > 0 else project

        any_solo = solo_track_id is not None or any(t.solo for t in proj.tracks)
        rendered_tracks: list[tuple[TrackSpec, np.ndarray]] = []
        track_stems: dict[str, np.ndarray] = {}
        clip_waveforms: dict[str, list[float]] = {}
        provenance: list[dict[str, Any]] = []
        max_len = 1

        # First render each track into its own timeline buffer
        for track in proj.tracks:
            if track.mute:
                continue
            if any_solo:
                if solo_track_id is not None and track.id != solo_track_id:
                    continue
                if solo_track_id is None and not track.solo:
                    continue

            clip_placements: list[tuple[int, np.ndarray]] = []
            track_end = 1
            for clip in track.clips:
                if not clip.enabled:
                    continue
                clip_hash = int(hashlib.md5(clip.id.encode("utf-8")).hexdigest()[:6], 16) % 1000
                clip_seed = proj.variation_rules.base_seed + variation_index * 97 + clip_hash
                buf, prov = self._render_clip(clip, sr, seed=clip_seed)
                start_samp = max(0, int(round(clip.start_ms * sr / 1000.0)))
                clip_placements.append((start_samp, buf))
                track_end = max(track_end, start_samp + len(buf))
                if collect_waveforms:
                    clip_waveforms[clip.id] = self._downsample_peaks(buf, bins=100)
                provenance.append(
                    {
                        "track_id": track.id,
                        "clip_id": clip.id,
                        "plugin": clip.source.plugin,
                        **prov,
                    }
                )

            if not clip_placements:
                continue

            track_buf = np.zeros((track_end, 2), dtype=np.float32)
            for start_samp, buf in clip_placements:
                track_buf[start_samp : start_samp + len(buf)] += buf

            if track.fx_chain:
                track_buf = self._run_fx_chain(track_buf, sr, track.fx_chain)

            track_buf *= db_to_linear(track.gain_db)
            track_buf = apply_pan(track_buf, track.pan)
            rendered_tracks.append((track, track_buf))
            track_stems[track.id] = track_buf
            max_len = max(max_len, len(track_buf))

        master = np.zeros((max_len, 2), dtype=np.float32)
        for _, tbuf in rendered_tracks:
            master[: len(tbuf)] += tbuf

        # Master FX chain
        if proj.master_fx:
            master = self._run_fx_chain(master, sr, proj.master_fx)

        # Clean DC offset
        master = remove_dc_offset(master)

        # Optional loop processing
        if proj.spec.asset_type in ("loop", "ambience") and proj.spec.loop_crossfade_ms > 0:
            master = make_seamless_loop(master, sr, proj.spec.loop_crossfade_ms)

        # Optional max duration clamp
        if proj.spec.max_duration_ms is not None:
            limit_samp = int(round(proj.spec.max_duration_ms * sr / 1000.0))
            if len(master) > limit_samp:
                master = apply_fades(master[:limit_samp], sr, fade_out_ms=25.0)

        # Trim trailing dead silence (preserve natural decay)
        if proj.spec.trim_tail_silence and proj.spec.asset_type not in ("loop", "ambience"):
            master = trim_trailing_silence(master, sr, threshold_db=proj.spec.tail_silence_db)

        # Mono fold if 3D spatial mono
        if proj.spec.spatial_mode == "3d_mono":
            mono = to_mono(master)
            master = ensure_stereo(mono)

        # Loudness normalization + True Peak Ceiling Limiter
        if proj.spec.normalize_lufs and float(np.max(np.abs(master))) > 1e-6:
            cur_lufs = measure_lufs(master, sr)
            gain_needed = float(np.clip(proj.spec.target_lufs - cur_lufs, -18.0, 18.0))
            master *= db_to_linear(gain_needed)

        master = soft_true_peak_limit(master, ceiling_dbtp=proj.spec.true_peak_ceiling_dbtp)

        duration_ms = len(master) * 1000.0 / float(sr)
        return RenderResult(
            audio=master.astype(np.float32),
            sample_rate=sr,
            track_stems=track_stems,
            clip_waveforms=clip_waveforms,
            provenance=provenance,
            duration_ms=duration_ms,
        )

    def _build_variation_project(self, project: SFXProject, variation_index: int) -> SFXProject:
        """Apply deterministic seeded perturbations to create anti-machine-gun variations."""
        vr = project.variation_rules
        rng = np.random.default_rng(vr.base_seed + variation_index * 7919)
        proj = copy.deepcopy(project)
        vary_all = "*" in vr.vary_source_seeds

        for track in proj.tracks:
            for clip in track.clips:
                # Timing jitter
                if clip.id in vr.jitter_start_ms:
                    lo, hi = vr.jitter_start_ms[clip.id]
                    clip.start_ms = max(0.0, clip.start_ms + float(rng.uniform(lo, hi)))
                # Pitch jitter
                if clip.id in vr.jitter_pitch_semitones:
                    lo, hi = vr.jitter_pitch_semitones[clip.id]
                    clip.pitch_semitones = float(np.clip(clip.pitch_semitones + rng.uniform(lo, hi), -24.0, 24.0))
                else:
                    # Subtle micro-pitch if varying all seeds
                    if vary_all and clip.role != "sub":
                        clip.pitch_semitones = float(
                            np.clip(clip.pitch_semitones + rng.uniform(-0.85, 0.85), -24.0, 24.0)
                        )
                # Gain jitter
                if clip.id in vr.jitter_gain_db:
                    lo, hi = vr.jitter_gain_db[clip.id]
                    clip.gain_db = float(np.clip(clip.gain_db + rng.uniform(lo, hi), -60.0, 24.0))
                # Source seed / library pick index variation
                if vary_all or clip.id in vr.vary_source_seeds:
                    params = dict(clip.source.params)
                    params["_variation_index"] = variation_index
                    if clip.source.plugin == "library_search":
                        params["pick_index"] = int(params.get("pick_index", 0)) + variation_index
                    clip.source.params = params

        return proj

    def apply_patch(self, project: SFXProject, patch: ProjectPatch) -> tuple[SFXProject, list[str]]:
        """Apply a structured Critic JSON Patch to an SFXProject and return (new_project, changelog)."""
        proj = copy.deepcopy(project)
        changelog: list[str] = []

        def _find_clip(cid: str) -> ClipSpec | None:
            for t in proj.tracks:
                for c in t.clips:
                    if c.id == cid:
                        return c
            return None

        def _find_track(tid: str) -> TrackSpec | None:
            for t in proj.tracks:
                if t.id == tid:
                    return t
            return None

        for op in patch.patches:
            if op.op == "update_clip":
                clip = _find_clip(op.target_id)
                if not clip:
                    changelog.append(f"SKIP: clip '{op.target_id}' not found")
                    continue
                for k, v in op.changes.items():
                    if hasattr(clip, k):
                        setattr(clip, k, v)
                changelog.append(f"update_clip({op.target_id}): {op.changes}")

            elif op.op == "update_clip_source":
                clip = _find_clip(op.target_id)
                if not clip:
                    changelog.append(f"SKIP: clip '{op.target_id}' not found")
                    continue
                if "plugin" in op.changes:
                    clip.source.plugin = op.changes["plugin"]
                if "params" in op.changes and isinstance(op.changes["params"], dict):
                    clip.source.params.update(op.changes["params"])
                else:
                    for k, v in op.changes.items():
                        if k != "plugin":
                            clip.source.params[k] = v
                changelog.append(f"update_clip_source({op.target_id}): {op.changes}")

            elif op.op == "add_clip_fx":
                clip = _find_clip(op.target_id)
                if not clip:
                    changelog.append(f"SKIP: clip '{op.target_id}' not found")
                    continue
                clip.fx_chain.append(FXNodeSpec.model_validate(op.changes))
                changelog.append(f"add_clip_fx({op.target_id}): {op.changes.get('plugin')}")

            elif op.op == "update_clip_fx":
                clip = _find_clip(op.target_id)
                if not clip or op.fx_index is None or not (0 <= op.fx_index < len(clip.fx_chain)):
                    changelog.append(f"SKIP: clip fx '{op.target_id}[{op.fx_index}]' not found")
                    continue
                node = clip.fx_chain[op.fx_index]
                if "enabled" in op.changes:
                    node.enabled = bool(op.changes["enabled"])
                if "params" in op.changes:
                    node.params.update(op.changes["params"])
                else:
                    for k, v in op.changes.items():
                        if k != "enabled":
                            node.params[k] = v
                changelog.append(f"update_clip_fx({op.target_id}[{op.fx_index}]): {op.changes}")

            elif op.op == "remove_clip_fx":
                clip = _find_clip(op.target_id)
                if clip and op.fx_index is not None and 0 <= op.fx_index < len(clip.fx_chain):
                    removed = clip.fx_chain.pop(op.fx_index)
                    changelog.append(f"remove_clip_fx({op.target_id}): {removed.plugin}")

            elif op.op == "update_track":
                track = _find_track(op.target_id)
                if not track:
                    changelog.append(f"SKIP: track '{op.target_id}' not found")
                    continue
                for k, v in op.changes.items():
                    if hasattr(track, k):
                        setattr(track, k, v)
                changelog.append(f"update_track({op.target_id}): {op.changes}")

            elif op.op == "add_track_fx":
                track = _find_track(op.target_id)
                if track:
                    track.fx_chain.append(FXNodeSpec.model_validate(op.changes))
                    changelog.append(f"add_track_fx({op.target_id}): {op.changes.get('plugin')}")

            elif op.op == "update_track_fx":
                track = _find_track(op.target_id)
                if track and op.fx_index is not None and 0 <= op.fx_index < len(track.fx_chain):
                    node = track.fx_chain[op.fx_index]
                    if "enabled" in op.changes:
                        node.enabled = bool(op.changes["enabled"])
                    if "params" in op.changes:
                        node.params.update(op.changes["params"])
                    else:
                        for k, v in op.changes.items():
                            if k != "enabled":
                                node.params[k] = v
                    changelog.append(f"update_track_fx({op.target_id}[{op.fx_index}]): {op.changes}")

            elif op.op == "add_master_fx":
                proj.master_fx.append(FXNodeSpec.model_validate(op.changes))
                changelog.append(f"add_master_fx: {op.changes.get('plugin')}")

            elif op.op == "update_master_fx":
                if op.fx_index is not None and 0 <= op.fx_index < len(proj.master_fx):
                    node = proj.master_fx[op.fx_index]
                    if "enabled" in op.changes:
                        node.enabled = bool(op.changes["enabled"])
                    if "params" in op.changes:
                        node.params.update(op.changes["params"])
                    else:
                        for k, v in op.changes.items():
                            if k != "enabled":
                                node.params[k] = v
                    changelog.append(f"update_master_fx[{op.fx_index}]: {op.changes}")

            elif op.op == "update_spec":
                for k, v in op.changes.items():
                    if hasattr(proj.spec, k):
                        setattr(proj.spec, k, v)
                changelog.append(f"update_spec: {op.changes}")

        proj.audit_history.append(
            {
                "iteration": patch.iteration,
                "diagnosis": patch.diagnosis,
                "scores": patch.scores,
                "changes": changelog,
            }
        )
        return proj, changelog
