# Start Bambu Farm on Windows. Run from the project root: .\scripts\dev.ps1
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
if (-not (Test-Path .venv)) { python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install -q -r backend\requirements.txt
Set-Location backend
Write-Host "Bambu Farm: http://localhost:8080" -ForegroundColor Green
& ..\.venv\Scripts\python.exe run.py
