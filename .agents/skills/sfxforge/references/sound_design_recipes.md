# Sound Design Recipes, Anatomy & Free Commercial Libraries Reference

## 1. Four-Pillar Source Selection Matrix (How to Choose Sources Like a Senior Sound Designer)

Always match each sound anatomy layer to the best-suited source pillar rather than forcing one source to do everything:

| Pillar | Best Roles / Scenarios | Core Strength | Watch-outs |
| :--- | :--- | :--- | :--- |
| **1. Direct Library (`library_search` / `freesound_cc0`)** | Real material transients & foley (wood, steel, stone, bowstring, armor, cloth, footsteps) | Authentic micro-physical realism, zero GPU cost | Trim stray bounces/reverb; pitch-shift down (-8 to -14st) + lowpass for organic sub-thump! |
| **2. Procedural / Physical Synths** | Power punch (`impact_sub_synth`), precise Doppler speed (`whoosh_synth` / `arrow_speed_zip`), stylized/cartoon elasticity (`arrow_twang_wobble`), sci-fi/UI | Exact ms & Hz control, squeaky-clean noise floor, 0.2s iteration | Layer with real library foley when organic surface texture is desired |
| **3. MIDI + Open-Source SoundFonts (`midi_instrument`)** | Musical/pitched UI & progression (XP combos, Level Up, healing, chimes, stingers) | Pure musical harmony (e.g. Major Pentatonic combos overlap cleanly without dissonance) | Best for pitched/emotional cues; keep clean without white-noise reverb |
| **4. Local GPU AI (`local_ai_t2a` — TangoFlux)** | Complex organic/fantasy textures impossible to record or model mathematically (dragon roars, arcane surges, fire bursts, dense ambience) | Infinite on-demand foley studio locally on RTX 3080/5080 | Treat as **raw layer material**, never a finished drop-in; highpass/lowpass diffusion fizz & trim onset |

---

## 2. Layered Sound Anatomy (Transient + Body + Sub + Texture + Tail)

Never rely on a single flat sound. Deconstruct every game SFX across time and frequency:

| Layer Role | Typical Band | Purpose | Recommended Source Plugins |
| :--- | :--- | :--- | :--- |
| `anticipation` | 200Hz–4kHz | Swing/charge lead-in before hit | `whoosh_synth`, `library_search` (cloth/draw) |
| `transient` | 2kHz–10kHz | Instant crisp click/crack/blade bite (0–25ms) | `metallic_modal_synth`, `library_search` (knife/metal/impact), `local_ai_t2a` |
| `body` | 150Hz–2kHz | Material mass & physical identity | `library_search`, `bow_string_synth`, `blackpowder_synth`, `magic_arcane_synth`, `local_ai_t2a` |
| `sub` | 30Hz–130Hz | Weight, punch, chest impact | `impact_sub_synth` (keep strictly mono & lowpassed <= 140Hz) |
| `texture` | 500Hz–12kHz | Sparks, gravel, chain rattle, fire crackle | `noise_texture_synth`, `library_search` |
| `tail` | 200Hz–6kHz | Material decay (keep room reverb dry for 3D!) | `reverb_conv` (low mix <= 0.15), `delay_shimmer` (magic/2D) |

### Micro-Timing Rule (Transient Staging)
Offset layers by **5–25 ms** around `hit_point_ms` so peaks do not collide destructively:
- Example Heavy Sword Hit on Armor (`hit_point_ms = 110`):
  - `0 ms`: Whoosh swing anticipation
  - `102 ms`: Crisp steel transient / blade bite
  - `110 ms`: Sub punch + heavy plate body dent
  - `122 ms`: Chainmail rattle / debris texture

---

## 2. Game Audio Delivery Targets

| Asset Category | Spatial Mode | Target LUFS | True Peak Ceiling | Variations |
| :--- | :--- | :--- | :--- | :--- |
| Combat Hits / Weapons / Explosions | `3d_mono` | `-14.0` to `-16.0` | `-1.5 dBTP` | 4–6 |
| Footsteps / Foley / Draw | `3d_mono` | `-20.0` to `-23.0` | `-2.0 dBTP` | 4–8 |
| Magic Casts / Holy Heals (2D/Hero) | `2d_stereo` or `3d_mono` | `-15.0` to `-18.0` | `-1.5 dBTP` | 3–4 |
| UI Clicks / Feedback | `2d_stereo` | `-16.0` to `-20.0` | `-1.5 dBTP` | 1–3 |
| Ambience Loops | `2d_stereo` | `-24.0` to `-28.0` | `-2.0 dBTP` | 1 (seamless loop) |

