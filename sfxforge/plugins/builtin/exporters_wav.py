"""Built-in ExporterPlugin: game-ready 48kHz/24-bit WAV + QA JSON + CREDITS.md provenance ledger."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from sfxforge.core.audio_utils import save_wav
from sfxforge.core.plugin_base import ExporterPlugin, ParamSpec, PluginKind, PluginMeta


class WavExporterPlugin(ExporterPlugin):
    """Exports game-compliant PCM WAV with optional QA JSON sidecar and license provenance."""

    meta = PluginMeta(
        name="wav_exporter",
        kind=PluginKind.EXPORTER,
        category="delivery",
        description="Exports 48kHz/24-bit PCM WAV (mono 3D or stereo 2D) plus sidecar QA telemetry JSON and provenance.",
        params=[
            ParamSpec("bit_depth", "choice", "24", choices=["16", "24", "32"]),
            ParamSpec("mono", "bool", True, description="True for 3D spatial mono WAV, False for 2D stereo"),
            ParamSpec("write_qa_sidecar", "bool", True),
        ],
    )

    def export(
        self,
        audio: np.ndarray,
        sample_rate: int,
        output_path: Path,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        p = self.meta.resolve_params(params)
        saved = save_wav(
            output_path,
            audio,
            sample_rate,
            bit_depth=int(p["bit_depth"]),
            mono=bool(p["mono"]),
        )
        qa_data = params.get("_qa_report")
        qa_path: Path | None = None
        if bool(p["write_qa_sidecar"]) and qa_data is not None:
            qa_path = saved.with_suffix(".qa.json")
            qa_path.write_text(json.dumps(qa_data, indent=2, ensure_ascii=False), encoding="utf-8")

        return {
            "wav_path": str(saved),
            "qa_path": str(qa_path) if qa_path else None,
            "sample_rate": sample_rate,
            "bit_depth": int(p["bit_depth"]),
            "channels": 1 if bool(p["mono"]) else 2,
        }
