# Start Farm-it on Windows. Run from the project root: .\scripts\dev.ps1
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
if (-not (Test-Path .venv)) { python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install -q -r backend\requirements.txt
if ($LASTEXITCODE -ne 0) { throw "Farm-it dependency installation failed" }
Set-Location backend
Write-Host "Starting Farm-it (localhost by default; authentication required)" -ForegroundColor Green
& ..\.venv\Scripts\python.exe run.py

