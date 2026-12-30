"""Installs the SFXForge Skill into a target skill directory while dynamically rewriting tool path links."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path


def install_skill(
    source_skill_dir: Path,
    install_dir: Path,
    dest_skill_dir: Path,
) -> Path:
    """Copy skill files from source_skill_dir to dest_skill_dir and rewrite path placeholders."""
    install_root = install_dir.expanduser().resolve()
    dest = dest_skill_dir.expanduser().resolve()

    if os.name == "nt":
        sfx_exe = install_root / ".venv" / "Scripts" / "sfxforge.exe"
        py_exe = install_root / ".venv" / "Scripts" / "python.exe"
    else:
        sfx_exe = install_root / ".venv" / "bin" / "sfxforge"
        py_exe = install_root / ".venv" / "bin" / "python"

    hf_home = install_root / "models" / "huggingface"

    replacements = {
        "{{INSTALL_DIR}}": str(install_root),
        "{{SFXFORGE_EXE}}": str(sfx_exe),
        "{{PYTHON_EXE}}": str(py_exe),
        "{{HF_HOME}}": str(hf_home),
        "{{PLUGINS_DIR}}": str(install_root / "plugins"),
    }

    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)

    for item in sorted(source_skill_dir.rglob("*")):
        rel = item.relative_to(source_skill_dir)
        target = dest / rel
        if item.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        if item.suffix.lower() in {".md", ".txt", ".json"}:
            content = item.read_text(encoding="utf-8")
            for token, value in replacements.items():
                content = content.replace(token, value)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)

    return dest / "SKILL.md"


def main() -> None:
    parser = argparse.ArgumentParser(description="Install SFXForge Skill and rewrite installed tool paths.")
    parser.add_argument("--install-dir", required=True, help="Resolved SFXForge installation directory.")
    parser.add_argument(
        "--source-skill-dir",
        default=None,
        help="Path to template skill directory (defaults to <install-dir>/.agents/skills/sfxforge).",
    )
    parser.add_argument(
        "--dest-skill-dir",
        default=str(Path.home() / ".gemini" / "config" / "skills" / "sfxforge"),
        help="Target global skill installation directory (default: ~/.gemini/config/skills/sfxforge).",
    )
    args = parser.parse_args()

    inst = Path(args.install_dir).expanduser().resolve()
    src = Path(args.source_skill_dir).expanduser().resolve() if args.source_skill_dir else (inst / ".agents" / "skills" / "sfxforge")
    dest = Path(args.dest_skill_dir).expanduser().resolve()

    if not src.exists():
        print(f"ERROR: Source skill directory not found: {src}", file=sys.stderr)
        sys.exit(1)

    written = install_skill(src, inst, dest)
    print(f"[SFXForge] Installed Skill -> {written}")
    print(f"           Linked Install Dir -> {inst}")


if __name__ == "__main__":
    main()
