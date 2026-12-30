"""Freesound API v2 client, credential store (git-ignored), search, and CC0/CC-BY sample puller."""

from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from sfxforge.core.audio_utils import load_audio_file, save_wav
from sfxforge.core.paths import get_install_root


class FreesoundClient:
    """Connects a user's Freesound account (API v2 token) to SFXForge search & caching."""

    BASE_URL = "https://freesound.org/apiv2"

    def __init__(self, workspace_root: Path | None = None, api_key: str | None = None) -> None:
        self.workspace_root = (workspace_root or Path.cwd()).resolve()
        self.install_root = get_install_root()
        self.secrets_path = self.install_root / ".sfxforge_secrets.json"
        self._ws_secrets_path = self.workspace_root / ".sfxforge_secrets.json"
        self.cache_dir = self.install_root / "library" / "cache" / "freesound"
        self.library_fs_dir = self.install_root / "library" / "freesound"
        self._api_key = api_key

    def get_api_key(self) -> str:
        if self._api_key:
            return self._api_key.strip()
        env_key = os.environ.get("FREESOUND_API_KEY", "").strip()
        if env_key:
            return env_key
        for sp in (self._ws_secrets_path, self.secrets_path):
            if sp.exists():
                try:
                    data = json.loads(sp.read_text(encoding="utf-8"))
                    k = str(data.get("freesound_api_key", "")).strip()
                    if k:
                        return k
                except Exception:
                    pass
        raise RuntimeError(
            "Freesound API key not configured. Get your free API key at https://freesound.org/apiv2/apply/ "
            "and run: `sfxforge library freesound-auth <YOUR_API_KEY>` (or set FREESOUND_API_KEY env var)."
        )

    def save_api_key(self, api_key: str) -> Path:
        data: dict[str, Any] = {}
        if self.secrets_path.exists():
            try:
                data = json.loads(self.secrets_path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        data["freesound_api_key"] = api_key.strip()
        self.secrets_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self._api_key = api_key.strip()
        return self.secrets_path

    DEFAULT_HEADERS = {
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (compatible; SFXForge/0.1; +https://freesound.org/apiv2/)",
    }

    def _get_json(self, endpoint: str, params: dict[str, Any]) -> dict[str, Any]:
        token = self.get_api_key()
        url = f"{self.BASE_URL}{endpoint}?{urllib.parse.urlencode(params)}"
        headers = {**self.DEFAULT_HEADERS, "Authorization": f"Token {token}"}
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def search(
        self,
        query: str,
        license_filter: str = "cc0",
        max_duration_sec: float = 8.0,
        min_duration_sec: float = 0.05,
        page_size: int = 12,
        sort: str = "score",
    ) -> list[dict[str, Any]]:
        """Search Freesound API v2 with optional CC0 / CC-BY license filter."""
        filters = [f"duration:[{min_duration_sec} TO {max_duration_sec}]"]
        lf = license_filter.lower().strip()
        if lf == "cc0":
            filters.append('license:"Creative Commons 0"')
        elif lf == "cc-by":
            filters.append('(license:"Creative Commons 0" OR license:"Attribution")')

        data = self._get_json(
            "/search/text/",
            {
                "query": query,
                "filter": " ".join(filters),
                "fields": "id,name,duration,license,username,tags,avg_rating,num_downloads,previews,url",
                "page_size": max(1, min(50, page_size)),
                "sort": sort,
            },
        )
        out = []
        for item in data.get("results", []):
            previews = item.get("previews") or {}
            out.append(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "duration_sec": round(float(item.get("duration", 0.0)), 2),
                    "license": item.get("license", ""),
                    "username": item.get("username", ""),
                    "rating": round(float(item.get("avg_rating", 0.0)), 2),
                    "downloads": int(item.get("num_downloads", 0)),
                    "tags": item.get("tags", [])[:8],
                    "url": item.get("url", ""),
                    "preview_url": previews.get("preview-hq-ogg")
                    or previews.get("preview-hq-mp3")
                    or previews.get("preview-lq-ogg")
                    or previews.get("preview-lq-mp3")
                    or "",
                }
            )
        return out

    def get_sound(self, sound_id: int) -> dict[str, Any]:
        return self._get_json(
            f"/sounds/{sound_id}/",
            {"fields": "id,name,duration,license,username,tags,previews,url,samplerate,channels"},
        )

    def pull_sound(
        self,
        sound_id: int,
        to_library: bool = True,
        convert_wav_48k: bool = True,
    ) -> dict[str, Any]:
        """Download HQ preview of a Freesound asset into cache or persistent local library."""
        meta = self.get_sound(sound_id)
        previews = meta.get("previews") or {}
        dl_url = (
            previews.get("preview-hq-ogg")
            or previews.get("preview-hq-mp3")
            or previews.get("preview-lq-ogg")
            or previews.get("preview-lq-mp3")
        )
        if not dl_url:
            raise RuntimeError(f"No downloadable preview URL found for Freesound ID {sound_id}")

        ext = ".ogg" if ".ogg" in dl_url else ".mp3"
        safe_stem = re.sub(r"[^a-zA-Z0-9_-]+", "_", str(meta.get("name", f"fs_{sound_id}"))).strip("_")[:48]
        dest_dir = self.library_fs_dir if to_library else self.cache_dir
        dest_dir.mkdir(parents=True, exist_ok=True)
        raw_path = dest_dir / f"fs_{sound_id}_{safe_stem}{ext}"

        if not raw_path.exists():
            req = urllib.request.Request(dl_url, headers={"User-Agent": self.DEFAULT_HEADERS["User-Agent"]})
            with urllib.request.urlopen(req, timeout=45) as resp:
                raw_path.write_bytes(resp.read())

        final_path = raw_path
        if convert_wav_48k:
            wav_path = raw_path.with_suffix(".wav")
            if not wav_path.exists():
                audio, sr = load_audio_file(raw_path, target_sr=48000)
                save_wav(wav_path, audio, sr, bit_depth=24, mono=False)
            final_path = wav_path
            if to_library and raw_path.exists():
                raw_path.unlink(missing_ok=True)

        # Save license sidecar so provenance stays 100% auditable
        sidecar = final_path.with_suffix(".freesound.json")
        sidecar.write_text(
            json.dumps(
                {
                    "id": sound_id,
                    "name": meta.get("name"),
                    "username": meta.get("username"),
                    "license": meta.get("license"),
                    "url": meta.get("url"),
                    "tags": meta.get("tags", []),
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return {
            "id": sound_id,
            "name": meta.get("name"),
            "author": meta.get("username"),
            "license": meta.get("license"),
            "path": str(final_path),
            "url": meta.get("url"),
        }
