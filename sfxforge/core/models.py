"""Pydantic data models for SFXForge projects (.sfxproj.json) and Critic JSON Patches."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field


class SourceSpec(BaseModel):
    """Describes how a clip acquires or synthesizes its raw audio."""

    plugin: str = Field(..., description="Registered SourcePlugin name, e.g. 'metallic_modal_synth'")
    params: dict[str, Any] = Field(default_factory=dict, description="Plugin-specific parameter dict")


class FXNodeSpec(BaseModel):
    """A single effect processor node inside a clip, track, or master FX chain."""

    id: str = Field(default="", description="Optional identifier for patch targeting")
    plugin: str = Field(..., description="Registered EffectPlugin name, e.g. 'eq_filter'")
    enabled: bool = Field(default=True)
    params: dict[str, Any] = Field(default_factory=dict)


class ClipSpec(BaseModel):
    """An audio item placed on a track timeline (REAPER Media Item equivalent)."""

    id: str = Field(..., description="Unique clip identifier within the project")
    name: str = Field(default="")
    role: str = Field(
        default="body",
        description="Sound anatomy role: anticipation|transient|body|sub|texture|tail|sweetener",
    )
    enabled: bool = Field(default=True)
    start_ms: float = Field(default=0.0, ge=0.0, description="Timeline start position in milliseconds")
    offset_ms: float = Field(default=0.0, ge=0.0, description="Trim offset into source audio in ms")
    duration_ms: float | None = Field(
        default=None,
        description="Optional clip playback duration in ms (None = full source length)",
    )
    gain_db: float = Field(default=0.0, ge=-60.0, le=24.0)
    pan: float = Field(default=0.0, ge=-1.0, le=1.0, description="-1.0 left, 0.0 center, +1.0 right")
    pitch_semitones: float = Field(default=0.0, ge=-24.0, le=24.0)
    fade_in_ms: float = Field(default=2.0, ge=0.0)
    fade_out_ms: float = Field(default=15.0, ge=0.0)
    fade_curve: Literal["equal_power", "linear", "exp"] = Field(default="equal_power")
    source: SourceSpec
    fx_chain: list[FXNodeSpec] = Field(default_factory=list)


class TrackSpec(BaseModel):
    """A timeline track holding one or more clips and a track-level FX chain."""

    id: str
    name: str
    role: str = Field(default="layer")
    color: str = Field(default="#4e8cff")
    mute: bool = Field(default=False)
    solo: bool = Field(default=False)
    gain_db: float = Field(default=0.0, ge=-60.0, le=24.0)
    pan: float = Field(default=0.0, ge=-1.0, le=1.0)
    clips: list[ClipSpec] = Field(default_factory=list)
    fx_chain: list[FXNodeSpec] = Field(default_factory=list)


class MarkerSpec(BaseModel):
    """Timeline marker or export region (REAPER Marker/Region equivalent)."""

    name: str
    time_ms: float = Field(ge=0.0)
    end_ms: float | None = Field(default=None, description="If set, defines a region")
    kind: Literal["hit_point", "cue", "loop", "region"] = Field(default="cue")


class ProjectSpec(BaseModel):
    """Game audio technical delivery specification."""

    asset_type: Literal["one_shot", "loop", "ui", "ambience"] = Field(default="one_shot")
    spatial_mode: Literal["3d_mono", "2d_stereo"] = Field(default="3d_mono")
    sample_rate: int = Field(default=48000)
    bit_depth: Literal[16, 24, 32] = Field(default=24)
    target_lufs: float = Field(default=-16.0, description="Target Integrated LUFS (or gated loudness)")
    normalize_lufs: bool = Field(default=True)
    true_peak_ceiling_dbtp: float = Field(default=-1.5, le=-0.1)
    hit_point_ms: float | None = Field(default=None, description="Expected primary impact timestamp in ms")
    max_duration_ms: float | None = Field(default=None)
    trim_tail_silence: bool = Field(default=True)
    tail_silence_db: float = Field(default=-58.0)
    loop_crossfade_ms: float = Field(default=120.0, ge=0.0)


class VariationRules(BaseModel):
    """Parametric perturbation rules to eliminate the 'machine-gun effect'."""

    count: int = Field(default=4, ge=1, le=32)
    base_seed: int = Field(default=1001)
    jitter_start_ms: dict[str, tuple[float, float]] = Field(default_factory=dict)
    jitter_pitch_semitones: dict[str, tuple[float, float]] = Field(default_factory=dict)
    jitter_gain_db: dict[str, tuple[float, float]] = Field(default_factory=dict)
    vary_source_seeds: list[str] = Field(
        default_factory=list,
        description="Clip IDs whose source plugin seed/variant index should change per variation (use ['*'] for all)",
    )
    min_similarity: float = Field(default=0.70, ge=0.0, le=1.0)
    max_similarity: float = Field(default=0.95, ge=0.0, le=1.0)


class SFXProject(BaseModel):
    """Complete single-source-of-truth SFXForge project (.sfxproj.json)."""

    schema_version: str = Field(default="1.0")
    asset_id: str
    title: str = Field(default="")
    description: str = Field(default="")
    ucs_category: str = Field(default="MISC")
    tags: list[str] = Field(default_factory=list)
    spec: ProjectSpec = Field(default_factory=ProjectSpec)
    markers: list[MarkerSpec] = Field(default_factory=list)
    tracks: list[TrackSpec] = Field(default_factory=list)
    master_fx: list[FXNodeSpec] = Field(default_factory=list)
    variation_rules: VariationRules = Field(default_factory=VariationRules)
    provenance: list[dict[str, Any]] = Field(default_factory=list)
    audit_history: list[dict[str, Any]] = Field(default_factory=list)

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        return p

    @classmethod
    def load(cls, path: str | Path) -> SFXProject:
        p = Path(path)
        data = json.loads(p.read_text(encoding="utf-8"))
        return cls.model_validate(data)


class PatchOp(BaseModel):
    """Single structured edit emitted by Audio Critic Agent or human CLI."""

    op: Literal[
        "update_clip",
        "update_clip_source",
        "update_clip_fx",
        "add_clip_fx",
        "remove_clip_fx",
        "update_track",
        "add_track_fx",
        "update_track_fx",
        "update_master_fx",
        "add_master_fx",
        "update_spec",
    ]
    target_id: str = Field(
        default="",
        description="Clip ID, Track ID, or FX ID depending on op",
    )
    fx_index: int | None = Field(default=None, description="Optional FX index in chain")
    changes: dict[str, Any] = Field(default_factory=dict)
    reason: str = Field(default="")


class ProjectPatch(BaseModel):
    """Structured batch of modifications applied to an SFXProject."""

    iteration: int = Field(default=1)
    diagnosis: str = Field(default="")
    scores: dict[str, float] = Field(default_factory=dict)
    patches: list[PatchOp] = Field(default_factory=list)
