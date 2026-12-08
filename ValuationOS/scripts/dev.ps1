$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

Start-Process -WindowStyle Minimized -FilePath "cmd.exe" -ArgumentList "/c","cd /d `"$root\backend`" && python -m uvicorn app.main:app --host 127.0.0.1 --port 8770 --reload"
Start-Process -WindowStyle Minimized -FilePath "cmd.exe" -ArgumentList "/c","cd /d `"$root\frontend`" && npm run dev"
Start-Sleep -Seconds 3
Start-Process "http://localhost:5173"
Write-Host "估值工坊开发环境: http://localhost:5173  (API http://127.0.0.1:8770)"
