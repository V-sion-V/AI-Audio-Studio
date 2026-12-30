"""Everything-is-a-Plugin base interfaces and typed parameter schema definitions."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

import numpy as np


class PluginKind(str, Enum):
    SOURCE = "source"
    EFFECT = "effect"
    ANALYZER = "analyzer"
    EXPORTER = "exporter"


@dataclass(frozen=True)
class ParamSpec:
    """Typed parameter schema driving CLI validation, AI introspection, and GUI controls."""

    name: str
    type: str = "float"  # float | int | bool | string | choice
    default: Any = 0.0
    min: float | None = None
    max: float | None = None
    step: float | None = None
    choices: list[str] | None = None
    unit: str = ""
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "type": self.type,
            "default": self.default,
            "min": self.min,
            "max": self.max,
            "step": self.step,
            "choices": self.choices,
            "unit": self.unit,
            "description": self.description,
        }


@dataclass(frozen=True)
class PluginMeta:
    """Self-describing metadata for every plugin in SFXForge."""

    name: str
    kind: PluginKind
    version: str = "1.0.0"
    category: str = "general"
    description: str = ""
    params: list[ParamSpec] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)

    def defaults(self) -> dict[str, Any]:
        return {p.name: p.default for p in self.params}

    def resolve_params(self, overrides: dict[str, Any] | None) -> dict[str, Any]:
        merged = self.defaults()
        if overrides:
            merged.update(overrides)
        return merged

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind.value,
            "version": self.version,
            "category": self.category,
            "description": self.description,
            "tags": self.tags,
            "params": [p.to_dict() for p in self.params],
        }


class BasePlugin(ABC):
    meta: PluginMeta


class SourcePlugin(BasePlugin):
    """Generates or loads raw audio into float32 stereo (N, 2) at sample_rate."""

    @abstractmethod
    def generate(
        self,
        params: dict[str, Any],
        sample_rate: int,
        seed: int = 0,
        workspace_root: Path | None = None,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        """Return (stereo_float32_audio, provenance_dict)."""


class EffectPlugin(BasePlugin):
    """Processes stereo float32 (N, 2) audio through DSP."""

    @abstractmethod
    def process(
        self,
        audio: np.ndarray,
        sample_rate: int,
        params: dict[str, Any],
    ) -> np.ndarray:
        """Return processed stereo float32 (M, 2) audio."""


class AnalyzerPlugin(BasePlugin):
    """Analyzes rendered audio and returns structured metrics/artifacts."""

    @abstractmethod
    def analyze(
        self,
        audio: np.ndarray,
        sample_rate: int,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        """Return JSON-serializable telemetry dict."""


class ExporterPlugin(BasePlugin):
    """Exports audio + metadata/QA reports to target delivery format."""

    @abstractmethod
    def export(
        self,
        audio: np.ndarray,
        sample_rate: int,
        output_path: Path,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        """Export and return delivery summary dict."""
