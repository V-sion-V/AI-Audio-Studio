---
name: sfxforge
description: >-
  Installs, distributes, operates, and dynamically extends SFXForge—a plugin-first
  pure-Python game SFX mini-DAW (CLI + Web GUI + MCP) with local GPU AI audio support,
  free commercial CC0 sound libraries, and a closed-loop multimodal auditory QA workflow.
  Use when the user asks to install/deploy this skill or workflow on a machine, design or
  iterate game sound effects (combat, weapons, magic, UI, loops), audition/critique WAV
  assets, launch the SFXForge GUI/MCP server, or add new audio plugins.
---

# SFXForge — AI Game Sound Designer Workflow & Auto-Distribution Skill

SFXForge imitates a professional game sound designer via a **plugin-first pure-Python mini-DAW** shared identically by AI Agents (CLI / MCP) and humans (REAPER-style Web Studio GUI), closed by **Objective DSP Telemetry + Native Multimodal Audio Listening**.

---

## Mode A: Install / Distribute the Workflow on Any Computer

When a new user asks to **install this skill / deploy SFXForge on a computer** (e.g., an RTX 5080 or RTX 3080 workstation, or a CPU laptop), follow this **3-step Interactive Onboarding Flow**:

### Step A1: Pre-Install Consultation (MUST ask the user before running bootstrap)
First check the machine's GPU (`nvidia-smi`) and OS quickly, then **explicitly prompt the user** with clear guidance on these two optional power-ups before installing:

1. **Ask whether to deploy Local GPU AI Audio Generation (`TangoFlux` / `Stable Audio Open`)**:
   - **Hardware Requirements**:
     - Recommended: NVIDIA GPU with >= 8–10 GB VRAM (e.g., RTX 3080 10GB, RTX 4070+, RTX 5080 16GB) and ~8–12 GB free disk space (PyTorch CUDA + model weights).
     - Bootstrap auto-detects GPU architecture: RTX 50-series (Blackwell `sm_120`) uses PyTorch `cu128`; RTX 30/40-series uses PyTorch `cu124`.
     - Skipping local AI is completely fine on CPU/low-VRAM machines—the core engine (578 CC0 samples + physical synths + MIT SoundFont MIDI instruments + DSP + GUI) still works 100% offline, and local AI can be added anytime later.
   - **Benefits of Deploying**:
     - Unlocks an **unlimited, zero-API-cost, 100% local AI foley studio** (generates complex organic textures, magic sparkles, creature vocalizations, and cinematic layers in ~2–5s on RTX 3080/5080).
     - Built-in disk caching (`.sfxforge_cache/`) + automatic VRAM unload after each render so 10GB GPUs never OOM.

2. **Ask whether to connect a Freesound Account as an Online Expanded Library**:
   - **Benefits of Connecting**:
     - Expands your sound pool from ~578 local CC0 samples to **650,000+ real-world recordings** on Freesound.org.
     - Defaults strictly to **CC0 (Public Domain, commercial-safe, zero attribution)**, with optional `cc-by` support that automatically records credits in `CREDITS.md`.
     - Allows AI Agents and humans to search online, pull HQ audio converted to 48kHz/24-bit WAV straight into `library/freesound/` for offline reuse, or reference `freesound_cc0` directly inside project tracks.
   - **How to Connect (takes ~30 seconds)**:
     1. Sign in at `https://freesound.org/` and apply for a free API v2 key at `https://freesound.org/apiv2/apply/`.
     2. Copy the generated **Client secret / API key**.
     3. Run in the workspace (stored locally in git-ignored `.sfxforge_secrets.json`, never committed to Git):
        ```powershell
        .venv\Scripts\sfxforge.exe library freesound-auth <YOUR_API_KEY>
        ```
        *(Linux/macOS: `.venv/bin/sfxforge library freesound-auth <YOUR_API_KEY>`)*

### Step A2: Run Automated Bootstrap & Verify Health
Execute the bundled script according to the user's answer in Step A1:
- **Windows (PowerShell)**:
  - Core engine + 578 CC0 SFX + MIT SoundFont (`MuseScore_General.sf2`):
    ```powershell
    powershell -ExecutionPolicy Bypass -File "<skill_dir>\scripts\bootstrap.ps1" -TargetDir "<workspace_dir>"
    ```
  - If user opted **YES** to Local GPU AI, add `-WithLocalAI`:
    ```powershell
    powershell -ExecutionPolicy Bypass -File "<skill_dir>\scripts\bootstrap.ps1" -TargetDir "<workspace_dir>" -WithLocalAI
    ```
  - If deploying on a fresh machine without local source files, `bootstrap.ps1` / `bootstrap.sh` automatically clones `https://github.com/V-sion-V/AI-Audio-Studio.git` (or unpacks `<skill_dir>\resources\sfxforge_source.zip` if present, or uses custom `-RepoUrl`).
