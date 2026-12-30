"""Automated test suite for SFXForge core engine, dynamic plugin loading, QA, and patching."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from sfxforge.core.engine import SFXEngine
from sfxforge.core.models import (
    ClipSpec,
    FXNodeSpec,
    PatchOp,
    ProjectPatch,
    ProjectSpec,
    SFXProject,
    SourceSpec,
    TrackSpec,
    VariationRules,
)
from sfxforge.core.plugin_base import PluginKind
from sfxforge.core.registry import PluginRegistry


def test_builtin_plugins_discovered(tmp_path: Path) -> None:
    reg = PluginRegistry(workspace_root=tmp_path)
    sources = {p["name"] for p in reg.list_plugins(PluginKind.SOURCE)}
    effects = {p["name"] for p in reg.list_plugins(PluginKind.EFFECT)}
    analyzers = {p["name"] for p in reg.list_plugins(PluginKind.ANALYZER)}
    exporters = {p["name"] for p in reg.list_plugins(PluginKind.EXPORTER)}

    assert {"whoosh_synth", "metallic_modal_synth", "impact_sub_synth", "bow_string_synth", "blackpowder_synth", "magic_arcane_synth", "noise_texture_synth", "midi_instrument", "audio_file", "library_search", "local_ai_t2a"}.issubset(sources)
    assert {"eq_filter", "transient_shaper", "compressor", "saturation", "reverb_conv", "delay_shimmer", "limiter"}.issubset(effects)
    assert {"telemetry_qa", "visual_report", "variation_diversity"}.issubset(analyzers)
    assert "wav_exporter" in exporters


def test_dynamic_plugin_scaffold_and_hot_reload(tmp_path: Path) -> None:
    reg = PluginRegistry(workspace_root=tmp_path)
    created = reg.scaffold_plugin("source", "dragon_wing_flap", description="Custom test source")
    assert created.exists()
    # Immediately available after scaffold reload
    plugin = reg.get_source("dragon_wing_flap")
    audio, prov = plugin.generate({"duration_ms": 200.0}, sample_rate=48000, seed=1)
    assert audio.shape[1] == 2
    assert len(audio) > 1000
    assert "dragon_wing_flap" in prov["source"]


def test_multitrack_render_qa_patch_and_variations(tmp_path: Path) -> None:
    reg = PluginRegistry(workspace_root=tmp_path)
    engine = SFXEngine(registry=reg, workspace_root=tmp_path)

    proj = SFXProject(
        asset_id="TEST_Sword_Parry",
        title="Test Parry",
        ucs_category="WEAP",
        spec=ProjectSpec(spatial_mode="3d_mono", target_lufs=-15.0, true_peak_ceiling_dbtp=-1.5, hit_point_ms=40.0),
        tracks=[
            TrackSpec(
                id="trk_metal",
                name="Steel Ring",
                clips=[
                    ClipSpec(
                        id="clip_ring",
                        role="transient",
                        start_ms=35.0,
                        source=SourceSpec(plugin="metallic_modal_synth", params={"duration_ms": 600.0, "base_hz": 740.0, "scrape_ms": 90.0}),
                        fx_chain=[FXNodeSpec(plugin="eq_filter", params={"filter_type": "highpass", "freq_hz": 320.0})],
                    )
                ],
            ),
            TrackSpec(
                id="trk_sub",
                name="Impact Sub",
                clips=[
                    ClipSpec(
                        id="clip_sub",
                        role="sub",
                        start_ms=40.0,
                        gain_db=-6.0,
                        source=SourceSpec(plugin="impact_sub_synth", params={"duration_ms": 220.0}),
                    )
                ],
            ),
        ],
        master_fx=[FXNodeSpec(plugin="compressor", params={"threshold_db": -12.0, "ratio": 3.0})],
        variation_rules=VariationRules(
            count=3,
            vary_source_seeds=["*"],
            jitter_pitch_semitones={"clip_ring": (-1.5, 1.5)},
        ),
    )

    res0 = engine.render(proj, variation_index=0, collect_waveforms=True)
    assert res0.duration_ms > 200.0
    assert "clip_ring" in res0.clip_waveforms

    qa = reg.get_analyzer("telemetry_qa").analyze(
        res0.audio,
        res0.sample_rate,
        {"target_lufs": -15.0, "true_peak_max_dbtp": -1.0, "hit_point_ms": 40.0},
    )
    assert qa["passed"] is True
    assert qa["true_peak_dbtp"] <= -1.0

    # Patch application
    patch = ProjectPatch(
        iteration=1,
        diagnosis="Boost metallic ring and shift earlier",
        patches=[
            PatchOp(op="update_clip", target_id="clip_ring", changes={"start_ms": 25.0, "gain_db": 1.5}),
            PatchOp(op="update_clip_source", target_id="clip_ring", changes={"base_hz": 860.0}),
        ],
    )
    patched, log = engine.apply_patch(proj, patch)
    assert len(log) == 2
    assert patched.tracks[0].clips[0].start_ms == 25.0
    assert patched.tracks[0].clips[0].source.params["base_hz"] == 860.0

    # Variations differ
    res1 = engine.render(patched, variation_index=1)
    assert res1.audio.shape != res0.audio.shape or not (res1.audio[:500] == res0.audio[:500]).all()


def test_mcp_stdio_protocol() -> None:
    """Verify the built-in zero-dependency MCP server responds cleanly to initialize and tools/list."""
    reqs = (
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        + "\n"
    )
    proc = subprocess.run(
        [sys.executable, "-m", "sfxforge.cli", "mcp"],
        input=reqs,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert proc.returncode == 0, proc.stderr
    lines = [json.loads(ln) for ln in proc.stdout.strip().splitlines() if ln.strip()]
    assert len(lines) == 2
    assert lines[0]["result"]["serverInfo"]["name"] == "sfxforge-mcp"
    tool_names = {t["name"] for t in lines[1]["result"]["tools"]}
    assert {
        "sfx_list_plugins",
        "sfx_render_project",
        "sfx_analyze_audio",
        "sfx_apply_patch",
        "sfx_list_soundfonts",
        "sfx_freesound_search",
        "sfx_freesound_pull",
    }.issubset(tool_names)


def test_midi_note_parser() -> None:
    from sfxforge.plugins.builtin.sources_midi import note_name_to_midi, parse_inline_notes

    assert note_name_to_midi("C4") == 60
    assert note_name_to_midi("D5") == 74
    assert note_name_to_midi("F#5") == 78
    evs = parse_inline_notes("D5:0:120:100, F#5+A5:60:240:110", transpose=2)
    assert len(evs) == 3
    assert evs[0][2] == 76  # D5 + 2st = E5
    assert evs[1][2] == 80  # F#5 + 2st = G#5


def test_gui_server_api(tmp_path: Path) -> None:
    """Verify the local Studio GUI REST API serves projects, plugins, and live renders."""
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer
    from sfxforge.gui.server import StudioState, _make_handler

    proj = SFXProject(
        asset_id="GUI_Test_Whoosh",
        tracks=[
            TrackSpec(
                id="t1",
                name="Whoosh",
                clips=[ClipSpec(id="c1", source=SourceSpec(plugin="whoosh_synth", params={"duration_ms": 220.0}))],
            )
        ],
    )
    proj.save(tmp_path / "demo.sfxproj.json")

    state = StudioState(workspace_root=tmp_path)
    server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/projects", timeout=5) as r:
            projects_data = json.loads(r.read().decode("utf-8"))
        assert "demo.sfxproj.json" in projects_data["projects"]

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/render",
            data=json.dumps({"project": proj.model_dump(), "variation_index": 0}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as r:
            render_data = json.loads(r.read().decode("utf-8"))
        assert render_data["qa"]["passed"] is True
        assert render_data["audio_url"].endswith(".wav")
    finally:
        server.shutdown()
        server.server_close()


def test_install_skill_rewrites_paths(tmp_path: Path) -> None:
    """Verify install_skill.py copies usage-only Skill and rewrites all tool path placeholders."""
    import importlib.util

    repo_root = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("install_skill", repo_root / "scripts" / "install_skill.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    fake_install = tmp_path / "FocolVisionTools" / "AIAudioStudio"
    fake_dest = tmp_path / "global_skills" / "sfxforge"
    written_skill = mod.install_skill(repo_root / ".agents" / "skills" / "sfxforge", fake_install, fake_dest)

    assert written_skill.exists()
    text = written_skill.read_text(encoding="utf-8")
    assert "{{" not in text and "}}" not in text
    assert str(fake_install.resolve()) in text
    assert (fake_dest / "references" / "sound_design_recipes.md").exists()


def test_cross_workspace_shared_install_fallback(tmp_path: Path, monkeypatch) -> None:
    """Verify running from an arbitrary game workspace shares plugins/library/soundfonts from install_root."""
    fake_install = tmp_path / "FocolVisionTools" / "AIAudioStudio"
    (fake_install / "library" / "soundfonts").mkdir(parents=True)
    sf_dummy = fake_install / "library" / "soundfonts" / "CustomPiano.sf2"
    sf_dummy.write_bytes(b"0" * 120_000)
    (fake_install / "library" / "index.json").write_text(
        json.dumps({"count": 1, "entries": [{"filename": "sword.wav", "rel_path": "library/cc0/sword.wav", "pack": "cc0", "license": "CC0-1.0", "ucs_category": "WEAP", "tokens": ["sword"], "duration_ms": 200.0, "spectral_centroid_hz": 1200.0}]}),
        encoding="utf-8",
    )

    monkeypatch.setenv("SFXFORGE_HOME", str(fake_install))
    game_ws = tmp_path / "MyCartoonUnityGame"
    game_ws.mkdir()

    from sfxforge.library.manager import SFXLibraryManager
    from sfxforge.library.soundfonts import SoundFontManager

    lib = SFXLibraryManager(game_ws)
    assert len(lib.search("sword")) == 1
    assert lib.base_root == fake_install.resolve()

    sf_mgr = SoundFontManager(game_ws)
    assert sf_mgr.resolve("auto") == sf_dummy.resolve()


