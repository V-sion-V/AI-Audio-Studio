"""Open-source commercial-safe SoundFont (.sf2/.sf3) catalog and manager."""

from __future__ import annotations

import urllib.request
from pathlib import Path
from typing import Any

from sfxforge.core.paths import get_install_root

# Verified commercial-safe General MIDI SoundFonts
FREE_SOUNDFONTS: dict[str, dict[str, str]] = {
    "musescore_general": {
        "name": "MuseScore General (GM Concert Orchestra & Piano)",
        "filename": "MuseScore_General.sf2",
        "url": "https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/MuseScore_General.sf2",
        "license": "MIT",
        "author": "MuseScore / S. Christian Collins",
        "size_mb": "215",
        "description": "Studio-grade full 128 General MIDI instruments: Grand Piano, Celesta, Glockenspiel, Orchestral Harp, Timpani, Strings, Choir, Brass, Tubular Bells, Crystal FX.",
    },
    "fluidr3_gm": {
        "name": "FluidR3 GM (Classic Open-Source GM Bank)",
        "filename": "FluidR3_GM.sf2",
        "url": "https://sourceforge.net/projects/pianobooster/files/FluidR3_GM.sf2/download",
        "license": "MIT",
        "author": "Frank Wen",
        "size_mb": "148",
        "description": "Classic MIT-licensed 128-instrument General MIDI SoundFont.",
    },
}

# Common General MIDI Program Map (0-based preset indices) for game audio & UI sound design
GM_PROGRAMS: dict[int, str] = {
    0: "Acoustic Grand Piano",
    1: "Bright Acoustic Piano",
    2: "Electric Grand Piano",
    4: "Electric Piano 1",
    6: "Harpsichord",
    8: "Celesta",
    9: "Glockenspiel",
    10: "Music Box",
    11: "Vibraphone",
    12: "Marimba",
    13: "Xylophone",
    14: "Tubular Bells",
    15: "Dulcimer",
    19: "Church Organ",
    24: "Acoustic Guitar (Nylon)",
    40: "Violin",
    45: "Pizzicato Strings",
    46: "Orchestral Harp",
    47: "Timpani",
    48: "String Ensemble 1",
    49: "String Ensemble 2",
    52: "Choir Aahs",
    53: "Voice Oohs",
    55: "Orchestra Hit",
    56: "Trumpet",
    58: "Tuba",
    60: "French Horn",
    61: "Brass Section",
    71: "Clarinet",
    73: "Flute",
    75: "Pan Flute",
    88: "Pad 1 (New Age / Fantasia)",
    89: "Pad 2 (Warm)",
    91: "Pad 4 (Choir)",
    92: "Pad 5 (Bowed Glass)",
    95: "Pad 8 (Sweep)",
    98: "FX 3 (Crystal)",
    99: "FX 4 (Atmosphere)",
    100: "FX 5 (Brightness)",
    102: "FX 7 (Echoes)",
    104: "Sitar",
    107: "Koto",
    109: "Bagpipe",
    112: "Tinkle Bell",
    114: "Steel Drums",
    115: "Woodblock",
    116: "Taiko Drum",
    117: "Melodic Tom",
    119: "Reverse Cymbal",
}

GM_PROGRAM_CHOICES: list[str] = [f"{num}: {name}" for num, name in GM_PROGRAMS.items()]


def parse_program_number(val: str | int) -> int:
    """Accept '0: Acoustic Grand Piano', '46', or 46 and return 0-127 preset index."""
    if isinstance(val, int):
        return max(0, min(127, val))
    s = str(val).strip()
    if ":" in s:
        s = s.split(":", 1)[0].strip()
    if s.isdigit():
        return max(0, min(127, int(s)))
    # Fuzzy match by name
    low = s.lower()
    for num, name in GM_PROGRAMS.items():
        if low in name.lower():
            return num
    return 0


