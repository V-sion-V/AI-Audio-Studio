"""Install-root vs active-workspace path resolution so one global install serves all game projects."""

from __future__ import annotations

import os
from pathlib import Path


def get_install_root() -> Path:
    """Return the SFXForge tool installation root (defaulting to the package parent directory).

    Priority:
    1. `SFXFORGE_HOME` environment variable (if set)
    2. Parent directory of the `sfxforge/` package (e.g. `~/FocolVisionTools/AIAudioStudio`)
    """
    env_home = os.environ.get("SFXFORGE_HOME", "").strip()
    if env_home:
        return Path(env_home).expanduser().resolve()
    return Path(__file__).resolve().parents[2]


def get_models_dir(install_root: Path | None = None) -> Path:
    """Return the centralized HuggingFace / local AI models directory inside install_root."""
    root = (install_root or get_install_root()).resolve()
    return root / "models" / "huggingface"


def configure_hf_home(install_root: Path | None = None) -> Path:
    """Ensure HuggingFace caches weights under `<install_root>/models/huggingface` unless explicitly overridden."""
    hf_dir = get_models_dir(install_root)
    if not os.environ.get("HF_HOME", "").strip():
        hf_dir.mkdir(parents=True, exist_ok=True)
        os.environ["HF_HOME"] = str(hf_dir)
    return Path(os.environ["HF_HOME"]).expanduser().resolve()