- **Linux / macOS**:
  ```bash
  bash "<skill_dir>/scripts/bootstrap.sh" "<workspace_dir>"
  # Prefix with SFXFORGE_WITH_LOCAL_AI=1 if the user opted YES to Local GPU AI
  ```
- **Verify & Connect Optional Services**:
  - Run `.venv\Scripts\sfxforge.exe doctor` (or `.venv/bin/sfxforge doctor`) and `pytest -q` to confirm Python, FFmpeg, plugins, CC0 library, SoundFont, and CUDA (if enabled).
  - If the user chose to connect Freesound and provided their API key (or ran `freesound-auth` themselves), verify with `sfxforge library freesound-search "click" --license cc0 --top 1`.
  - *(Optional MCP registration)* Point your MCP client at Command `<workspace>/.venv/Scripts/sfxforge.exe` (or `.venv/bin/sfxforge`) with Args `["--workspace", "<workspace>", "mcp"]`.

### Step A3: Post-Install Onboarding — Tell the User How to Use This Skill (MUST present after setup!)
Once verification passes, **always summarize a concise "How to Use SFXForge" guide** for the user covering:
1. **Natural-Language Sound Production (AI Sound Designer Closed-Loop)**:
   - Tell the Agent what game sound you need (e.g., *"制作一套中世纪剑刃弹反音效，要 4 个变体"*, *"用钢琴和钢片琴做 RPG 获得经验 0→6 递进音和升级音效"*, *"先从 Freesound 搜金属碰撞声，再叠合成重甲受击"*).
   - The Agent will decompose layers, mix across the **4 unified audio pillars** (CC0/Freesound library, physical synths, MIDI `.sf2` instruments, local GPU AI), render 48kHz/24-bit WAVs, **actually listen to the audio + inspect spectrograms**, and iteratively patch until polished.
2. **Human Takeover via Local Studio GUI**:
   - Run `.venv\Scripts\sfxforge.exe gui <project.sfxproj.json>` to open the REAPER-inspired dark-mode Web Studio (multi-track timeline dragging, Mute/Solo, auto-generated plugin sliders, WebAudio preview & variation reels, and **Auto-Sync** with AI CLI edits).
3. **Dynamic Runtime Extension ("Everything is a Plugin")**:
   - Tell the Agent anytime during production: *"新增一个 xxx 合成器/效果器插件"* — it scaffolds a plugin into `plugins/`, reloads it live in CLI/GUI, and commits to Git.
4. **Exporting to Another Computer**:
   - Run `.venv\Scripts\python.exe .agents\skills\sfxforge\scripts\export_skill_bundle.py` to generate a self-contained `dist/sfxforge-skill-portable.zip`, extract it on the target PC into `.agents/skills/sfxforge/` (or `~/.gemini/config/skills/sfxforge/`), and ask the Agent there to install the `sfxforge` skill.

---

## Mode B: AI Game Sound Designer Closed-Loop Production SOP

Never rely on a single flat sound. Follow this 6-step human-craft loop for every game SFX:

### Step 1: Deconstruct Brief & Sound Anatomy
- Define technical spec (`3d_mono` dry for 3D world combat vs `2d_stereo` for UI/Hero magic; `48kHz / 24-bit`; target LUFS & `-1.5 dBTP` ceiling; expected `hit_point_ms`; variation count `4–6`).
- Plan layered tracks (`anticipation` / `transient` / `body` / `sub` / `texture` / `tail`) with **5–25 ms transient staging offsets** and frequency partitioning. See [Sound Design Recipes & Standards](./references/sound_design_recipes.md).

