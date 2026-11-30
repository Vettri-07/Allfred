# One-time setup for ODIN. Run from PowerShell:  .\setup.ps1
# Creates a private venv inside this folder (nothing is installed system-wide) and downloads the Whisper model.
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root

if (-not (Test-Path "$root\.venv\Scripts\python.exe")) {
    Write-Host "Creating virtual environment..." -ForegroundColor Cyan
    python -m venv "$root\.venv"
}
$py = "$root\.venv\Scripts\python.exe"

Write-Host "Installing packages (PySide6, faster-whisper, sounddevice, numpy, psutil)..." -ForegroundColor Cyan
& $py -m pip install --upgrade pip
& $py -m pip install -r "$root\requirements.txt"

Write-Host "Downloading the Whisper speech model (first time only)..." -ForegroundColor Cyan
& $py "$root\tools\fetch_model.py"

Write-Host "`nSetup finished. Run:  .\run_odin_debug.bat   (with console)  or  .\run_odin.bat  (silent)" -ForegroundColor Green