class SoundFontManager:
    """Manages downloading, discovering, and resolving open-source SoundFonts in `library/soundfonts/`."""

    SF_EXTS = {".sf2", ".sf3", ".sfo"}

    def __init__(self, workspace_root: Path | None = None) -> None:
        self.workspace_root = (workspace_root or Path.cwd()).resolve()
        self.install_root = get_install_root()
        ws_sf = self.workspace_root / "library" / "soundfonts"
        inst_sf = self.install_root / "library" / "soundfonts"
        self.sf_dir = ws_sf if (ws_sf.exists() and any(ws_sf.rglob("*.sf*"))) else (inst_sf if inst_sf.exists() else ws_sf)
        self._search_dirs = [ws_sf] if ws_sf == inst_sf else [ws_sf, inst_sf]

    def list_installed(self) -> list[dict[str, Any]]:
        out = []
        seen: set[Path] = set()
        for d in self._search_dirs:
            if not d.exists():
                continue
            for fp in sorted(d.rglob("*")):
                rp = fp.resolve()
                if rp in seen or not fp.is_file() or fp.suffix.lower() not in self.SF_EXTS:
                    continue
                seen.add(rp)
                base = self.workspace_root if str(rp).startswith(str(self.workspace_root)) else self.install_root
                out.append(
                    {
                        "name": fp.stem,
                        "filename": fp.name,
                        "rel_path": rp.relative_to(base).as_posix(),
                        "path": str(rp),
                        "size_mb": round(fp.stat().st_size / (1024 * 1024), 2),
                    }
                )
        return out

    def resolve(self, spec: str = "auto") -> Path:
        """Resolve 'auto', a SoundFont stem/key, or explicit path across workspace and install_root."""
        s = (spec or "auto").strip()
        if s and s.lower() != "auto":
            for cand in (Path(s), self.workspace_root / s, self.install_root / s):
                if cand.exists() and cand.is_file():
                    return cand.resolve()
            for d in self._search_dirs:
                if d.exists():
                    for fp in sorted(d.rglob("*")):
                        if fp.is_file() and fp.suffix.lower() in self.SF_EXTS:
                            if s.lower() in fp.stem.lower() or s.lower() in fp.name.lower():
                                return fp.resolve()
        # Auto pick best installed SoundFont across workspace then install_root
        preferred = ["MuseScore_General.sf2", "GeneralUser_GS.sf2", "FluidR3_GM.sf2"]
        for d in self._search_dirs:
            if not d.exists():
                continue
            for pref in preferred:
                cand = d / pref
                if cand.exists() and cand.stat().st_size > 100_000:
                    return cand.resolve()
            for fp in sorted(d.rglob("*")):
                if fp.is_file() and fp.suffix.lower() in self.SF_EXTS and fp.stat().st_size > 100_000:
                    return fp.resolve()
        raise FileNotFoundError(
            "No SoundFont (.sf2) found in `library/soundfonts/`. Run `sfxforge soundfont sync` to download MuseScore_General.sf2 (MIT license)."
        )

    def sync(self, pack_key: str = "musescore_general") -> dict[str, Any]:
        if pack_key not in FREE_SOUNDFONTS:
            raise ValueError(f"Unknown soundfont key '{pack_key}'. Available: {list(FREE_SOUNDFONTS)}")
        info = FREE_SOUNDFONTS[pack_key]
        self.sf_dir.mkdir(parents=True, exist_ok=True)
        target = self.sf_dir / info["filename"]
        if not target.exists() or target.stat().st_size < 1_000_000:
            tmp = target.with_suffix(".sf2.part")
            req = urllib.request.Request(info["url"], headers={"User-Agent": "SFXForge/0.1 (+https://local)"})
            with urllib.request.urlopen(req, timeout=300) as resp, tmp.open("wb") as fh:
                while True:
                    chunk = resp.read(1024 * 256)
                    if not chunk:
                        break
                    fh.write(chunk)
            if tmp.stat().st_size < 1_000_000:
                tmp.unlink(missing_ok=True)
                raise RuntimeError(f"Downloaded file from {info['url']} is too small; server may have returned HTML instead of .sf2.")
            tmp.replace(target)
        return {
            "status": "ok",
            "pack": pack_key,
            "name": info["name"],
            "license": info["license"],
            "path": str(target),
            "size_mb": round(target.stat().st_size / (1024 * 1024), 2),
        }
