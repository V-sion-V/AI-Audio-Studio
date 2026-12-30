"""Free commercial-use CC0 SFX library downloader, UCS tagger, and indexer."""

from __future__ import annotations

import html
import json
import re
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

from sfxforge.core.audio_utils import load_audio_file, to_mono
from sfxforge.core.paths import get_install_root

# Verified 100% CC0 (Public Domain, free for commercial games, no attribution required) packs
FREE_CC0_PACKS: dict[str, dict[str, str]] = {
    "oga_rpg_pack": {
        "name": "OpenGameArt RPG Sound Pack (artisticdude)",
        "zip_url": "https://opengameart.org/sites/default/files/rpg_sound_pack.zip",
        "page_url": "https://opengameart.org/content/rpg-sound-pack",
        "license": "CC0-1.0",
        "author": "artisticdude (OpenGameArt)",
        "description": "Medieval fantasy RPG foley & combat pack (96 files): swords, swings, armor, chainmail, spells, doors, wood, leather, coins.",
    },
    "gh_medieval_weapons": {
        "name": "Still North Media Medieval Weapons (CC0 GitHub Mirror)",
        "zip_url": "https://github.com/PanderMusubi/sound-effects-library-weapons/archive/refs/heads/master.zip",
        "page_url": "https://github.com/PanderMusubi/sound-effects-library-weapons",
        "license": "CC0-1.0",
        "author": "Still North Media / PanderMusubi",
        "description": "Raw CC0 blade-on-blade sword clashes and weapon recordings.",
    },
    "oga_80_rpg_sfx": {
        "name": "80 CC0 RPG SFX (rubberduck)",
        "zip_url": "https://opengameart.org/sites/default/files/80-CC0-RPG-SFX_0.zip",
        "page_url": "https://opengameart.org/content/80-cc0-rpg-sfx",
        "license": "CC0-1.0",
        "author": "rubberduck (OpenGameArt)",
        "description": "80 CC0 fantasy RPG SFX: spells, magic casts, chimes, combat hits, potions, UI cues.",
    },
    "oga_100_wood_metal": {
        "name": "100 CC0 Metal and Wood SFX (rubberduck)",
        "zip_url": "https://opengameart.org/sites/default/files/100-CC0-wood-metal-SFX.zip",
        "page_url": "https://opengameart.org/content/100-cc0-metal-and-wood-sfx",
        "license": "CC0-1.0",
        "author": "rubberduck (OpenGameArt)",
        "description": "100 CC0 real metal clangs, sword/plate strikes, and wooden impacts/knocks.",
    },
    "oga_75_breaking_hit": {
        "name": "75 CC0 Breaking / Falling / Hit SFX (rubberduck)",
        "zip_url": "https://opengameart.org/sites/default/files/sfx_breaking_and_falling.zip",
        "page_url": "https://opengameart.org/content/75-cc0-breaking-falling-hit-sfx",
        "license": "CC0-1.0",
        "author": "rubberduck (OpenGameArt)",
        "description": "75 CC0 shattering, breaking, crashing, and heavy physical hit sounds.",
    },
    "oga_25_bang": {
        "name": "25 CC0 Bang / Blast SFX (rubberduck)",
        "zip_url": "https://opengameart.org/sites/default/files/25-CC0-bang-sfx.zip",
        "page_url": "https://opengameart.org/content/25-cc0-bang-firework-sfx",
        "license": "CC0-1.0",
        "author": "rubberduck (OpenGameArt)",
        "description": "25 CC0 explosive bangs, gunfire-style cracks, and firework/blackpowder pops.",
    },
    "oga_100_sfx": {
        "name": "100 CC0 General Game SFX #1 (rubberduck)",
        "zip_url": "https://opengameart.org/sites/default/files/100-CC0-SFX_0.zip",
        "page_url": "https://opengameart.org/content/100-cc0-sfx",
        "license": "CC0-1.0",
        "author": "rubberduck (OpenGameArt)",
        "description": "100 versatile CC0 game SFX: UI clicks, chimes, pickups, swooshes, mechanical clicks.",
    },
    "oga_100_sfx_2": {
        "name": "100 CC0 General Game SFX #2 (rubberduck)",
        "zip_url": "https://opengameart.org/sites/default/files/sfx_100_v2.zip",
        "page_url": "https://opengameart.org/content/100-cc0-sfx-2",
        "license": "CC0-1.0",
        "author": "rubberduck (OpenGameArt)",
        "description": "100 more CC0 game SFX covering combat, UI, pickups, and magic/retro textures.",
    },
}

DEFAULT_CC0_PACK_KEYS = [
    "oga_rpg_pack",
    "gh_medieval_weapons",
    "oga_80_rpg_sfx",
    "oga_100_wood_metal",
    "oga_75_breaking_hit",
    "oga_25_bang",
    "oga_100_sfx",
    "oga_100_sfx_2",
]

