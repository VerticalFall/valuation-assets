$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

if (-not (Test-Path (Join-Path $root "frontend\dist\index.html"))) {
  Push-Location (Join-Path $root "frontend")
  npm run build
  Pop-Location
}

Start-Process "http://127.0.0.1:8770"
Push-Location (Join-Path $root "backend")
python -m uvicorn app.main:app --host 127.0.0.1 --port 8770
Pop-Location