### Step 2: Inspect Available Plugins, SoundFonts & Sound Libraries (4 Unified Audio Pillars)
```powershell
.venv\Scripts\sfxforge.exe plugin list
.venv\Scripts\sfxforge.exe library search "<keywords>" --top 10
.venv\Scripts\sfxforge.exe soundfont list
# Optional online Freesound search (after `sfxforge library freesound-auth <API_KEY>`):
.venv\Scripts\sfxforge.exe library freesound-search "<keywords>" --license cc0 --max-dur 5
```
Combine all **4 audio source pillars**:
1. **Direct Library Retrieval**: `library_search` (local indexed CC0 packs), `freesound_cc0` (Freesound API v2 CC0/CC-BY), `audio_file`.
2. **Physical / Procedural Synths**: `whoosh_synth`, `metallic_modal_synth`, `impact_sub_synth`, `bow_string_synth`, `blackpowder_synth`, `magic_arcane_synth`, `noise_texture_synth`, plus custom workspace plugins (`blade_scrape_synth`).
3. **MIDI & Open-Source SoundFonts (`.sf2`)**: `midi_instrument` (`Acoustic Grand Piano`, `Celesta`, `Glockenspiel`, `Orchestral Harp`, `Timpani`, `String Ensemble 1`, `Choir Aahs`, `Brass Section`, etc. via `MuseScore_General.sf2` / `FluidR3_GM.sf2`).
4. **Local GPU AI Generation**: `local_ai_t2a` (`TangoFlux` / `Stable Audio Open` on RTX 5080 `cu128` or RTX 3080 `cu124` with automatic disk caching & VRAM release).

### Step 3: Author Project (`.sfxproj.json`) & Render Hero Take + QA Report
Write or edit a project JSON file and render:
```powershell
.venv\Scripts\sfxforge.exe render projects/<name>.sfxproj.json -o outputs/<name> --variations 1 --report --json-out
```

### Step 4: Dual-Sensor Auditory Review (Objective Gate + Native Multimodal Listening)
1. **Check Objective Telemetry JSON** (`passed`, `integrated_lufs`, `true_peak_dbtp`, `peak_impact_ms` vs `hit_point_ms`, `phase_correlation`, `band_energy_pct`, `warnings`/`failures`).
2. **ACTUALLY LISTEN & LOOK using `read_file`**:
   - Read the rendered `.wav` directly with `read_file` (multimodal audio!) AND read the rendered `.png` waveform/spectrogram chart.
   - Audit as a Senior Audio Director:
     - *Material realism*: Does steel sound like sharp hardened steel, wood like dry wood, black powder like an explosive blast?
     - *Transient punch & cohesion*: Are layers fused or detached ("double hit")? Is low-mid (150–400Hz) muddying the bite?
     - *Artifacts & dryness*: Any harsh buzzing, unnatural digital ringing, abrupt tail cuts, or excessive reverb on a 3D asset?

### Step 5: Emit Structured JSON Patch & Iterate (Max 3–4 Loops)
Translate concrete listening critique into an actionable `ProjectPatch` JSON and apply it:
```powershell
.venv\Scripts\sfxforge.exe patch projects/<name>.sfxproj.json outputs/<name>/patch_v2.json
.venv\Scripts\sfxforge.exe render projects/<name>.sfxproj.json -o outputs/<name> --variations 1 --report --json-out
```
Re-listen via `read_file` to verify the fix before moving to variations.

### Step 6: Batch Variations, Audition Reel & Human GUI Handoff
1. Render all variations + concatenated `audition_reel.wav`:
   ```powershell
   .venv\Scripts\sfxforge.exe render projects/<name>.sfxproj.json -o outputs/<name> --variations 4 --report --reel
   ```
2. **Listen to `<asset_id>_audition_reel.wav` via `read_file`** to verify there is no "machine-gun effect" and all variations share consistent loudness and timbre.
3. For human tweaking or live co-editing (auto-syncs with AI CLI edits):
   ```powershell
   .venv\Scripts\sfxforge.exe gui projects/<name>.sfxproj.json
   ```

---

## Mode C: Dynamic Runtime Extension ("Everything is a Plugin")

If a sound requires a new synthesis model, DSP processor, or analyzer during production:
1. Scaffold a plugin immediately inside workspace `plugins/`:
   ```powershell
   .venv\Scripts\sfxforge.exe plugin scaffold source <name> -d "<description>"
   # Kinds: source | effect | analyzer | exporter
   ```
2. Implement typed `ParamSpec` + audio DSP following [Plugin Development Guide](./references/plugin_dev_guide.md).
3. Verify with `sfxforge plugin schema <kind> <name>` and `pytest -q`, then click **Reload Plugins** in GUI (if open) and commit to Git so the workflow evolves continuously.