# Semantic synonym expansion so human/AI queries find relevant CC0 files easily
QUERY_SYNONYMS: dict[str, list[str]] = {
    "sword": ["knife", "blade", "metal", "slice", "chop", "clang", "plate", "steel"],
    "parry": ["metal", "clang", "plate", "bell", "ring", "knife", "tin"],
    "armor": ["metal", "plate", "heavy", "belt", "chain", "clang", "impact"],
    "shield": ["wood", "metal", "plank", "heavy", "impact", "thud"],
    "hit": ["impact", "chop", "punch", "thud", "strike", "heavy", "generic"],
    "bow": ["creak", "wood", "cloth", "leather", "draw", "door"],
    "arrow": ["slice", "cloth", "whoosh", "wood", "impact"],
    "musket": ["impact", "heavy", "metal", "blast", "mining"],
    "fire": ["cloth", "paper", "crackle", "rustle"],
    "heal": ["chime", "bell", "glass", "confirm", "glass", "magical"],
    "magic": ["glass", "chime", "bell", "shimmer", "sparkle", "cloth"],
    "footstep": ["footstep", "step", "wood", "stone", "grass", "metal"],
    "cloth": ["cloth", "leather", "belt", "book", "handle"],
}


def _infer_ucs_category(name_lower: str) -> str:
    if any(k in name_lower for k in ("knife", "sword", "blade", "chop", "slice")):
        return "WEAP"
    if any(k in name_lower for k in ("impact", "hit", "punch", "mining", "plate", "plank")):
        return "IMP"
    if any(k in name_lower for k in ("footstep", "step")):
        return "FOOT"
    if any(k in name_lower for k in ("cloth", "leather", "belt", "book", "handle", "draw", "bag", "coin")):
        return "FOLEY"
    if any(k in name_lower for k in ("door", "creak", "latch", "wood")):
        return "DOOR"
    if any(k in name_lower for k in ("glass", "bell", "chime", "metal", "tin")):
        return "MTL"
    if any(k in name_lower for k in ("click", "select", "confirm", "ui", "scroll", "tick")):
        return "UI"
    return "MISC"


def _tokenize(text: str) -> list[str]:
    # Split camelCase, snake_case, digits, punctuation
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    spaced = re.sub(r"[^a-zA-Z0-9]+", " ", spaced).lower()
    return [t for t in spaced.split() if len(t) > 1]


