# One-time setup of the local AI coach: installs Ollama (runs language models on this PC's
# NVIDIA GPU, nothing leaves the PC) and downloads the coaching model.
#   powershell -ExecutionPolicy Bypass -File start_ai_coach.ps1            (default model)
#   powershell -ExecutionPolicy Bypass -File start_ai_coach.ps1 qwen2.5:3b (smaller, faster)
param([string]$Model = "qwen2.5:7b")
$ErrorActionPreference = "Stop"

function Find-Ollama {
    $cmd = Get-Command ollama -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $default = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (Test-Path $default) { return $default }
    return $null
}

$ollama = Find-Ollama
if (-not $ollama) {
    Write-Host "Installing Ollama (about 1 GB) with winget..." -ForegroundColor Cyan
    winget install --id Ollama.Ollama -e --accept-source-agreements --accept-package-agreements
    $ollama = Find-Ollama
    if (-not $ollama) { Write-Host "Ollama did not install. Get it from https://ollama.com/download and run this again." -ForegroundColor Red; exit 1 }
}

# Make sure the Ollama service is running.
try { Invoke-RestMethod http://127.0.0.1:11434/api/tags -TimeoutSec 2 | Out-Null }
catch {
    Write-Host "Starting Ollama..." -ForegroundColor Cyan
    Start-Process $ollama -ArgumentList "serve" -WindowStyle Hidden
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep 1
        try { Invoke-RestMethod http://127.0.0.1:11434/api/tags -TimeoutSec 2 | Out-Null; break } catch {}
    }
}

Write-Host "Downloading the coaching model $Model (once; a few GB)..." -ForegroundColor Cyan
& $ollama pull $Model
if ($LASTEXITCODE -ne 0) { Write-Host "Model download failed." -ForegroundColor Red; exit 1 }
Write-Host "AI coach ready: $Model. In the app: Settings -> AI coach -> Test AI coach." -ForegroundColor Green
