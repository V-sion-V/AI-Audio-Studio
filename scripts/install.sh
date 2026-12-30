#!/usr/bin/env bash
# AI-Audio-Studio (SFXForge) Linux / macOS Installer
# Default install root: ~/FocolVisionTools/AIAudioStudio
set -euo pipefail

INSTALL_DIR="${1:-$HOME/FocolVisionTools/AIAudioStudio}"
REPO_URL="${SFXFORGE_REPO_URL:-https://github.com/V-sion-V/AI-Audio-Studio.git}"
SKILL_DEST_DIR="${SFXFORGE_SKILL_DEST:-$HOME/.gemini/config/skills/sfxforge}"
WITH_LOCAL_AI="${SFXFORGE_WITH_LOCAL_AI:-0}"
SKIP_LIBRARY="${SFXFORGE_SKIP_LIBRARY:-0}"
FREESOUND_KEY="${FREESOUND_API_KEY:-}"

# Expand leading ~
INSTALL_DIR="${INSTALL_DIR/#\~/$HOME}"
mkdir -p "$(dirname "$INSTALL_DIR")"
INSTALL_DIR="$(cd "$(dirname "$INSTALL_DIR")" && pwd)/$(basename "$INSTALL_DIR")"

echo "=== AI-Audio-Studio (SFXForge) Installer (POSIX) ==="
echo "Install directory : $INSTALL_DIR"
echo "Global Skill path : $SKILL_DEST_DIR"

if [[ ! -d "$INSTALL_DIR/sfxforge" ]]; then
  echo "Cloning AI-Audio-Studio from $REPO_URL into $INSTALL_DIR..."
  git clone "$REPO_URL" "$INSTALL_DIR"
else
  echo "Existing installation detected at $INSTALL_DIR (updating in place)."
fi

cd "$INSTALL_DIR"

export HF_HOME="$INSTALL_DIR/models/huggingface"
export SFXFORGE_HOME="$INSTALL_DIR"
mkdir -p "$HF_HOME"

GPU_NAME=""
if command -v nvidia-smi >/dev/null 2>&1; then
  GPU_NAME="$(nvidia-smi --query-gpu=name --format=csv,noheader | head -n 1 || true)"
  echo "Detected NVIDIA GPU: $GPU_NAME"
fi

if command -v uv >/dev/null 2>&1; then
  [[ -d .venv ]] || uv venv --python 3.11 .venv
  uv pip install --python .venv/bin/python -e ".[vst3,dev]"
else
  [[ -d .venv ]] || python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -e ".[vst3,dev]"
fi

if [[ "$WITH_LOCAL_AI" == "1" ]]; then
  CUDA_INDEX="https://download.pytorch.org/whl/cpu"
  if [[ "$GPU_NAME" =~ 50[6789]0|Blackwell ]]; then
    CUDA_INDEX="https://download.pytorch.org/whl/cu128"
  elif [[ -n "$GPU_NAME" ]]; then
    CUDA_INDEX="https://download.pytorch.org/whl/cu124"
  fi
  echo "Installing PyTorch from $CUDA_INDEX + local AI audio stack..."
  if command -v uv >/dev/null 2>&1; then
    uv pip install --python .venv/bin/python torch torchaudio torchvision --index-url "$CUDA_INDEX"
    uv pip install --python .venv/bin/python -e ".[ai-local,clean]" tqdm sentencepiece protobuf torchlibrosa
    uv pip install --python .venv/bin/python --no-deps git+https://github.com/declare-lab/TangoFlux
  else
    .venv/bin/pip install torch torchaudio torchvision --index-url "$CUDA_INDEX"
    .venv/bin/pip install -e ".[ai-local,clean]" tqdm sentencepiece protobuf torchlibrosa
    .venv/bin/pip install --no-deps git+https://github.com/declare-lab/TangoFlux
  fi
fi

if [[ "$SKIP_LIBRARY" != "1" ]]; then
  .venv/bin/sfxforge --workspace "$INSTALL_DIR" library sync-free
  .venv/bin/sfxforge --workspace "$INSTALL_DIR" soundfont sync --pack musescore_general
fi

if [[ -n "$FREESOUND_KEY" ]]; then
  .venv/bin/sfxforge --workspace "$INSTALL_DIR" library freesound-auth "$FREESOUND_KEY"
fi

.venv/bin/python scripts/install_skill.py --install-dir "$INSTALL_DIR" --dest-skill-dir "$SKILL_DEST_DIR"
.venv/bin/sfxforge --workspace "$INSTALL_DIR" doctor

echo "Installation completed! Tool root: $INSTALL_DIR | Global Skill: $SKILL_DEST_DIR/SKILL.md"
