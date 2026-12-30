<#
.SYNOPSIS
    AI-Audio-Studio (SFXForge) Windows Installer.
.DESCRIPTION
    Installs SFXForge, Python venv, CC0 SFX libraries, MIT SoundFont, optional local GPU AI models
    (HF_HOME kept inside InstallDir), and dynamically installs + rewrites the global Agent Skill
    at ~/.gemini/config/skills/sfxforge/SKILL.md so it works from any workspace on this computer.
#>
param(
    [string]$InstallDir = "",
    [string]$RepoUrl = "https://github.com/V-sion-V/AI-Audio-Studio.git",
    [string]$SkillDestDir = "",
    [switch]$WithLocalAI,
    [switch]$SkipLibrarySync,
    [string]$FreesoundApiKey = ""
)

$ErrorActionPreference = "Stop"

# Default centralized install location: ~/FocolVisionTools/AIAudioStudio
if (-not $InstallDir) {
    $InstallDir = Join-Path $HOME "FocolVisionTools\AIAudioStudio"
}
$InstallDir = [System.IO.Path]::GetFullPath($InstallDir)

if (-not $SkillDestDir) {
    $SkillDestDir = Join-Path $HOME ".gemini\config\skills\sfxforge"
}

Write-Host "=== AI-Audio-Studio (SFXForge) Installer ===" -ForegroundColor Cyan
Write-Host "Install directory : $InstallDir"
Write-Host "Global Skill path : $SkillDestDir"

# 1. Obtain or update repository inside InstallDir
$ScriptRepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..") -ErrorAction SilentlyContinue
if (-not (Test-Path (Join-Path $InstallDir "sfxforge"))) {
    if ($ScriptRepoRoot -and ($ScriptRepoRoot.Path -eq $InstallDir)) {
        Write-Host "Using existing repository at $InstallDir." -ForegroundColor Green
    } else {
        New-Item -ItemType Directory -Force -Path (Split-Path -Parent $InstallDir) | Out-Null
        Write-Host "Cloning AI-Audio-Studio from $RepoUrl into $InstallDir..." -ForegroundColor Yellow
        git clone $RepoUrl $InstallDir
    }
} else {
    Write-Host "Existing installation detected at $InstallDir (updating dependencies/skill in place)." -ForegroundColor Green
}

Push-Location $InstallDir
try {
    # Keep ALL HuggingFace model weights cleanly inside <InstallDir>\models\huggingface
    $HfHome = Join-Path $InstallDir "models\huggingface"
    New-Item -ItemType Directory -Force -Path $HfHome | Out-Null
    $env:HF_HOME = $HfHome
    $env:SFXFORGE_HOME = $InstallDir

    # 2. Detect NVIDIA GPU
    $GpuName = ""
    try {
        $GpuName = (& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1).Trim()
    } catch {}
    if ($GpuName) {
        Write-Host "Detected NVIDIA GPU: $GpuName" -ForegroundColor Green
    } else {
        Write-Host "No NVIDIA GPU detected (CPU / procedural + CC0 + MIDI mode)." -ForegroundColor Yellow
    }

    # 3. Check FFmpeg
    if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
        Write-Host "WARNING: ffmpeg not found on PATH. Recommended: winget install Gyan.FFmpeg" -ForegroundColor Yellow
    }

    # 4. Create isolated Python 3.11 venv via uv (preferred) or python -m venv
    $HasUv = [bool](Get-Command uv -ErrorAction SilentlyContinue)
    if ($HasUv) {
        if (-not (Test-Path ".venv")) {
            uv venv --python 3.11 .venv
        }
        $VenvPy = Join-Path $InstallDir ".venv\Scripts\python.exe"
        uv pip install --python $VenvPy --link-mode=copy -e ".[vst3,dev]"
    } else {
        if (-not (Test-Path ".venv")) {
            python -m venv .venv
        }
        $VenvPy = Join-Path $InstallDir ".venv\Scripts\python.exe"
        & $VenvPy -m pip install --upgrade pip
        & $VenvPy -m pip install -e ".[vst3,dev]"
    }

    # 5. Optional Local GPU AI Stack (auto-select cu128 for RTX 50-series Blackwell, cu124 for RTX 30/40-series)
    if ($WithLocalAI) {
        if (-not $GpuName) {
            $CudaIndex = "https://download.pytorch.org/whl/cpu"
        } elseif ($GpuName -match "50[6789]0|Blackwell") {
            Write-Host "RTX 50-series (Blackwell sm_120) detected -> PyTorch cu128" -ForegroundColor Green
            $CudaIndex = "https://download.pytorch.org/whl/cu128"
        } else {
            Write-Host "RTX 30/40-series GPU detected -> PyTorch cu124" -ForegroundColor Green
            $CudaIndex = "https://download.pytorch.org/whl/cu124"
        }
        if ($HasUv) {
            uv pip install --python $VenvPy --link-mode=copy torch torchaudio torchvision --index-url $CudaIndex
            uv pip install --python $VenvPy --link-mode=copy -e ".[ai-local,clean]" tqdm sentencepiece protobuf torchlibrosa
            uv pip install --python $VenvPy --link-mode=copy --no-deps git+https://github.com/declare-lab/TangoFlux
        } else {
            & $VenvPy -m pip install torch torchaudio torchvision --index-url $CudaIndex
            & $VenvPy -m pip install -e ".[ai-local,clean]" tqdm sentencepiece protobuf torchlibrosa
            & $VenvPy -m pip install --no-deps git+https://github.com/declare-lab/TangoFlux
        }
    }

    $SfxExe = Join-Path $InstallDir ".venv\Scripts\sfxforge.exe"

    # 6. Sync free commercial CC0 SFX library + MIT SoundFont inside InstallDir
    if (-not $SkipLibrarySync) {
        Write-Host "Syncing 8 free commercial CC0 SFX packs into $InstallDir\library..." -ForegroundColor Cyan
        & $SfxExe --workspace $InstallDir library sync-free
        Write-Host "Syncing MIT-licensed MuseScore_General.sf2 SoundFont..." -ForegroundColor Cyan
        & $SfxExe --workspace $InstallDir soundfont sync --pack musescore_general
    }

    # 7. Optional Freesound binding
    if ($FreesoundApiKey) {
        Write-Host "Configuring Freesound API v2 key..." -ForegroundColor Cyan
        & $SfxExe --workspace $InstallDir library freesound-auth $FreesoundApiKey
    }

    # 8. Install & dynamically rewrite Global Skill with resolved absolute paths
    Write-Host "Installing usage-only Skill and rewriting tool paths -> $SkillDestDir..." -ForegroundColor Cyan
    & $VenvPy (Join-Path $InstallDir "scripts\install_skill.py") --install-dir $InstallDir --dest-skill-dir $SkillDestDir

    # 9. Health check
    Write-Host "`nRunning SFXForge Doctor..." -ForegroundColor Cyan
    & $SfxExe --workspace $InstallDir doctor
    Write-Host "`nInstallation completed!" -ForegroundColor Green
    Write-Host "All tool binaries, libraries, SoundFonts, and models live under: $InstallDir"
    Write-Host "Global Skill installed & linked at: $SkillDestDir\SKILL.md"
} finally {
    Pop-Location
}
