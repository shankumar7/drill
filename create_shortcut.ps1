# Put a "Drill Evaluation" shortcut on the Desktop (and in the Start menu) that starts the app.
# Run once after setup_windows.ps1:  powershell -ExecutionPolicy Bypass -File create_shortcut.ps1
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$pythonw = Join-Path $root "backend\venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) { Write-Host "Run setup_windows.ps1 first." -ForegroundColor Red; exit 1 }
$icon = Join-Path $root "desktop\assets\app.ico"

$shell = New-Object -ComObject WScript.Shell
$places = @(
    [Environment]::GetFolderPath("Desktop"),
    (Join-Path ([Environment]::GetFolderPath("Programs")) "")
)
foreach ($folder in $places) {
    $link = $shell.CreateShortcut((Join-Path $folder "Drill Evaluation.lnk"))
    $link.TargetPath = $pythonw
    $link.Arguments = "-m desktop"
    $link.WorkingDirectory = $root
    $link.IconLocation = "$icon,0"
    $link.Description = "SDD-MDAS Military Drill Evaluation (Simulation Development Division, MCEME)"
    $link.WindowStyle = 1
    $link.Save()
    Write-Host "Shortcut created: $(Join-Path $folder 'Drill Evaluation.lnk')" -ForegroundColor Green
}
