"""Core models, plugin interfaces, registry, and timeline engine."""

from sfxforge.core.models import (
    ClipSpec,
    FXNodeSpec,
    MarkerSpec,
    PatchOp,
    ProjectPatch,
    ProjectSpec,
    SFXProject,
    SourceSpec,
    TrackSpec,
    VariationRules,
)
from sfxforge.core.plugin_base import (
    AnalyzerPlugin,
    EffectPlugin,
    ExporterPlugin,
    ParamSpec,
    PluginKind,
    PluginMeta,
    SourcePlugin,
)
from sfxforge.core.registry import PluginRegistry, get_registry

__all__ = [
    "AnalyzerPlugin",
    "ClipSpec",
    "EffectPlugin",
    "ExporterPlugin",
    "FXNodeSpec",
    "MarkerSpec",
    "ParamSpec",
    "PatchOp",
    "PluginKind",
    "PluginMeta",
    "PluginRegistry",
    "ProjectPatch",
    "ProjectSpec",
    "SFXProject",
    "SourcePlugin",
    "SourceSpec",
    "TrackSpec",
    "VariationRules",
    "get_registry",
]
