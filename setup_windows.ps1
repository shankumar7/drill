# One-time setup of the Drill Evaluation desktop app on Windows.
# Right-click > "Run with PowerShell", or run:  powershell -ExecutionPolicy Bypass -File setup_windows.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$python = Get-Command python -ErrorAction SilentlyContinue
if (-not $python) { Write-Host "Python 3.11+ is required: https://www.python.org/downloads/ (tick 'Add to PATH')" -ForegroundColor Red; exit 1 }

if (-not (Test-Path "backend\venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment..." -ForegroundColor Cyan
    python -m venv backend\venv
}
$py = "backend\venv\Scripts\python.exe"
& $py -m pip install --upgrade pip

$gpu = Get-CimInstance Win32_VideoController | Where-Object { $_.Name -match "NVIDIA" } | Select-Object -First 1
if ($gpu) {
    Write-Host "NVIDIA GPU found: $($gpu.Name). Installing PyTorch with CUDA 12.8 (needed for RTX 50-series)..." -ForegroundColor Cyan
    & $py -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
} else {
    Write-Host "No NVIDIA GPU found: installing CPU PyTorch (evaluation will be slower)." -ForegroundColor Yellow
    & $py -m pip install torch torchvision
}
& $py -m pip install -r requirements.txt
if ($gpu) {
    # RTMPose runs on ONNX Runtime: swap in its GPU build, otherwise pose estimation silently
    # falls back to the CPU (about 20x slower). Use the CUDA 12 build so it shares PyTorch's
    # CUDA 12.8 / cuDNN DLLs; a second cuDNN version in the same process crashes the app.
    Write-Host "Installing ONNX Runtime for the GPU..." -ForegroundColor Cyan
    & $py -m pip uninstall -y onnxruntime
    & $py -m pip install "onnxruntime-gpu==1.29.0" --index-url https://aiinfra.pkgs.visualstudio.com/PublicPackages/_packaging/onnxruntime-cuda-12/pypi/simple/
}

& $py -c "import torch; print('GPU in use:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'none (CPU)')"
& (Join-Path $PSScriptRoot "create_shortcut.ps1")
Write-Host "Setup complete. Start the app from the Drill Evaluation shortcut on the Desktop (or start_app.ps1)" -ForegroundColor Green