class SFXLibraryManager:
    """Downloads free CC0 packs, indexes all local library audio, and performs ranked search."""

    AUDIO_EXTS = {".wav", ".ogg", ".flac", ".mp3"}

    def __init__(self, workspace_root: Path | None = None) -> None:
        self.workspace_root = (workspace_root or Path.cwd()).resolve()
        self.install_root = get_install_root()
        ws_lib = self.workspace_root / "library"
        inst_lib = self.install_root / "library"
        # Use workspace library if it exists and has an index; otherwise share the install_root library
        if (ws_lib / "index.json").exists() or self.workspace_root == self.install_root:
            self.base_root = self.workspace_root
            self.library_root = ws_lib
        elif (inst_lib / "index.json").exists() or inst_lib.exists():
            self.base_root = self.install_root
            self.library_root = inst_lib
        else:
            self.base_root = self.workspace_root
            self.library_root = ws_lib
        self.cc0_root = self.library_root / "cc0"
        self.downloads_root = self.library_root / "downloads"
        self.index_path = self.library_root / "index.json"

    def _discover_zip_url_from_page(self, page_url: str) -> str:
        req = urllib.request.Request(page_url, headers={"User-Agent": "SFXForge/0.1 (+https://local)"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw_html = resp.read().decode("utf-8", errors="ignore")
        unescaped = html.unescape(raw_html)
        matches = re.findall(r'https?://[^"\'\s<>]+\.zip', unescaped, flags=re.IGNORECASE)
        for m in matches:
            if "kenney.nl" in m.lower() or "asset" in m.lower():
                return m
        if matches:
            return matches[0]
        raise RuntimeError(f"Could not locate .zip link on {page_url}")

    def sync_free_packs(self, pack_keys: list[str] | None = None) -> dict[str, Any]:
        """Download and extract verified CC0 commercial packs, then rebuild index."""
        keys = pack_keys or list(DEFAULT_CC0_PACK_KEYS)
        self.downloads_root.mkdir(parents=True, exist_ok=True)
        self.cc0_root.mkdir(parents=True, exist_ok=True)
        results: dict[str, Any] = {}

        for key in keys:
            if key not in FREE_CC0_PACKS:
                results[key] = {"status": "error", "error": f"Unknown pack '{key}'. Known: {list(FREE_CC0_PACKS)}"}
                continue
            info = FREE_CC0_PACKS[key]
            pack_dir = self.cc0_root / key
            zip_file = self.downloads_root / f"{key}.zip"
            try:
                if not pack_dir.exists() or not any(pack_dir.rglob("*")):
                    if not zip_file.exists():
                        zip_url = info.get("zip_url") or self._discover_zip_url_from_page(info["page_url"])
                        req = urllib.request.Request(zip_url, headers={"User-Agent": "SFXForge/0.1 (+https://local)"})
                        with urllib.request.urlopen(req, timeout=90) as resp:
                            zip_file.write_bytes(resp.read())
                    pack_dir.mkdir(parents=True, exist_ok=True)
                    with zipfile.ZipFile(zip_file, "r") as zf:
                        zf.extractall(pack_dir)
                count = sum(1 for p in pack_dir.rglob("*") if p.suffix.lower() in self.AUDIO_EXTS)
                results[key] = {
                    "status": "ok",
                    "name": info["name"],
                    "license": info["license"],
                    "audio_files": count,
                    "path": str(pack_dir),
                }
            except Exception as exc:
                results[key] = {"status": "error", "error": str(exc)}

        idx_summary = self.build_index()
        return {"packs": results, "index": idx_summary}

    def build_index(self) -> dict[str, Any]:
        """Scan all audio files under `library/` (excluding downloads/ and macOS junk) and build searchable index.json."""
        self.library_root.mkdir(parents=True, exist_ok=True)
        ext_priority = {".wav": 0, ".flac": 1, ".ogg": 2, ".mp3": 3}
        best_per_stem: dict[tuple[Path, str], Path] = {}
        for fp in sorted(self.library_root.rglob("*")):
            if not fp.is_file() or fp.suffix.lower() not in self.AUDIO_EXTS:
                continue
            if "downloads" in fp.parts or "__MACOSX" in fp.parts or fp.name.startswith("._"):
                continue
            key = (fp.parent, fp.stem.lower())
            if key not in best_per_stem or ext_priority[fp.suffix.lower()] < ext_priority[best_per_stem[key].suffix.lower()]:
                best_per_stem[key] = fp

        entries: list[dict[str, Any]] = []
        for fp in sorted(best_per_stem.values()):
            rel = fp.relative_to(self.base_root).as_posix()
            rel_lib = fp.relative_to(self.library_root).parts
            pack = rel_lib[1] if (len(rel_lib) >= 2 and rel_lib[0] == "cc0") else (rel_lib[0] if rel_lib else "local")
            license_str = FREE_CC0_PACKS.get(pack, {}).get("license", "CC0-1.0" if "cc0" in fp.parts else "Local/Verify")

            try:
                audio, sr = load_audio_file(fp)
                mono = to_mono(audio)
                dur_ms = round(len(mono) * 1000.0 / float(sr), 1)
                if dur_ms < 5.0:
                    continue
                spec = np.abs(np.fft.rfft(mono.astype(np.float64))) ** 2
                freqs = np.fft.rfftfreq(len(mono), d=1.0 / sr)
                centroid_hz = round(float(np.sum(freqs * spec) / (np.sum(spec) + 1e-12)), 1)
            except Exception:
                continue

            tokens = _tokenize(f"{pack} {fp.parent.name} {fp.stem}")
            ucs = _infer_ucs_category(fp.stem.lower())
            entries.append(
                {
                    "filename": fp.name,
                    "rel_path": rel,
                    "pack": pack,
                    "license": license_str,
                    "ucs_category": ucs,
                    "tokens": sorted(set(tokens)),
                    "duration_ms": dur_ms,
                    "spectral_centroid_hz": centroid_hz,
                }
            )

        payload = {"count": len(entries), "entries": entries}
        self.index_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return {"indexed_count": len(entries), "index_path": str(self.index_path)}

    def load_index(self) -> list[dict[str, Any]]:
        if not self.index_path.exists():
            return []
        data = json.loads(self.index_path.read_text(encoding="utf-8"))
        return data.get("entries", [])

    def search(self, query: str, category: str | None = None, top_k: int = 12) -> list[dict[str, Any]]:
        entries = self.load_index()
        if not entries:
            return []
        q_tokens = _tokenize(query)
        expanded: dict[str, float] = {}
        for tok in q_tokens:
            expanded[tok] = max(expanded.get(tok, 0.0), 3.0)
            for syn in QUERY_SYNONYMS.get(tok, []):
                expanded[syn] = max(expanded.get(syn, 0.0), 1.4)

        scored: list[tuple[float, dict[str, Any]]] = []
        cat_upper = category.upper() if category else None
        for entry in entries:
            if cat_upper and entry.get("ucs_category", "").upper() != cat_upper:
                continue
            score = 0.0
            e_tokens = set(entry.get("tokens", []))
            fname_low = entry["filename"].lower()
            for term, weight in expanded.items():
                if term in e_tokens:
                    score += weight
                elif term in fname_low:
                    score += weight * 0.75
            if score > 0.0 or not q_tokens:
                scored.append((score, entry))

        scored.sort(key=lambda x: (-x[0], x[1]["filename"]))
        return [{**item, "score": round(sc, 2)} for sc, item in scored[:top_k]]
