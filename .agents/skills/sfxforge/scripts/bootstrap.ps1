<#
.SYNOPSIS
    Automated SFXForge installer & distributor for Windows (RTX 5080 / RTX 3080 / CPU).
.DESCRIPTION
    Bootstraps the complete SFXForge plugin-first game SFX workflow on a new machine:
    1. Locates or unpacks/clones the SFXForge source workspace.
    2. Creates an isolated Python 3.11 venv via `uv` (or stdlib venv fallback).
    3. Installs core DSP/DAW engine + optional local GPU AI stack (auto-detecting RTX 50-series cu128 vs RTX 30/40-series cu124).
    4. Syncs free commercial CC0 SFX libraries (OpenGameArt RPG Sound Pack + Medieval Weapons).
    5. Runs `sfxforge doctor` verification.
#>
param(
    [string]$TargetDir = "",
    [string]$RepoUrl = "https://github.com/V-sion-V/AI-Audio-Studio.git",
    [switch]$WithLocalAI,
    [switch]$SkipLibrarySync
)

$ErrorActionPreference = "Stop"

$SkillDir = Split-Path -Parent $PSScriptRoot
Write-Host "=== SFXForge Automated Bootstrap (Windows) ===" -ForegroundColor Cyan
Write-Host "Skill directory: $SkillDir"

# 1. Resolve workspace directory
if (-not $TargetDir) {
    # Check if we are already inside an SFXForge repo (.agents/skills/sfxforge -> repo root is 3 levels up)
    $CandidateRoot = Resolve-Path (Join-Path $SkillDir "..\..\..") -ErrorAction SilentlyContinue
    if ($CandidateRoot -and (Test-Path (Join-Path $CandidateRoot "pyproject.toml")) -and (Test-Path (Join-Path $CandidateRoot "sfxforge"))) {
        $TargetDir = $CandidateRoot.Path
    } else {
        $TargetDir = (Get-Location).Path
    }
}

Write-Host "Target workspace: $TargetDir"

# If workspace does not yet contain sfxforge/, unpack bundled source archive or clone RepoUrl
if (-not (Test-Path (Join-Path $TargetDir "sfxforge"))) {
    $BundledZip = Join-Path $SkillDir "resources\sfxforge_source.zip"
    if (Test-Path $BundledZip) {
        Write-Host "Unpacking self-contained SFXForge source bundle into $TargetDir..." -ForegroundColor Yellow
        New-Item -ItemType Directory -Force -Path $TargetDir | Out-Null
        Expand-Archive -Path $BundledZip -DestinationPath $TargetDir -Force
    } elseif ($RepoUrl) {
        Write-Host "Cloning SFXForge repository from $RepoUrl into $TargetDir..." -ForegroundColor Yellow
        git clone $RepoUrl $TargetDir
    } else {
        throw "SFXForge source code not found at $TargetDir, no bundled resources\sfxforge_source.zip present, and -RepoUrl not provided."
    }
}

Push-Location $TargetDir
try {
    # 2. Detect GPU architecture for smart PyTorch CUDA wheel selection
    $GpuName = ""
    try {
        $GpuName = (& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1).Trim()
    } catch {}
    if ($GpuName) {
        Write-Host "Detected NVIDIA GPU: $GpuName" -ForegroundColor Green
    } else {
        Write-Host "No NVIDIA GPU detected (running in CPU / procedural + CC0 mode)." -ForegroundColor Yellow
    }

    # 3. Check FFmpeg
    if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
        Write-Host "WARNING: ffmpeg not found on PATH. Install via: winget install Gyan.FFmpeg" -ForegroundColor Yellow
    } else {
        Write-Host "FFmpeg detected: $((Get-Command ffmpeg).Source)" -ForegroundColor Green
    }

    # 4. Create isolated venv via uv (preferred) or python -m venv
    $HasUv = [bool](Get-Command uv -ErrorAction SilentlyContinue)
    if ($HasUv) {
        Write-Host "Creating/updating .venv using uv..." -ForegroundColor Cyan
        if (-not (Test-Path ".venv")) {
            uv venv --python 3.11 .venv
        }
        $VenvPy = Join-Path $TargetDir ".venv\Scripts\python.exe"
        uv pip install --python $VenvPy --link-mode=copy -e ".[vst3,dev]"
    } else {
        Write-Host "uv not found; falling back to python -m venv..." -ForegroundColor Yellow
        if (-not (Test-Path ".venv")) {
            python -m venv .venv
        }
        $VenvPy = Join-Path $TargetDir ".venv\Scripts\python.exe"
        & $VenvPy -m pip install --upgrade pip
        & $VenvPy -m pip install -e ".[vst3,dev]"
    }

    # 5. Optional Local GPU AI Stack (TangoFlux / Stable Audio Open / Librosa)
    if ($WithLocalAI) {
        if (-not $GpuName) {
            Write-Host "WARNING: -WithLocalAI requested without NVIDIA GPU; installing CPU PyTorch." -ForegroundColor Yellow
            $CudaIndex = "https://download.pytorch.org/whl/cpu"
        } elseif ($GpuName -match "50[6789]0|Blackwell") {
            Write-Host "RTX 50-series (Blackwell sm_120) detected -> using PyTorch cu128 index." -ForegroundColor Green
            $CudaIndex = "https://download.pytorch.org/whl/cu128"
        } else {
            Write-Host "RTX 30/40-series GPU detected -> using PyTorch cu124 index." -ForegroundColor Green
            $CudaIndex = "https://download.pytorch.org/whl/cu124"
        }
        $VenvPy = Join-Path $TargetDir ".venv\Scripts\python.exe"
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

    # 6. Initialize local git repo if missing
    if (-not (Test-Path ".git")) {
        Write-Host "Initializing local git repository for dynamic iteration..." -ForegroundColor Cyan
        git init
        git branch -M main
    }

    # 7. Sync free commercial CC0 SFX library + MIT SoundFont
    $SfxExe = Join-Path $TargetDir ".venv\Scripts\sfxforge.exe"
    if (-not $SkipLibrarySync) {
        Write-Host "Syncing free commercial CC0 SFX packs..." -ForegroundColor Cyan
        & $SfxExe library sync-free
        Write-Host "Syncing open-source MIT SoundFont (MuseScore_General.sf2)..." -ForegroundColor Cyan
        & $SfxExe soundfont sync --pack musescore_general
    }

    # 8. Health verification
    Write-Host "`nRunning SFXForge Doctor..." -ForegroundColor Cyan
    & $SfxExe doctor
    Write-Host "`nSFXForge bootstrap completed successfully!" -ForegroundColor Green
    Write-Host "Launch Studio GUI: $SfxExe gui"
    Write-Host "Launch MCP Server: $SfxExe mcp"
} finally {
    Pop-Location
}