- Always deliver **48 kHz / 24-bit PCM WAV**.
- Keep **3D positional combat SFX dry and mono** so Unity/Unreal/Wwise/FMOD spatialization and environmental reverb work properly.

---

## 3. Free Commercial-Use SFX & Instrument Libraries (Verified Licensing)

### A. Local CC0 SFX Packs (Auto-Synced via `sfxforge library sync-free` — ~578 files)
1. **OpenGameArt — RPG Sound Pack (`artisticdude`)** — **CC0 1.0 Public Domain** (swords, armor, chainmail, spells, cloth, leather, coins, doors).
2. **Still North Media — Medieval Weapons Library** — **CC0 1.0 Public Domain** (raw blade-on-blade sword clashes & weapons).
3. **rubberduck's CC0 Packs (OpenGameArt)** — **CC0 1.0 Public Domain**:
   - `80 CC0 RPG SFX` (magic, spells, chimes, hits, potions, UI)
   - `100 CC0 Metal and Wood SFX` (steel strikes, armor clangs, wood knocks)
   - `75 CC0 Breaking / Falling / Hit SFX` (debris, shattering, physical impacts)
   - `25 CC0 Bang / Blast SFX` (explosions, gunfire pops, blackpowder cracks)
   - `100 CC0 SFX #1` & `100 CC0 SFX #2` (general UI, pickups, swooshes, mechanical clicks)

### B. Open-Source Commercial Instrument SoundFonts (`.sf2`, Auto-Synced via `sfxforge soundfont sync`)
1. **MuseScore General (`MuseScore_General.sf2`, 205 MB)** — **MIT License** (128 concert GM instruments: Acoustic Grand Piano `0`, Celesta `8`, Glockenspiel `9`, Tubular Bells `14`, Orchestral Harp `46`, Timpani `47`, String Ensemble `48`, Choir Aahs `52`, Brass Section `61`, Crystal FX `98`).
2. **FluidR3 GM (`FluidR3_GM.sf2`, 148 MB)** — **MIT License** (classic 128 GM instrument bank).
3. Drop any additional `.sf2`/`.sf3` (such as GeneralUser GS or Salamander Grand Piano SF2) into `library/soundfonts/` and reference it directly in `midi_instrument`.

### C. Expand Further Anytime (Online & Multi-GB Studio Bundles)
1. **Freesound.org Account Integration (650,000+ sounds)**:
   - Apply for a free API v2 key at `https://freesound.org/apiv2/apply/`.
   - Run `sfxforge library freesound-auth <YOUR_API_KEY>` (saved to git-ignored `.sfxforge_secrets.json`).
   - Search & pull via CLI or MCP: `sfxforge library freesound-search "sword parry" --license cc0` and `sfxforge library freesound-pull <ID>`, or use the `freesound_cc0` SourcePlugin directly in `.sfxproj.json`!
2. **Sonniss GDC Game Audio Bundles (2015–2026 Archive)** — **100% Royalty-Free for Commercial Games, No Attribution Required** (`gdc.sonniss.com`, 7GB–50GB+ AAA studio recordings). Extract into `library/sonniss/` and run `sfxforge library index`.
3. **Kenney.nl Audio Packs** — **CC0 1.0** (`kenney.nl/assets`). Extract into `library/cc0/` and run `sfxforge library index`.

> **Avoid for commercial games:** BBC Sound Effects (RemArc non-commercial license) and unverified CC-BY-NC packs.

---

## 4. Local NVIDIA GPU Hardware Sizing (RTX 5080 vs RTX 3080)

| Model | Role | VRAM (FP16/BF16) | RTX 5080 (16GB) | RTX 3080 (10GB) |
| :--- | :--- | :--- | :--- | :--- |
| **TangoFlux** | Fast 44.1kHz Text-to-Audio foley | ~3–4 GB | Instant (~1–2s), needs PyTorch `cu128` | Fast (~3–5s), PyTorch `cu124` |
| **Stable Audio Open 1.0** | Rich ambient/texture T2A | ~4–5 GB | Fast, `cu128` | Comfortable (lazy-unload) |
| **MMAudio** | Video-to-Audio frame-synced foley | ~4–6 GB | Fast, `cu128` | Comfortable (lazy-unload) |
| **LAION-CLAP** | Semantic audio library retrieval | ~1 GB (or CPU) | Trivial | Trivial |
| **DeepFilterNet** | Denoise / Dereverb | < 0.3 GB (CPU ok) | Trivial | Trivial |

**VRAM Rule:** `SFXForge` lazy-loads neural models on demand, caches generated layers to `.sfxforge_cache/`, and explicitly calls `gc.collect(); torch.cuda.empty_cache()` after each generation so 10GB GPUs never OOM.
