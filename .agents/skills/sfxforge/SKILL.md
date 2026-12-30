---
name: sfxforge
description: >-
  Operates and dynamically extends SFXForge—a plugin-first pure-Python game SFX
  mini-DAW (CLI + Web GUI + MCP) with local GPU AI audio, MIDI SoundFont instruments,
  free commercial CC0 & Freesound libraries, and a closed-loop multimodal auditory QA
  workflow. Use when the user asks to design, synthesize, layer, iterate, or audition
  game sound effects (combat, weapons, magic, UI, loops), launch the SFXForge GUI/MCP
  server, or dynamically add new audio plugins.
---

# SFXForge — AI Game Sound Designer Usage Skill

> **Tool Installation Links (Auto-Configured by Installer)**
> - **Install Root (`SFXFORGE_HOME`)**: `{{INSTALL_DIR}}`
> - **CLI Executable**: `{{SFXFORGE_EXE}}`
> - **Python Executable**: `{{PYTHON_EXE}}`
> - **Local AI Model Cache (`HF_HOME`)**: `{{HF_HOME}}`
> - **Global Custom Plugins Dir**: `{{PLUGINS_DIR}}`
>
> *(If placeholders like `{{SFXFORGE_EXE}}` have not yet been substituted—for example when developing directly inside the repository—use `.venv\Scripts\sfxforge.exe` on Windows or `.venv/bin/sfxforge` on POSIX inside the current repository root, or run `scripts/install.ps1` / `scripts/install.sh` per `README.md`.)*

---

## Core Path & Workspace Rules

1. **Tool & Shared Assets live at Install Root (`{{INSTALL_DIR}}`)**:
   - The CLI automatically shares the CC0 library, MIT SoundFonts, Freesound credentials, local AI weights (`HF_HOME`), AI cache, and global custom plugins stored inside `{{INSTALL_DIR}}`.
   - Always pass `--workspace <active_workspace>` when invoking `{{SFXFORGE_EXE}}` from another project directory, and set `HF_HOME={{HF_HOME}}` if running local AI generation.
2. **User Projects & Audio Outputs ALWAYS Follow the User's Current Workspace**:
   - **Never** hardcode a fixed output path and **never** write user `.sfxproj.json` projects or rendered `.wav` files into `{{INSTALL_DIR}}`.
   - Place `.sfxproj.json` files, rendered `.wav` deliverables, QA reports, and audition reels wherever the user specifies or in their active game workspace directory.

---

## Standard AI Sound Designer Closed-Loop Workflow (6 Steps)

Never rely on a single flat sound. Follow this human-craft loop for every game SFX:

### Step 1: Deconstruct Brief & Technical Spec
- Clarify style (stylized/cartoon vs realistic), spatial mode (`3d_mono` dry for 3D world combat/props vs `2d_stereo` for UI/Hero magic), `48kHz / 24-bit`, target LUFS, `-1.5 dBTP` ceiling, expected `hit_point_ms` (use `0–10ms` for instant combat/impact triggers), and variation count (`4–6`).
- Break the sound into anatomy layers (`anticipation` / `transient` / `body` / `sub` / `texture` / `tail`) with **5–25 ms transient staging** and frequency partitioning.

### Step 2: Select Sources Across the 4 Unified Audio Pillars
Consult [Four-Pillar Source Selection Matrix & Recipes](./references/sound_design_recipes.md) before picking sources:
1. **Direct Library Retrieval** (`library_search`, `freesound_cc0`, `audio_file`): best for real physical material transients (wood, metal, stone, bowstring, armor, footsteps). Pitch-shift down (`-4` to `-12 st`) + lowpass for organic punch!
2. **Physical / Procedural Synths** (`whoosh_synth`, `metallic_modal_synth`, `impact_sub_synth`, `bow_string_synth`, `blackpowder_synth`, `magic_arcane_synth`, `noise_texture_synth`, plus custom plugins like `blade_scrape_synth`, `arrow_speed_zip`, `arrow_twang_wobble`): best for exact ms/Hz power, Doppler speed, and squeaky-clean cartoon/UI elasticity.
3. **MIDI + Open-Source SoundFonts** (`midi_instrument` with `MuseScore_General.sf2`): best for musical/pitched UI cues, Major Pentatonic XP combos, Level Up fanfares, and healing chimes.
4. **Local GPU AI** (`local_ai_t2a` — `TangoFlux`): best as a raw single-layer foley studio for complex organic/fantasy textures (fire bursts, arcane surges, creature roars). Always filter/trim onset and never drop in raw diffusion fizz on clean cartoon UI!

