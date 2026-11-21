# Start the Drill Evaluation desktop app.
Set-Location $PSScriptRoot
if (-not (Test-Path "backend\venv\Scripts\pythonw.exe")) { Write-Host "Run setup_windows.ps1 first." -ForegroundColor Red; exit 1 }
Start-Process -FilePath "backend\venv\Scripts\pythonw.exe" -ArgumentList "-m", "desktop" -WorkingDirectory $PSScriptRoot
