"""Agent-friendly & Human-friendly CLI for SFXForge (`sfxforge ...`)."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import click
from rich.console import Console
from rich.table import Table

from sfxforge.core.audio_utils import load_audio_file
from sfxforge.core.engine import SFXEngine
from sfxforge.core.models import ProjectPatch, ProjectSpec, SFXProject
from sfxforge.core.paths import get_install_root, get_models_dir
from sfxforge.core.plugin_base import PluginKind
from sfxforge.core.registry import get_registry
from sfxforge.library.freesound import FreesoundClient
from sfxforge.library.manager import DEFAULT_CC0_PACK_KEYS, FREE_CC0_PACKS, SFXLibraryManager
from sfxforge.library.soundfonts import FREE_SOUNDFONTS, GM_PROGRAMS, SoundFontManager

console = Console()


def _emit_json(data: Any) -> None:
    click.echo(json.dumps(data, indent=2, ensure_ascii=False))


@click.group()
@click.option("--workspace", type=click.Path(path_type=Path), default=None, help="Workspace root directory (defaults to CWD).")
@click.pass_context
def main(ctx: click.Context, workspace: Path | None) -> None:
    """SFXForge — Plugin-first pure-Python game SFX mini-DAW & AI Sound Designer workflow."""
    ctx.ensure_object(dict)
    ctx.obj["workspace"] = (workspace or Path.cwd()).resolve()


@main.command()
@click.option("--json-out", is_flag=True, help="Output structured JSON.")
@click.pass_context
def doctor(ctx: click.Context, json_out: bool) -> None:
    """Check Python environment, GPU, FFmpeg, optional AI stack, plugins, and CC0 library."""
    ws: Path = ctx.obj["workspace"]
    reg = get_registry(ws)
    lib = SFXLibraryManager(ws)

    gpu_info = "none"
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if res.returncode == 0 and res.stdout.strip():
            gpu_info = res.stdout.strip()
    except Exception:
        pass

    torch_info = "not installed"
    try:
        import torch

        torch_info = f"{torch.__version__} (cuda={torch.cuda.is_available()})"
    except ImportError:
        pass

    pedalboard_ok = False
    try:
        import pedalboard  # noqa: F401

        pedalboard_ok = True
    except ImportError:
        pass

    sf_mgr = SoundFontManager(ws)
    fs_configured = False
    try:
        FreesoundClient(ws).get_api_key()
        fs_configured = True
    except Exception:
        pass

    report = {
        "install_root": str(get_install_root()),
        "workspace": str(ws),
        "models_hf_home": str(get_models_dir()),
        "python": sys.version.split()[0],
        "ffmpeg": shutil.which("ffmpeg") or "missing",
        "gpu": gpu_info,
        "pytorch": torch_info,
        "pedalboard_vst3": pedalboard_ok,
        "plugins": {k.value: len(reg.list_plugins(k)) for k in PluginKind},
        "library_root": str(lib.library_root),
        "library_indexed_samples": len(lib.load_index()),
        "soundfonts_installed": [s["filename"] for s in sf_mgr.list_installed()],
        "freesound_api_configured": fs_configured,
    }
    if json_out:
        _emit_json(report)
        return

    table = Table(title="SFXForge Environment Doctor")
    table.add_column("Component", style="cyan")
    table.add_column("Status", style="green")
    for k, v in report.items():
        table.add_row(str(k), json.dumps(v, ensure_ascii=False) if isinstance(v, dict) else str(v))
    console.print(table)


# ---------------------------------------------------------------------------
# Plugin Commands (Everything is a Plugin!)
# ---------------------------------------------------------------------------
@main.group()
def plugin() -> None:
    """Inspect, reload, or scaffold Source/Effect/Analyzer/Exporter plugins."""


@plugin.command("list")
@click.option("--kind", type=click.Choice(["source", "effect", "analyzer", "exporter"]), default=None)
@click.option("--json-out", is_flag=True)
@click.pass_context
def plugin_list(ctx: click.Context, kind: str | None, json_out: bool) -> None:
    reg = get_registry(ctx.obj["workspace"])
    items = reg.list_plugins(PluginKind(kind) if kind else None)
    if json_out:
        _emit_json(items)
        return
    table = Table(title=f"Registered Plugins ({len(items)})")
    table.add_column("Kind", style="magenta")
    table.add_column("Name", style="cyan")
    table.add_column("Category", style="yellow")
    table.add_column("Description")
    table.add_column("Origin", style="dim")
    for it in items:
        origin = "builtin" if it["origin"] == "builtin" else Path(it["origin"]).name
        table.add_row(it["kind"], it["name"], it["category"], it["description"], origin)
    console.print(table)


@plugin.command("schema")
@click.argument("kind", type=click.Choice(["source", "effect", "analyzer", "exporter"]))
@click.argument("name")
@click.pass_context
def plugin_schema(ctx: click.Context, kind: str, name: str) -> None:
    reg = get_registry(ctx.obj["workspace"])
    p = reg.get(PluginKind(kind), name)
    _emit_json(p.meta.to_dict())


@plugin.command("scaffold")
@click.argument("kind", type=click.Choice(["source", "effect", "analyzer", "exporter"]))
@click.argument("name")
@click.option("--description", "-d", default="", help="Plugin description.")
@click.pass_context
def plugin_scaffold(ctx: click.Context, kind: str, name: str, description: str) -> None:
    """Create a brand-new custom plugin file in workspace `plugins/` and register it immediately."""
    reg = get_registry(ctx.obj["workspace"])
    created = reg.scaffold_plugin(kind, name, description=description)
    _emit_json({"status": "created", "kind": kind, "name": name, "path": str(created)})


# ---------------------------------------------------------------------------
# Project Commands
# ---------------------------------------------------------------------------
@main.group()
def project() -> None:
    """Create and inspect `.sfxproj.json` multi-track projects."""


@project.command("init")
@click.argument("path", type=click.Path(path_type=Path))
@click.option("--asset-id", required=True)
@click.option("--title", default="")
@click.option("--ucs", default="MISC")
@click.option("--spatial", type=click.Choice(["3d_mono", "2d_stereo"]), default="3d_mono")
@click.option("--type", "asset_type", type=click.Choice(["one_shot", "loop", "ui", "ambience"]), default="one_shot")
def project_init(path: Path, asset_id: str, title: str, ucs: str, spatial: str, asset_type: str) -> None:
    proj = SFXProject(
        asset_id=asset_id,
        title=title or asset_id,
        ucs_category=ucs,
        spec=ProjectSpec(spatial_mode=spatial, asset_type=asset_type),  # type: ignore[arg-type]
    )
    saved = proj.save(path)
    _emit_json({"status": "created", "path": str(saved)})


@project.command("show")
@click.argument("path", type=click.Path(exists=True, path_type=Path))
def project_show(path: Path) -> None:
    proj = SFXProject.load(path)
    _emit_json(proj.model_dump())


# ---------------------------------------------------------------------------
# Render, Analyze, Patch, Variation Reel
# ---------------------------------------------------------------------------
@main.command()
@click.argument("project_path", type=click.Path(exists=True, path_type=Path))
@click.option("-o", "--output", type=click.Path(path_type=Path), required=True, help="Output WAV file or directory.")
@click.option("--variations", type=int, default=1, help="Number of variations to render (1 = Hero only).")
@click.option("--report", is_flag=True, help="Generate Waveform + Spectrogram PNG and QA JSON sidecar.")
@click.option("--reel", is_flag=True, help="When rendering multiple variations, also build audition_reel.wav.")
@click.option("--solo-track", default=None, help="Optional Track ID to solo-render.")
@click.option("--json-out", is_flag=True, help="Output machine-readable JSON summary.")
@click.pass_context
def render(
    ctx: click.Context,
    project_path: Path,
    output: Path,
    variations: int,
    report: bool,
    reel: bool,
    solo_track: str | None,
    json_out: bool,
) -> None:
    """Render an SFXForge project to 48kHz/24-bit WAV(s) with QA telemetry."""
    ws: Path = ctx.obj["workspace"]
    reg = get_registry(ws)
    engine = SFXEngine(registry=reg, workspace_root=ws)
    proj = SFXProject.load(project_path)
    qa_analyzer = reg.get_analyzer("telemetry_qa")
    vis_analyzer = reg.get_analyzer("visual_report")
    exporter = reg.get_exporter("wav_exporter")

    is_dir = output.suffix.lower() != ".wav" or variations > 1
    out_dir = output if output.suffix.lower() != ".wav" else output.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    rendered_items: list[dict[str, Any]] = []
    wav_paths: list[str] = []
    all_provenance: list[dict[str, Any]] = []

    for v in range(max(1, variations)):
        res = engine.render(proj, variation_index=v, solo_track_id=solo_track)
        qa = qa_analyzer.analyze(
            res.audio,
            res.sample_rate,
            {
                "target_lufs": proj.spec.target_lufs,
                "true_peak_max_dbtp": proj.spec.true_peak_ceiling_dbtp + 0.5,
                "hit_point_ms": proj.spec.hit_point_ms if proj.spec.hit_point_ms is not None else -1.0,
                "is_loop": proj.spec.asset_type in ("loop", "ambience"),
            },
        )
        if not is_dir and variations == 1:
            wav_target = output
        else:
            suffix = f"_{v + 1:02d}.wav" if variations > 1 else ".wav"
            wav_target = out_dir / f"{proj.asset_id}{suffix}"

        exp = exporter.export(
            res.audio,
            res.sample_rate,
            wav_target,
            {
                "bit_depth": str(proj.spec.bit_depth),
                "mono": proj.spec.spatial_mode == "3d_mono",
                "write_qa_sidecar": report,
                "_qa_report": qa,
            },
        )
        png_path = None
        if report and v == 0:
            vis = vis_analyzer.analyze(
                res.audio,
                res.sample_rate,
                {
                    "output_path": str(wav_target.with_suffix(".png")),
                    "title": f"{proj.asset_id} ({proj.spec.spatial_mode}, {qa['integrated_lufs']} LUFS, {qa['true_peak_dbtp']} dBTP)",
                    "hit_point_ms": proj.spec.hit_point_ms if proj.spec.hit_point_ms is not None else -1.0,
                },
            )
            png_path = vis["png_path"]

        wav_paths.append(exp["wav_path"])
        all_provenance.extend(res.provenance)
        rendered_items.append({"variation": v + 1, "wav": exp["wav_path"], "png": png_path, "qa": qa})

    reel_info = None
    if reel and len(wav_paths) > 1:
        div = reg.get_analyzer("variation_diversity")
        reel_wav = out_dir / f"{proj.asset_id}_audition_reel.wav"
        reel_info = div.analyze(
            res.audio,
            proj.spec.sample_rate,
            {"file_paths": ",".join(wav_paths), "reel_output_path": str(reel_wav)},
        )

    # Write CREDITS.md provenance ledger in output directory
    credits_lines = [f"# Audio Provenance & Credits — {proj.asset_id}\n"]
    seen = set()
    for pr in all_provenance:
        key = (pr.get("source"), pr.get("license"))
        if key in seen:
            continue
        seen.add(key)
        credits_lines.append(f"- `{pr.get('source')}` — License: **{pr.get('license', 'Unknown')}**")
    (out_dir / f"{proj.asset_id}_CREDITS.md").write_text("\n".join(credits_lines) + "\n", encoding="utf-8")

    summary = {"asset_id": proj.asset_id, "renders": rendered_items, "variation_reel": reel_info}
    if json_out:
        _emit_json(summary)
        return

    for it in rendered_items:
        q = it["qa"]
        badge = "[green]PASS[/green]" if q["passed"] else "[red]FAIL[/red]"
        console.print(
            f"{badge} v{it['variation']:02d} -> [cyan]{it['wav']}[/cyan] | "
            f"{q['duration_ms']}ms | {q['integrated_lufs']} LUFS | {q['true_peak_dbtp']} dBTP | centroid {q['spectral_centroid_hz']}Hz"
        )
        for w in q["warnings"]:
            console.print(f"  [yellow]WARN:[/yellow] {w}")
        for f in q["failures"]:
            console.print(f"  [red]FAIL:[/red] {f}")
    if reel_info:
        console.print(
            f"[bold magenta]Audition Reel:[/bold magenta] {reel_info['audition_reel_wav']} "
            f"(sim min={reel_info['min_similarity']}, max={reel_info['max_similarity']})"
        )


@main.command()
@click.argument("audio_path", type=click.Path(exists=True, path_type=Path))
@click.option("--target-lufs", type=float, default=-16.0)
@click.option("--hit-point-ms", type=float, default=-1.0)
@click.option("--is-loop", is_flag=True)
@click.option("--spectrogram", type=click.Path(path_type=Path), default=None)
@click.pass_context
def analyze(
    ctx: click.Context,
    audio_path: Path,
    target_lufs: float,
    hit_point_ms: float,
    is_loop: bool,
    spectrogram: Path | None,
) -> None:
    """Run objective DSP telemetry QA & optional waveform/spectrogram chart on any WAV."""
    reg = get_registry(ctx.obj["workspace"])
    audio, sr = load_audio_file(audio_path)
    qa = reg.get_analyzer("telemetry_qa").analyze(
        audio,
        sr,
        {"target_lufs": target_lufs, "hit_point_ms": hit_point_ms, "is_loop": is_loop},
    )
    if spectrogram is not None:
        vis = reg.get_analyzer("visual_report").analyze(
            audio,
            sr,
            {"output_path": str(spectrogram), "title": audio_path.name, "hit_point_ms": hit_point_ms},
        )
        qa["spectrogram_png"] = vis["png_path"]
    _emit_json(qa)


@main.command()
@click.argument("project_path", type=click.Path(exists=True, path_type=Path))
@click.argument("patch_path", type=click.Path(exists=True, path_type=Path))
@click.option("--out", type=click.Path(path_type=Path), default=None, help="Save patched project to new path (defaults to in-place).")
@click.pass_context
def patch(ctx: click.Context, project_path: Path, patch_path: Path, out: Path | None) -> None:
    """Apply a structured Critic JSON Patch to an SFXProject."""
    ws: Path = ctx.obj["workspace"]
    engine = SFXEngine(workspace_root=ws)
    proj = SFXProject.load(project_path)
    patch_obj = ProjectPatch.model_validate(json.loads(patch_path.read_text(encoding="utf-8")))
    patched, changelog = engine.apply_patch(proj, patch_obj)
    target = out or project_path
    patched.save(target)
    _emit_json({"status": "patched", "path": str(target), "changelog": changelog})


@main.command()
@click.argument("wav_files", nargs=-1, type=click.Path(exists=True, path_type=Path))
@click.option("-o", "--output", type=click.Path(path_type=Path), required=True)
@click.option("--gap-ms", type=float, default=420.0)
@click.pass_context
def reel(ctx: click.Context, wav_files: tuple[Path, ...], output: Path, gap_ms: float) -> None:
    """Concatenate variation WAVs into a single Audition Reel + similarity matrix."""
    reg = get_registry(ctx.obj["workspace"])
    div = reg.get_analyzer("variation_diversity")
    import numpy as np

    res = div.analyze(
        np.zeros((10, 2), dtype=np.float32),
        48000,
        {"file_paths": ",".join(str(p) for p in wav_files), "reel_output_path": str(output), "gap_ms": gap_ms},
    )
    _emit_json(res)


# ---------------------------------------------------------------------------
# Library Commands (Free Commercial CC0 SFX)
# ---------------------------------------------------------------------------
@main.group()
def library() -> None:
    """Download, index, and search free commercial CC0 SFX libraries."""


@library.command("packs")
def library_packs() -> None:
    _emit_json(FREE_CC0_PACKS)


@library.command("sync-free")
@click.option("--packs", default=",".join(DEFAULT_CC0_PACK_KEYS), help="Comma-separated pack keys.")
@click.pass_context
def library_sync(ctx: click.Context, packs: str) -> None:
    mgr = SFXLibraryManager(ctx.obj["workspace"])
    keys = [p.strip() for p in packs.split(",") if p.strip()]
    res = mgr.sync_free_packs(keys)
    _emit_json(res)


@library.command("freesound-auth")
@click.argument("api_key")
@click.pass_context
def library_freesound_auth(ctx: click.Context, api_key: str) -> None:
    """Save your Freesound API v2 key locally (git-ignored) and verify connectivity."""
    client = FreesoundClient(ctx.obj["workspace"])
    saved = client.save_api_key(api_key)
    test = client.search("click", license_filter="cc0", page_size=1)
    _emit_json({"status": "authenticated", "secrets_file": str(saved), "sample_probe": test})


@library.command("freesound-search")
@click.argument("query")
@click.option("--license", "license_filter", type=click.Choice(["cc0", "cc-by", "any"]), default="cc0")
@click.option("--max-dur", type=float, default=6.0)
@click.option("--top", type=int, default=12)
@click.pass_context
def library_freesound_search(ctx: click.Context, query: str, license_filter: str, max_dur: float, top: int) -> None:
    """Search Freesound.org online library via API v2."""
    client = FreesoundClient(ctx.obj["workspace"])
    _emit_json(client.search(query=query, license_filter=license_filter, max_duration_sec=max_dur, page_size=top))


@library.command("freesound-pull")
@click.argument("sound_id", type=int)
@click.option("--to-library/--cache-only", default=True, help="Save persistently into library/freesound/ and re-index.")
@click.pass_context
def library_freesound_pull(ctx: click.Context, sound_id: int, to_library: bool) -> None:
    """Download a Freesound asset (converted to 48kHz/24-bit WAV + license sidecar) and index it."""
    ws: Path = ctx.obj["workspace"]
    client = FreesoundClient(ws)
    pulled = client.pull_sound(sound_id, to_library=to_library, convert_wav_48k=True)
    idx = SFXLibraryManager(ws).build_index() if to_library else None
    _emit_json({"pulled": pulled, "index": idx})


# ---------------------------------------------------------------------------
# SoundFont & MIDI Instrument Commands
# ---------------------------------------------------------------------------
@main.group()
def soundfont() -> None:
    """Manage open-source commercial SoundFonts (.sf2) for MIDI instrument synthesis."""


@soundfont.command("list")
@click.pass_context
def soundfont_list(ctx: click.Context) -> None:
    mgr = SoundFontManager(ctx.obj["workspace"])
    _emit_json({"installed": mgr.list_installed(), "available_free_packs": FREE_SOUNDFONTS})


@soundfont.command("sync")
@click.option("--pack", default="musescore_general", help="SoundFont key (default: musescore_general).")
@click.pass_context
def soundfont_sync(ctx: click.Context, pack: str) -> None:
    """Download a commercial-safe open-source GM SoundFont (.sf2)."""
    mgr = SoundFontManager(ctx.obj["workspace"])
    _emit_json(mgr.sync(pack))


@soundfont.command("presets")
def soundfont_presets() -> None:
    """List common General MIDI instrument program numbers usable with `midi_instrument`."""
    _emit_json(GM_PROGRAMS)


@library.command("index")
@click.pass_context
def library_index(ctx: click.Context) -> None:
    mgr = SFXLibraryManager(ctx.obj["workspace"])
    _emit_json(mgr.build_index())


@library.command("search")
@click.argument("query")
@click.option("--category", default=None)
@click.option("--top", type=int, default=12)
@click.pass_context
def library_search(ctx: click.Context, query: str, category: str | None, top: int) -> None:
    mgr = SFXLibraryManager(ctx.obj["workspace"])
    _emit_json(mgr.search(query=query, category=category, top_k=top))


# ---------------------------------------------------------------------------
# GUI & MCP Commands
# ---------------------------------------------------------------------------
@main.command()
@click.argument("project_path", required=False, type=click.Path(path_type=Path))
@click.option("--port", type=int, default=8765)
@click.option("--no-browser", is_flag=True)
@click.pass_context
def gui(ctx: click.Context, project_path: Path | None, port: int, no_browser: bool) -> None:
    """Launch the REAPER-inspired local interactive Web Studio GUI."""
    from sfxforge.gui.server import launch_gui

    launch_gui(
        workspace_root=ctx.obj["workspace"],
        initial_project=project_path,
        port=port,
        open_browser=not no_browser,
    )


@main.command()
@click.pass_context
def mcp(ctx: click.Context) -> None:
    """Run SFXForge as a stdio JSON-RPC MCP server for AI Agents."""
    from sfxforge.mcp_server import run_mcp_stdio

    run_mcp_stdio(workspace_root=ctx.obj["workspace"])


if __name__ == "__main__":
    main()
