"""Packages SFXForge source + Skill into a self-contained portable Skill folder/zip for one-step transfer to another PC."""

from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

INCLUDE_PATHS = [
    ".gitignore",
    "LICENSE",
    "pyproject.toml",
    "README.md",
    "sfxforge",
    "plugins",
    "tests",
]

EXCLUDE_PARTS = {"__pycache__", ".venv", ".pytest_cache", ".sfxforge_cache", "downloads"}


def build_portable_skill(repo_root: Path, output_zip: Path) -> Path:
    skill_src = repo_root / ".agents" / "skills" / "sfxforge"
    if not skill_src.exists():
        raise FileNotFoundError(f"Skill directory not found: {skill_src}")

    # 1. Build clean sfxforge_source.zip inside skill resources/
    resources_dir = skill_src / "resources"
    resources_dir.mkdir(parents=True, exist_ok=True)
    source_zip = resources_dir / "sfxforge_source.zip"

    with zipfile.ZipFile(source_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for item in INCLUDE_PATHS:
            p = repo_root / item
            if not p.exists():
                continue
            if p.is_file():
                zf.write(p, arcname=p.relative_to(repo_root).as_posix())
            else:
                for sub in sorted(p.rglob("*")):
                    if sub.is_dir() or any(part in EXCLUDE_PARTS for part in sub.parts):
                        continue
                    if sub.suffix in {".pyc", ".pyo"}:
                        continue
                    zf.write(sub, arcname=sub.relative_to(repo_root).as_posix())

    # 2. Package the entire .agents/skills/sfxforge/ directory (including resources/sfxforge_source.zip) into output_zip
    output_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for sub in sorted(skill_src.rglob("*")):
            if sub.is_dir() or "__pycache__" in sub.parts:
                continue
            arc = Path("sfxforge") / sub.relative_to(skill_src)
            zf.write(sub, arcname=arc.as_posix())

    print(f"Created self-contained Skill source archive: {source_zip} ({source_zip.stat().st_size // 1024} KB)")
    print(f"Created portable distributable Skill bundle: {output_zip} ({output_zip.stat().st_size // 1024} KB)")
    return output_zip


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[4]
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else root / "dist" / "sfxforge-skill-portable.zip"
    build_portable_skill(root, out)
