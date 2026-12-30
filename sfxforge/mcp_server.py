"""Zero-dependency stdio JSON-RPC 2.0 MCP server exposing SFXForge tools directly to AI Agents."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

from sfxforge.core.audio_utils import load_audio_file
from sfxforge.core.engine import SFXEngine
from sfxforge.core.models import ProjectPatch, SFXProject
from sfxforge.core.plugin_base import PluginKind
from sfxforge.core.registry import get_registry
from sfxforge.library.freesound import FreesoundClient
from sfxforge.library.manager import SFXLibraryManager
from sfxforge.library.soundfonts import FREE_SOUNDFONTS, GM_PROGRAMS, SoundFontManager


TOOLS_SPEC = [
    {
        "name": "sfx_list_plugins",
        "description": "List all available Source, Effect, Analyzer, and Exporter plugins (including custom plugins).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["source", "effect", "analyzer", "exporter"]},
                "reload": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "sfx_get_plugin_schema",
        "description": "Inspect the full parameter schema (names, types, ranges, defaults) of a plugin.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["source", "effect", "analyzer", "exporter"]},
                "name": {"type": "string"},
            },
            "required": ["kind", "name"],
        },
    },
    {
        "name": "sfx_scaffold_plugin",
        "description": "Create a new custom plugin skeleton inside workspace `plugins/` so the engine can be extended dynamically.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["source", "effect", "analyzer", "exporter"]},
                "name": {"type": "string"},
                "description": {"type": "string"},
            },
            "required": ["kind", "name"],
        },
    },
    {
        "name": "sfx_search_library",
        "description": "Search the indexed local free CC0 SFX library by keywords and optional UCS category.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "category": {"type": "string"},
                "top_k": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "sfx_render_project",
        "description": "Render an `.sfxproj.json` project into 48kHz/24-bit WAV file(s) with QA telemetry and optional spectrogram PNG & variation reel.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {"type": "string"},
                "output_dir": {"type": "string"},
                "variations": {"type": "integer", "default": 1},
                "with_report": {"type": "boolean", "default": True},
                "with_reel": {"type": "boolean", "default": False},
            },
            "required": ["project_path", "output_dir"],
        },
    },
    {
        "name": "sfx_analyze_audio",
        "description": "Run objective DSP telemetry QA (LUFS, True Peak, 7-band spectrum, onset, phase) and optional spectrogram PNG on a WAV file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "audio_path": {"type": "string"},
                "target_lufs": {"type": "number", "default": -16.0},
                "hit_point_ms": {"type": "number", "default": -1.0},
                "spectrogram_path": {"type": "string"},
            },
            "required": ["audio_path"],
        },
    },
    {
        "name": "sfx_apply_patch",
        "description": "Apply a structured Critic JSON Patch object to an `.sfxproj.json` project file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_path": {"type": "string"},
                "patch": {"type": "object"},
            },
            "required": ["project_path", "patch"],
        },
    },
    {
        "name": "sfx_list_soundfonts",
        "description": "List installed SoundFonts (.sf2) and General MIDI instrument program presets for `midi_instrument`.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "sfx_freesound_search",
        "description": "Search Freesound.org via the user's configured API v2 key (defaults strictly to CC0 license).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "license_filter": {"type": "string", "enum": ["cc0", "cc-by", "any"], "default": "cc0"},
                "max_duration_sec": {"type": "number", "default": 6.0},
                "top_k": {"type": "integer", "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "sfx_freesound_pull",
        "description": "Download a Freesound sound ID into the local library as 48kHz WAV with license sidecar and rebuild index.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "sound_id": {"type": "integer"},
                "to_library": {"type": "boolean", "default": True},
            },
            "required": ["sound_id"],
        },
    },
]


def _handle_tool_call(name: str, args: dict[str, Any], workspace_root: Path) -> Any:
    reg = get_registry(workspace_root)
    engine = SFXEngine(registry=reg, workspace_root=workspace_root)

    if name == "sfx_list_plugins":
        if args.get("reload"):
            reg.reload()
        kind = PluginKind(args["kind"]) if args.get("kind") else None
        return reg.list_plugins(kind)

    if name == "sfx_get_plugin_schema":
        p = reg.get(PluginKind(args["kind"]), args["name"])
        return p.meta.to_dict()

    if name == "sfx_scaffold_plugin":
        path = reg.scaffold_plugin(args["kind"], args["name"], args.get("description", ""))
        return {"created": str(path)}

    if name == "sfx_search_library":
        mgr = SFXLibraryManager(workspace_root)
        return mgr.search(args["query"], category=args.get("category"), top_k=int(args.get("top_k", 10)))

    if name == "sfx_render_project":
        proj_path = (workspace_root / args["project_path"]).resolve() if not Path(args["project_path"]).is_absolute() else Path(args["project_path"])
        out_dir = (workspace_root / args["output_dir"]).resolve() if not Path(args["output_dir"]).is_absolute() else Path(args["output_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        proj = SFXProject.load(proj_path)
        n_var = max(1, int(args.get("variations", 1)))
        qa_a = reg.get_analyzer("telemetry_qa")
        vis_a = reg.get_analyzer("visual_report")
        exp = reg.get_exporter("wav_exporter")
        outputs = []
        wav_paths = []
        for v in range(n_var):
            res = engine.render(proj, variation_index=v)
            qa = qa_a.analyze(
                res.audio,
                res.sample_rate,
                {
                    "target_lufs": proj.spec.target_lufs,
                    "true_peak_max_dbtp": proj.spec.true_peak_ceiling_dbtp + 0.5,
                    "hit_point_ms": proj.spec.hit_point_ms if proj.spec.hit_point_ms is not None else -1.0,
                    "is_loop": proj.spec.asset_type in ("loop", "ambience"),
                },
            )
            wav_p = out_dir / (f"{proj.asset_id}_{v + 1:02d}.wav" if n_var > 1 else f"{proj.asset_id}.wav")
            einfo = exp.export(
                res.audio,
                res.sample_rate,
                wav_p,
                {"bit_depth": str(proj.spec.bit_depth), "mono": proj.spec.spatial_mode == "3d_mono", "write_qa_sidecar": bool(args.get("with_report", True)), "_qa_report": qa},
            )
            png_p = None
            if args.get("with_report", True) and v == 0:
                png_p = vis_a.analyze(
                    res.audio,
                    res.sample_rate,
                    {"output_path": str(wav_p.with_suffix(".png")), "title": proj.asset_id, "hit_point_ms": proj.spec.hit_point_ms or -1.0},
                )["png_path"]
            wav_paths.append(einfo["wav_path"])
            outputs.append({"variation": v + 1, "wav": einfo["wav_path"], "png": png_p, "qa": qa})

        reel_info = None
        if args.get("with_reel") and len(wav_paths) > 1:
            reel_wav = out_dir / f"{proj.asset_id}_audition_reel.wav"
            reel_info = reg.get_analyzer("variation_diversity").analyze(
                np.zeros((10, 2), dtype=np.float32),
                proj.spec.sample_rate,
                {"file_paths": ",".join(wav_paths), "reel_output_path": str(reel_wav)},
            )
        return {"asset_id": proj.asset_id, "outputs": outputs, "reel": reel_info}

    if name == "sfx_analyze_audio":
        ap = Path(args["audio_path"])
        if not ap.is_absolute():
            ap = (workspace_root / ap).resolve()
        audio, sr = load_audio_file(ap)
        qa = reg.get_analyzer("telemetry_qa").analyze(
            audio,
            sr,
            {"target_lufs": float(args.get("target_lufs", -16.0)), "hit_point_ms": float(args.get("hit_point_ms", -1.0))},
        )
        if args.get("spectrogram_path"):
            qa["spectrogram_png"] = reg.get_analyzer("visual_report").analyze(
                audio, sr, {"output_path": args["spectrogram_path"], "title": ap.name}
            )["png_path"]
        return qa

    if name == "sfx_apply_patch":
        pp = Path(args["project_path"])
        if not pp.is_absolute():
            pp = (workspace_root / pp).resolve()
        proj = SFXProject.load(pp)
        patch_obj = ProjectPatch.model_validate(args["patch"])
        updated, changelog = engine.apply_patch(proj, patch_obj)
        updated.save(pp)
        return {"saved": str(pp), "changelog": changelog}

    if name == "sfx_list_soundfonts":
        sf_mgr = SoundFontManager(workspace_root)
        return {"installed": sf_mgr.list_installed(), "available": FREE_SOUNDFONTS, "gm_programs": GM_PROGRAMS}

    if name == "sfx_freesound_search":
        client = FreesoundClient(workspace_root)
        return client.search(
            query=args["query"],
            license_filter=args.get("license_filter", "cc0"),
            max_duration_sec=float(args.get("max_duration_sec", 6.0)),
            page_size=int(args.get("top_k", 10)),
        )

    if name == "sfx_freesound_pull":
        client = FreesoundClient(workspace_root)
        pulled = client.pull_sound(int(args["sound_id"]), to_library=bool(args.get("to_library", True)))
        idx = SFXLibraryManager(workspace_root).build_index() if args.get("to_library", True) else None
        return {"pulled": pulled, "index": idx}

    raise ValueError(f"Unknown MCP tool: {name}")


def run_mcp_stdio(workspace_root: Path | None = None) -> None:
    ws = (workspace_root or Path.cwd()).resolve()
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req_id = None
        try:
            msg = json.loads(line)
            req_id = msg.get("id")
            method = msg.get("method", "")
            params = msg.get("params") or {}

            if method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "sfxforge-mcp", "version": "0.1.0"},
                }
            elif method == "notifications/initialized":
                continue
            elif method == "tools/list":
                result = {"tools": TOOLS_SPEC}
            elif method == "tools/call":
                tool_name = params["name"]
                tool_args = params.get("arguments") or {}
                out = _handle_tool_call(tool_name, tool_args, ws)
                result = {"content": [{"type": "text", "text": json.dumps(out, indent=2, ensure_ascii=False)}]}
            else:
                result = {}

            if req_id is not None:
                sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result}) + "\n")
                sys.stdout.flush()
        except Exception as exc:
            if req_id is not None:
                err = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}
                sys.stdout.write(json.dumps(err) + "\n")
                sys.stdout.flush()