Inspect available tools & samples:
```powershell
"{{SFXFORGE_EXE}}" --workspace "<active_workspace>" plugin list
"{{SFXFORGE_EXE}}" --workspace "<active_workspace>" library search "<keywords>" --top 10
"{{SFXFORGE_EXE}}" --workspace "<active_workspace>" soundfont list
# Optional online Freesound CC0 search & pull into shared library:
"{{SFXFORGE_EXE}}" --workspace "<active_workspace>" library freesound-search "<keywords>" --license cc0 --max-dur 4 --top 6
"{{SFXFORGE_EXE}}" --workspace "<active_workspace>" library freesound-pull <SOUND_ID> --to-library
```
*Tip:* When pulling Freesound or library samples, **audition raw candidate WAVs via `read_file` before layering** so you pick the cleanest takes!

### Step 3: Author `.sfxproj.json` & Render Hero Take + QA Report
Create/edit the project inside the user's current workspace and render:
```powershell
"{{SFXFORGE_EXE}}" --workspace "<active_workspace>" render "<proj.sfxproj.json>" -o "<output_dir>" --variations 1 --report --json-out
```

### Step 4: Dual-Sensor Auditory Review (Objective Gate + Multimodal Ears)
1. Check the objective QA telemetry (`passed`, `integrated_lufs`, `true_peak_dbtp`, `peak_impact_ms` vs `hit_point_ms`, `phase_correlation`, `band_energy_pct`, `warnings`/`failures`).
2. **ACTUALLY LISTEN & LOOK via `read_file`**:
   - Open the rendered `.wav` (audio modality) AND the `.png` waveform/spectrogram chart.
   - Audit critically as a Senior Audio Director: check material realism, cartoon cleanliness (zero harsh high-frequency friction/fizz), instant 0ms responsiveness, stray secondary bounces, layer cohesion, and tonal pleasantness.

### Step 5: Apply Structured Critic JSON Patch & Iterate (Max 3–4 Loops)
Convert concrete listening critiques into a `ProjectPatch` JSON, apply, re-render, and re-listen:
```powershell
"{{SFXFORGE_EXE}}" --workspace "<active_workspace>" patch "<proj.sfxproj.json>" "<patch.json>"
"{{SFXFORGE_EXE}}" --workspace "<active_workspace>" render "<proj.sfxproj.json>" -o "<output_dir>" --variations 1 --report --json-out
```

### Step 6: Batch Variations, Audition Reel & Human GUI Takeover
1. Render all variations + concatenated `audition_reel.wav`:
   ```powershell
   "{{SFXFORGE_EXE}}" --workspace "<active_workspace>" render "<proj.sfxproj.json>" -o "<output_dir>" --variations 4 --report --reel
   ```
2. **Listen to `<asset_id>_audition_reel.wav` via `read_file`** to verify zero "machine-gun effect" and balanced loudness.
3. Launch the REAPER-inspired local Web Studio GUI anytime the user wants to drag clips, adjust plugin sliders live, or co-edit (Auto-Syncs with CLI edits):
   ```powershell
   "{{SFXFORGE_EXE}}" --workspace "<active_workspace>" gui "<proj.sfxproj.json>"
   ```

---

## Dynamic Runtime Extension ("Everything is a Plugin")

If a sound requires a new synthesis model, DSP effect, analyzer, or exporter during production:
1. Scaffold directly into the shared global plugins directory (so all future workspaces benefit) or the active workspace's `plugins/`:
   ```powershell
   "{{SFXFORGE_EXE}}" --workspace "{{INSTALL_DIR}}" plugin scaffold source <name> -d "<description>"
   # Kinds: source | effect | analyzer | exporter
   ```
2. Implement typed `ParamSpec` + audio DSP following [Plugin Development Guide](./references/plugin_dev_guide.md).
3. Verify schema with `plugin schema <kind> <name>` and click **Reload Plugins** in GUI if open.
