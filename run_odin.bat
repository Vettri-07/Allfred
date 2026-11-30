@echo off
rem Silent launch (no console window)
cd /d "%~dp0"
start "" ".venv\Scripts\pythonw.exe" "run_odin.pyw"
