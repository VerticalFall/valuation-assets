param([switch]$NoOpen)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root "backend"
$python = Join-Path $backend ".venv\Scripts\python.exe"
$healthUrl = "http://127.0.0.1:8770/api/health"
$appUrl = "http://127.0.0.1:8770"
$logOut = Join-Path $backend "server.shortcut.out.log"
$logErr = Join-Path $backend "server.shortcut.err.log"

function Test-App {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri $healthUrl -TimeoutSec 2
        if ($r.StatusCode -ne 200) { return $false }
        $j = $r.Content | ConvertFrom-Json
        return ($j.status -eq "ok")
    } catch {
        return $false
    }
}

if (-not (Test-App)) {
    if (-not (Test-Path (Join-Path $root "frontend\dist\index.html"))) {
        $nodeDir = "C:\Users\Administrator\tools\node-v24.23.0-win-x64"
        if (Test-Path $nodeDir) { $env:Path = "$nodeDir;$env:Path" }
        Push-Location (Join-Path $root "frontend")
        try { & npm.cmd run build | Out-Null } finally { Pop-Location }
    }

    Start-Process -FilePath $python `
        -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8770") `
        -WorkingDirectory $backend -WindowStyle Hidden `
        -RedirectStandardOutput $logOut -RedirectStandardError $logErr

    $ok = $false
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Seconds 1
        if (Test-App) { $ok = $true; break }
    }
    if (-not $ok) {
        Add-Type -AssemblyName PresentationFramework
        [System.Windows.MessageBox]::Show(
            "ValuationOS backend did not start." + [Environment]::NewLine + "See: " + $logErr,
            "ValuationOS", "OK", "Error") | Out-Null
        exit 1
    }
}

if (-not $NoOpen) { Start-Process $appUrl }
