#!/usr/bin/env bash
# Automated SFXForge installer & distributor for Linux / macOS (RTX 5080 / 3080 / Apple Silicon / CPU)
set -euo pipefail

SKILL_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET_DIR="${1:-}"
REPO_URL="${SFXFORGE_REPO_URL:-https://github.com/V-sion-V/AI-Audio-Studio.git}"
WITH_LOCAL_AI="${SFXFORGE_WITH_LOCAL_AI:-0}"
SKIP_LIBRARY="${SFXFORGE_SKIP_LIBRARY:-0}"

echo "=== SFXForge Automated Bootstrap (POSIX) ==="
echo "Skill directory: $SKILL_DIR"

if [[ -z "$TARGET_DIR" ]]; then
  CANDIDATE="$(cd "$SKILL_DIR/../../.." 2>/dev/null && pwd || true)"
  if [[ -n "$CANDIDATE" && -f "$CANDIDATE/pyproject.toml" && -d "$CANDIDATE/sfxforge" ]]; then
    TARGET_DIR="$CANDIDATE"
  else
    TARGET_DIR="$(pwd)"
  fi
fi

echo "Target workspace: $TARGET_DIR"
mkdir -p "$TARGET_DIR"

if [[ ! -d "$TARGET_DIR/sfxforge" ]]; then
  BUNDLED_ZIP="$SKILL_DIR/resources/sfxforge_source.zip"
  if [[ -f "$BUNDLED_ZIP" ]]; then
    echo "Unpacking self-contained SFXForge source bundle into $TARGET_DIR..."
    unzip -o "$BUNDLED_ZIP" -d "$TARGET_DIR" >/dev/null
  elif [[ -n "$REPO_URL" ]]; then
    echo "Cloning SFXForge repository from $REPO_URL..."
    git clone "$REPO_URL" "$TARGET_DIR"
  else
    echo "ERROR: sfxforge source not found and neither resources/sfxforge_source.zip nor SFXFORGE_REPO_URL is set." >&2
    exit 1
  fi
fi

cd "$TARGET_DIR"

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

[[ -d .git ]] || (git init && git branch -M main)

if [[ "$SKIP_LIBRARY" != "1" ]]; then
  .venv/bin/sfxforge library sync-free
  .venv/bin/sfxforge soundfont sync --pack musescore_general
fi

.venv/bin/sfxforge doctor
echo "SFXForge bootstrap completed!"
