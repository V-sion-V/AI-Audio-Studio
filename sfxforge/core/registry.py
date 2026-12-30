"""Dynamic PluginRegistry: discovers builtin + workspace custom plugins, supports hot-reload & scaffolding."""

from __future__ import annotations

import importlib
import importlib.util
import inspect
import sys
from pathlib import Path
from typing import TypeVar

from sfxforge.core.paths import get_install_root
from sfxforge.core.plugin_base import (
    AnalyzerPlugin,
    BasePlugin,
    EffectPlugin,
    ExporterPlugin,
    PluginKind,
    SourcePlugin,
)

T = TypeVar("T", bound=BasePlugin)


class PluginRegistry:
    """Central registry for all Source, Effect, Analyzer, and Exporter plugins."""

    def __init__(self, workspace_root: Path | None = None) -> None:
        self.workspace_root = (workspace_root or Path.cwd()).resolve()
        self._plugins: dict[PluginKind, dict[str, BasePlugin]] = {k: {} for k in PluginKind}
        self._plugin_sources: dict[str, str] = {}
        self.reload()

    def register(self, plugin: BasePlugin, origin: str = "builtin") -> None:
        meta = plugin.meta
        self._plugins[meta.kind][meta.name] = plugin
        self._plugin_sources[f"{meta.kind.value}:{meta.name}"] = origin

    def reload(self) -> dict[str, int]:
        """Clear and re-discover all built-in and workspace custom plugins."""
        for k in PluginKind:
            self._plugins[k].clear()
        self._plugin_sources.clear()

        self._discover_builtin()
        install_plugins = (get_install_root() / "plugins").resolve()
        workspace_plugins = (self.workspace_root / "plugins").resolve()
        self._discover_custom_dir(install_plugins)
        if workspace_plugins != install_plugins:
            self._discover_custom_dir(workspace_plugins)
        return {k.value: len(v) for k, v in self._plugins.items()}

    def _register_from_module(self, module: object, origin: str) -> None:
        for _, obj in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(obj, BasePlugin)
                and obj not in (BasePlugin, SourcePlugin, EffectPlugin, AnalyzerPlugin, ExporterPlugin)
                and not inspect.isabstract(obj)
                and hasattr(obj, "meta")
            ):
                instance = obj()
                self.register(instance, origin=origin)

    def _discover_builtin(self) -> None:
        builtin_modules = [
            "sfxforge.plugins.builtin.sources_synth",
            "sfxforge.plugins.builtin.sources_midi",
            "sfxforge.plugins.builtin.sources_io_ai",
            "sfxforge.plugins.builtin.effects_dsp",
            "sfxforge.plugins.builtin.analyzers_qa",
            "sfxforge.plugins.builtin.exporters_wav",
        ]
        for mod_name in builtin_modules:
            try:
                if mod_name in sys.modules:
                    mod = importlib.reload(sys.modules[mod_name])
                else:
                    mod = importlib.import_module(mod_name)
                self._register_from_module(mod, origin="builtin")
            except Exception as exc:
                # Non-fatal: report cleanly if optional module fails
                print(f"[SFXForge] Warning loading {mod_name}: {exc}", file=sys.stderr)

    def _discover_custom_dir(self, custom_root: Path) -> None:
        if not custom_root.exists():
            return
        for py_file in sorted(custom_root.rglob("*.py")):
            if py_file.name.startswith("_"):
                continue
            mod_name = f"sfxforge_custom_{py_file.stem}_{abs(hash(str(py_file))) % 100000}"
            try:
                spec = importlib.util.spec_from_file_location(mod_name, py_file)
                if spec and spec.loader:
                    mod = importlib.util.module_from_spec(spec)
                    sys.modules[mod_name] = mod
                    spec.loader.exec_module(mod)
                    self._register_from_module(mod, origin=str(py_file))
            except Exception as exc:
                print(f"[SFXForge] Warning loading custom plugin {py_file}: {exc}", file=sys.stderr)

    def get(self, kind: PluginKind, name: str) -> BasePlugin:
        bucket = self._plugins[kind]
        if name not in bucket:
            available = ", ".join(sorted(bucket.keys()))
            raise KeyError(f"Unknown {kind.value} plugin '{name}'. Available: [{available}]")
        return bucket[name]

    def get_source(self, name: str) -> SourcePlugin:
        return self.get(PluginKind.SOURCE, name)  # type: ignore[return-value]

    def get_effect(self, name: str) -> EffectPlugin:
        return self.get(PluginKind.EFFECT, name)  # type: ignore[return-value]

    def get_analyzer(self, name: str) -> AnalyzerPlugin:
        return self.get(PluginKind.ANALYZER, name)  # type: ignore[return-value]

    def get_exporter(self, name: str) -> ExporterPlugin:
        return self.get(PluginKind.EXPORTER, name)  # type: ignore[return-value]

    def list_plugins(self, kind: PluginKind | None = None) -> list[dict]:
        kinds = [kind] if kind else list(PluginKind)
        out = []
        for k in kinds:
            for name in sorted(self._plugins[k].keys()):
                p = self._plugins[k][name]
                d = p.meta.to_dict()
                d["origin"] = self._plugin_sources.get(f"{k.value}:{name}", "builtin")
                out.append(d)
        return out

    def scaffold_plugin(self, kind: str, name: str, description: str = "") -> Path:
        """Create a ready-to-edit custom plugin file in workspace plugins/<kind>s/<name>.py."""
        pk = PluginKind(kind)
        safe_name = "".join(ch if (ch.isalnum() or ch == "_") else "_" for ch in name.lower()).strip("_")
        class_name = "".join(part.capitalize() for part in safe_name.split("_")) + pk.value.capitalize() + "Plugin"
        folder = self.workspace_root / "plugins" / f"{pk.value}s"
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f"{safe_name}.py"
        if target.exists():
            raise FileExistsError(f"Plugin file already exists: {target}")

        desc = description or f"Custom {pk.value} plugin '{safe_name}'."

        if pk == PluginKind.SOURCE:
            code = f'''"""Custom SourcePlugin: {safe_name}."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from sfxforge.core.audio_utils import ensure_stereo
from sfxforge.core.plugin_base import ParamSpec, PluginKind, PluginMeta, SourcePlugin


class {class_name}(SourcePlugin):
    meta = PluginMeta(
        name="{safe_name}",
        kind=PluginKind.SOURCE,
        category="custom",
        description="{desc}",
        params=[
            ParamSpec("duration_ms", "float", 500.0, 20.0, 10000.0, 10.0, unit="ms", description="Output duration"),
            ParamSpec("freq_hz", "float", 440.0, 20.0, 12000.0, 10.0, unit="Hz", description="Fundamental frequency"),
            ParamSpec("gain", "float", 0.6, 0.0, 1.0, 0.05, description="Output amplitude"),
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
        n = max(16, int(round(float(p["duration_ms"]) * sample_rate / 1000.0)))
        t = np.arange(n, dtype=np.float32) / float(sample_rate)
        env = np.exp(-t * 6.0)
        sig = np.sin(2.0 * np.pi * float(p["freq_hz"]) * t) * env * float(p["gain"])
        return ensure_stereo(sig), {{"source": "custom_plugin:{safe_name}", "license": "Original/CC0"}}
'''
        elif pk == PluginKind.EFFECT:
            code = f'''"""Custom EffectPlugin: {safe_name}."""

from __future__ import annotations

from typing import Any

import numpy as np

from sfxforge.core.audio_utils import ensure_stereo
from sfxforge.core.plugin_base import EffectPlugin, ParamSpec, PluginKind, PluginMeta


class {class_name}(EffectPlugin):
    meta = PluginMeta(
        name="{safe_name}",
        kind=PluginKind.EFFECT,
        category="custom",
        description="{desc}",
        params=[
            ParamSpec("mix", "float", 0.5, 0.0, 1.0, 0.05, description="Dry/wet mix"),
        ],
    )

    def process(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> np.ndarray:
        p = self.meta.resolve_params(params)
        dry = ensure_stereo(audio)
        wet = dry.copy()
        mix = float(np.clip(p["mix"], 0.0, 1.0))
        return (dry * (1.0 - mix) + wet * mix).astype(np.float32)
'''
        elif pk == PluginKind.ANALYZER:
            code = f'''"""Custom AnalyzerPlugin: {safe_name}."""

from __future__ import annotations

from typing import Any

import numpy as np

from sfxforge.core.plugin_base import AnalyzerPlugin, ParamSpec, PluginKind, PluginMeta


class {class_name}(AnalyzerPlugin):
    meta = PluginMeta(
        name="{safe_name}",
        kind=PluginKind.ANALYZER,
        category="custom",
        description="{desc}",
        params=[],
    )

    def analyze(self, audio: np.ndarray, sample_rate: int, params: dict[str, Any]) -> dict[str, Any]:
        return {{"samples": int(len(audio)), "sample_rate": int(sample_rate)}}
'''
        else:
            code = f'''"""Custom ExporterPlugin: {safe_name}."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from sfxforge.core.audio_utils import save_wav
from sfxforge.core.plugin_base import ExporterPlugin, PluginKind, PluginMeta


class {class_name}(ExporterPlugin):
    meta = PluginMeta(
        name="{safe_name}",
        kind=PluginKind.EXPORTER,
        category="custom",
        description="{desc}",
        params=[],
    )

    def export(
        self, audio: np.ndarray, sample_rate: int, output_path: Path, params: dict[str, Any]
    ) -> dict[str, Any]:
        saved = save_wav(output_path, audio, sample_rate)
        return {{"path": str(saved)}}
'''
        target.write_text(code, encoding="utf-8")
        self.reload()
        return target


_DEFAULT_REGISTRY: PluginRegistry | None = None


def get_registry(workspace_root: Path | None = None) -> PluginRegistry:
    global _DEFAULT_REGISTRY
    if _DEFAULT_REGISTRY is None or (
        workspace_root is not None and _DEFAULT_REGISTRY.workspace_root != workspace_root.resolve()
    ):
        _DEFAULT_REGISTRY = PluginRegistry(workspace_root=workspace_root)
    return _DEFAULT_REGISTRY
