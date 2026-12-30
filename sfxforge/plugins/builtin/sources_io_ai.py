"""Built-in I/O, local CC0 Library Search, Freesound CC0, and Local GPU AI (TangoFlux/StableAudio) SourcePlugins."""

from __future__ import annotations

import gc
import hashlib
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

from sfxforge.core.audio_utils import db_to_linear, ensure_stereo, load_audio_file, save_wav
from sfxforge.core.paths import configure_hf_home, get_install_root
from sfxforge.core.plugin_base import ParamSpec, PluginKind, PluginMeta, SourcePlugin


def _trim_leading_silence(audio: np.ndarray, sr: int, threshold_db: float = -45.0, pre_roll_ms: float = 4.0) -> np.ndarray:
    stereo = ensure_stereo(audio)
    thresh = db_to_linear(threshold_db)
    mag = np.max(np.abs(stereo), axis=1)
    idx = np.where(mag > thresh)[0]
    if len(idx) == 0:
        return stereo
    start = max(0, int(idx[0]) - int(sr * pre_roll_ms / 1000.0))
    return stereo[start:]


class AudioFileSourcePlugin(SourcePlugin):
    """Load any local WAV/OGG/FLAC/MP3 audio asset onto the timeline."""

    meta = PluginMeta(
        name="audio_file",
        kind=PluginKind.SOURCE,
        category="io_library",
        description="Loads a local audio file (WAV, OGG, FLAC, MP3) with automatic resampling and optional leading silence trim.",
        tags=["file", "wav", "ogg", "sample"],
        params=[
            ParamSpec("path", "string", "", description="Path to audio file (absolute or workspace-relative)"),
            ParamSpec("trim_onset", "bool", True, description="Automatically trim leading dead silence before first transient"),
            ParamSpec("onset_threshold_db", "float", -42.0, -70.0, -10.0, 2.0, unit="dB", description="Onset detection threshold"),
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
        raw_path = str(p["path"]).strip()
        if not raw_path:
            raise ValueError("audio_file plugin requires non-empty 'path' parameter.")
        fp = Path(raw_path)
        if not fp.is_absolute():
            ws_cand = (workspace_root / fp).resolve() if workspace_root is not None else fp.resolve()
            inst_cand = (get_install_root() / fp).resolve()
            fp = ws_cand if ws_cand.exists() else (inst_cand if inst_cand.exists() else ws_cand)
        audio, _ = load_audio_file(fp, target_sr=sample_rate)
        if bool(p["trim_onset"]):
            audio = _trim_leading_silence(audio, sample_rate, threshold_db=float(p["onset_threshold_db"]))
        return audio, {"source": f"file:{fp.name}", "path": str(fp), "license": "Local/Verify"}


class LibrarySearchSourcePlugin(SourcePlugin):
    """Queries the local indexed CC0 SFX library (keyword/UCS + optional CLAP) and loads the selected sample."""

    meta = PluginMeta(
        name="library_search",
        kind=PluginKind.SOURCE,
        category="io_library",
        description="Searches the local indexed CC0 SFX library and loads a matching recording (cycles across matches per variation).",
        tags=["library", "cc0", "search", "foley", "ucs"],
        params=[
            ParamSpec("query", "string", "metal impact", description="Search terms (e.g. 'sword metal clash', 'wood impact')"),
            ParamSpec("category", "string", "", description="Optional UCS category filter (e.g. 'IMP', 'WEAP', 'FOLEY')"),
            ParamSpec("pick_index", "int", 0, 0, 50, 1, description="Result rank index (auto-incremented per variation)"),
            ParamSpec("trim_onset", "bool", True, description="Trim leading silence to align attack cleanly"),
        ],
    )

    def generate(
        self,
        params: dict[str, Any],
        sample_rate: int,
        seed: int = 0,
        workspace_root: Path | None = None,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        from sfxforge.library.manager import SFXLibraryManager

        p = self.meta.resolve_params(params)
        root = workspace_root or Path.cwd()
        mgr = SFXLibraryManager(root)
        matches = mgr.search(query=str(p["query"]), category=str(p["category"]) or None, top_k=24)
        if not matches:
            raise FileNotFoundError(
                f"No CC0 library samples matched query='{p['query']}'. Run `sfxforge library sync-free` first."
            )
        pick = int(p["pick_index"]) % len(matches)
        entry = matches[pick]
        audio_path = (mgr.base_root / entry["rel_path"]).resolve()
        audio, _ = load_audio_file(audio_path, target_sr=sample_rate)
        if bool(p["trim_onset"]):
            audio = _trim_leading_silence(audio, sample_rate, threshold_db=-42.0)
        return audio, {
            "source": f"library:{entry['pack']}/{entry['filename']}",
            "license": entry.get("license", "CC0-1.0"),
            "ucs_category": entry.get("ucs_category", "MISC"),
            "pack": entry.get("pack", ""),
        }


class LocalAIT2ASourcePlugin(SourcePlugin):
    """Local GPU Text-to-Audio plugin (TangoFlux / Stable Audio Open) with VRAM-safe lazy loading for RTX 5080 & 3080."""

    meta = PluginMeta(
        name="local_ai_t2a",
        kind=PluginKind.SOURCE,
        category="ai_generative",
        description="Generates raw foley/SFX layers locally on NVIDIA GPU (RTX 5080/3080) using TangoFlux or Stable Audio Open with disk caching and automatic VRAM release.",
        tags=["ai", "gpu", "tangoflux", "stable-audio", "t2a", "foley"],
        params=[
            ParamSpec("prompt", "string", "sharp steel sword clash impact, dry close mic foley, no reverb", description="Detailed dry-foley prompt"),
            ParamSpec("negative_prompt", "string", "music, speech, singing, low quality, muffled, loud reverb", description="Elements to avoid"),
            ParamSpec("duration_sec", "float", 2.5, 0.5, 15.0, 0.5, unit="s", description="Generation duration in seconds"),
            ParamSpec("backend", "choice", "auto", choices=["auto", "tangoflux", "stable_audio_open"], description="Local model backend"),
            ParamSpec("steps", "int", 35, 10, 100, 5, description="Diffusion / flow-matching inference steps"),
            ParamSpec("guidance_scale", "float", 4.5, 1.0, 10.0, 0.5, description="Prompt adherence CFG scale"),
            ParamSpec("trim_onset", "bool", True, description="Trim leading silence before first transient"),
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
        install_root = get_install_root()
        configure_hf_home(install_root)
        cache_dir = install_root / ".sfxforge_cache" / "local_ai_t2a"
        cache_dir.mkdir(parents=True, exist_ok=True)
        var_seed = seed + int(p.get("_variation_index", 0)) * 131
        cache_key = hashlib.sha256(
            json.dumps(
                {
                    "prompt": p["prompt"],
                    "neg": p["negative_prompt"],
                    "dur": p["duration_sec"],
                    "backend": p["backend"],
                    "steps": p["steps"],
                    "cfg": p["guidance_scale"],
                    "seed": var_seed,
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()[:20]
        cached_wav = cache_dir / f"{cache_key}.wav"
        if cached_wav.exists():
            audio, _ = load_audio_file(cached_wav, target_sr=sample_rate)
            if bool(p["trim_onset"]):
                audio = _trim_leading_silence(audio, sample_rate)
            return audio, {"source": f"local_ai_t2a:cached:{cache_key}", "prompt": p["prompt"], "license": "AI-Generated"}

        try:
            import torch
        except ImportError as exc:
            raise RuntimeError(
                "Local GPU AI stack not installed. Install PyTorch CUDA + `[ai-local]` via `.agents/skills/sfxforge/scripts/bootstrap.ps1 -WithLocalAI`."
            ) from exc

        device = "cuda" if torch.cuda.is_available() else "cpu"
        dtype = torch.bfloat16 if (device == "cuda" and torch.cuda.is_bf16_supported()) else (torch.float16 if device == "cuda" else torch.float32)
        backend = str(p["backend"])
        audio_np: np.ndarray | None = None
        native_sr = 44100
        used_backend = backend

        try:
            if backend in ("auto", "tangoflux"):
                try:
                    from tangoflux import TangoFluxInference

                    model = TangoFluxInference(name="declare-lab/TangoFlux", device=device)
                    wav = model.generate(
                        str(p["prompt"]),
                        steps=int(p["steps"]),
                        duration=float(p["duration_sec"]),
                    )
                    arr = wav.detach().float().cpu().numpy()
                    if arr.ndim == 3:
                        arr = arr[0]
                    audio_np = arr.T if (arr.ndim == 2 and arr.shape[0] <= 2) else arr
                    native_sr = 44100
                    used_backend = "tangoflux"
                    del model
                except ImportError:
                    if backend == "tangoflux":
                        raise RuntimeError("`tangoflux` package not installed. Run `uv pip install tangoflux` inside `.venv`.")
                    backend = "stable_audio_open"

            if audio_np is None and backend == "stable_audio_open":
                from diffusers import StableAudioPipeline

                pipe = StableAudioPipeline.from_pretrained("stabilityai/stable-audio-open-1.0", torch_dtype=dtype)
                pipe = pipe.to(device)
                gen = torch.Generator(device=device).manual_seed(var_seed)
                out = pipe(
                    str(p["prompt"]),
                    negative_prompt=str(p["negative_prompt"]),
                    num_inference_steps=int(p["steps"]),
                    audio_end_in_s=float(p["duration_sec"]),
                    guidance_scale=float(p["guidance_scale"]),
                    generator=gen,
                )
                audio_np = out.audios[0].T.float().cpu().numpy()
                native_sr = pipe.vae.sampling_rate
                used_backend = "stable_audio_open"
                del pipe
        finally:
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

        if audio_np is None:
            raise RuntimeError("No local T2A backend available. Install `tangoflux` or `diffusers` + Stable Audio Open.")

        stereo_native = ensure_stereo(audio_np)
        save_wav(cached_wav, stereo_native, native_sr, bit_depth=24, mono=False)
        audio, _ = load_audio_file(cached_wav, target_sr=sample_rate)
        if bool(p["trim_onset"]):
            audio = _trim_leading_silence(audio, sample_rate)
        return audio, {
            "source": f"local_ai_t2a:{used_backend}",
            "prompt": p["prompt"],
            "device": device,
            "license": "AI-Generated (Check Model License)",
        }


class FreesoundCC0SourcePlugin(SourcePlugin):
    """Online sample fetcher via Freesound API v2 (uses FREESOUND_API_KEY or `sfxforge library freesound-auth`)."""

    meta = PluginMeta(
        name="freesound_cc0",
        kind=PluginKind.SOURCE,
        category="io_library",
        description="Searches Freesound.org using your API key (defaulting strictly to CC0 Public Domain) and downloads/caches matching audio.",
        tags=["freesound", "cc0", "online", "foley"],
        params=[
            ParamSpec("query", "string", "sword clash metal", description="Freesound search query"),
            ParamSpec("sound_id", "int", 0, 0, 99999999, 1, description="Optional exact Freesound sound ID (0 = search by query)"),
            ParamSpec("license_filter", "choice", "cc0", choices=["cc0", "cc-by", "any"], description="License filter (cc0 recommended for commercial games)"),
            ParamSpec("pick_index", "int", 0, 0, 25, 1, description="Search result index (auto-cycles per variation)"),
            ParamSpec("max_duration_sec", "float", 6.0, 0.5, 30.0, 0.5, unit="s", description="Max clip duration"),
            ParamSpec("trim_onset", "bool", True, description="Trim leading silence before first transient"),
        ],
    )

    def generate(
        self,
        params: dict[str, Any],
        sample_rate: int,
        seed: int = 0,
        workspace_root: Path | None = None,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        from sfxforge.library.freesound import FreesoundClient

        p = self.meta.resolve_params(params)
        root = workspace_root or Path.cwd()
        client = FreesoundClient(root)
        sid = int(p["sound_id"])
        if sid <= 0:
            results = client.search(
                query=str(p["query"]),
                license_filter=str(p["license_filter"]),
                max_duration_sec=float(p["max_duration_sec"]),
                page_size=20,
            )
            if not results:
                raise FileNotFoundError(f"No Freesound ({p['license_filter']}) results for '{p['query']}'.")
            pick = (int(p["pick_index"]) + int(p.get("_variation_index", 0))) % len(results)
            sid = int(results[pick]["id"])

        pulled = client.pull_sound(sid, to_library=False, convert_wav_48k=True)
        audio, _ = load_audio_file(pulled["path"], target_sr=sample_rate)
        if bool(p["trim_onset"]):
            audio = _trim_leading_silence(audio, sample_rate)
        return audio, {
            "source": f"freesound:{sid}:{pulled['name']}",
            "author": pulled.get("author", ""),
            "license": pulled.get("license", "CC0-1.0"),
            "url": pulled.get("url", ""),
        }
