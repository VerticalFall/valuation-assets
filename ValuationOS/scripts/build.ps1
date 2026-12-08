$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location (Join-Path $root "frontend")
npm run build
Pop-Location
Write-Host "前端已构建: frontend\dist"
