# One-time setup of the local AI coach. Downloads the official portable Ollama build
# (runs language models on this PC's NVIDIA GPU; nothing leaves the PC) into
# tools\ollama, and the coaching model into data\ollama. Everything stays inside the
# project folder; the app starts Ollama by itself when the coach is needed.
#   powershell -ExecutionPolicy Bypass -File start_ai_coach.ps1            (default model)
#   powershell -ExecutionPolicy Bypass -File start_ai_coach.ps1 qwen2.5:3b (smaller, faster)
param([string]$Model = "qwen2.5:7b")
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"  # Invoke-WebRequest is very slow with the progress bar
$root = $PSScriptRoot
$toolDir = Join-Path $root "tools\ollama"
$exe = Join-Path $toolDir "ollama.exe"
$env:OLLAMA_MODELS = Join-Path $root "data\ollama\models"

if (-not (Test-Path $exe)) {
    $zip = Join-Path $env:TEMP "ollama-windows-amd64.zip"
    $url = "https://github.com/ollama/ollama/releases/latest/download/ollama-windows-amd64.zip"
    Write-Host "Downloading Ollama from $url ..." -ForegroundColor Cyan
    Invoke-WebRequest $url -OutFile $zip -UseBasicParsing
    Write-Host "Unpacking to $toolDir ..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Force $toolDir | Out-Null
    Expand-Archive $zip -DestinationPath $toolDir -Force
    Remove-Item $zip
    if (-not (Test-Path $exe)) { Write-Host "ollama.exe not found after unpacking." -ForegroundColor Red; exit 1 }
}
New-Item -ItemType Directory -Force $env:OLLAMA_MODELS | Out-Null

try { Invoke-RestMethod http://127.0.0.1:11434/api/tags -TimeoutSec 2 | Out-Null }
catch {
    Write-Host "Starting Ollama..." -ForegroundColor Cyan
    Start-Process $exe -ArgumentList "serve" -WindowStyle Hidden
    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep 1
        try { Invoke-RestMethod http://127.0.0.1:11434/api/tags -TimeoutSec 2 | Out-Null; break } catch {}
    }
}

Write-Host "Downloading the coaching model $Model (once; a few GB)..." -ForegroundColor Cyan
& $exe pull $Model
if ($LASTEXITCODE -ne 0) { Write-Host "Model download failed." -ForegroundColor Red; exit 1 }
Write-Host "AI coach ready: $Model. In the app: Settings -> AI coach -> Test AI coach." -ForegroundColor Green
