param([switch]$NoWindow, [switch]$DryRun, [switch]$Stop)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$appUrl = "http://127.0.0.1:8770"
$healthUrl = "$appUrl/api/health"
$openApp = Join-Path $PSScriptRoot "open_app.ps1"
$stopApp = Join-Path $PSScriptRoot "stop_app.ps1"
$profileDir = Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) "ValuationOS\desktop-profile"

function Show-Box([string]$Message, [string]$Kind) {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show($Message, "ValuationOS", "OK", $Kind) | Out-Null
}

function Finish([string]$Message, [int]$Code) {
    Write-Output $Message
    if (-not $DryRun -and -not $NoWindow) { Show-Box $Message "Information" }
    exit $Code
}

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

function Find-Browser {
    $candidates = @()
    if ($env:CHROME_EXE) { $candidates += $env:CHROME_EXE }
    $candidates += (Join-Path $env:ProgramFiles "Google\Chrome\Application\chrome.exe")
    $candidates += (Join-Path ${env:ProgramFiles(x86)} "Google\Chrome\Application\chrome.exe")
    $candidates += (Join-Path ([Environment]::GetFolderPath("LocalApplicationData")) "Google\Chrome\Application\chrome.exe")
    $candidates += (Join-Path ${env:ProgramFiles(x86)} "Microsoft\Edge\Application\msedge.exe")
    $candidates += (Join-Path $env:ProgramFiles "Microsoft\Edge\Application\msedge.exe")
    foreach ($c in $candidates) {
        if ($c -and (Test-Path $c)) { return $c }
    }
    return $null
}

if ($Stop) {
    & $stopApp -Quiet
    exit $LASTEXITCODE
}

# 1) Ensure the hidden backend is running (reuse existing open_app.ps1).
if (-not (Test-App)) {
    $ps = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    # Do not use Start-Process -Wait: Windows PowerShell 5.1 -Wait also waits for
    # descendants, which here includes the long-running uvicorn started by open_app.ps1.
    # WaitForExit on the Process object waits for open_app.ps1 itself only.
    $p = Start-Process -FilePath $ps -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
        "-File", $openApp, "-NoOpen"
    ) -WorkingDirectory $root -PassThru -WindowStyle Hidden
    $started = $p.WaitForExit(90000)
    if (-not $started) { try { $p.Kill() } catch {} }
    if (-not $started -or $p.ExitCode -ne 0 -or -not (Test-App)) {
        if ($DryRun -or $NoWindow) { Finish "ERROR: backend failed to start (see backend/server.shortcut.err.log)" 1 }
        Show-Box ("ValuationOS backend did not start." + [Environment]::NewLine + "See: backend\server.shortcut.err.log") "Error"
        exit 1
    }
}

if ($DryRun -or $NoWindow) {
    $browser = Find-Browser
    $existing = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -match '^(chrome|msedge)\.exe$' -and $_.CommandLine -match '--app=https?://127\.0\.0\.1:8770'
    })
    Write-Output ("backend=ok url=" + $appUrl)
    Write-Output ("browser=" + ($(if ($browser) { $browser } else { "NOT_FOUND" })))
    Write-Output ("profile=" + $profileDir)
    Write-Output ("existing_window=" + $existing.Count)
    Write-Output ("window_launch=" + ($(if ($NoWindow) { "skipped" } else { "dry-run" })))
    exit 0
}

# 2) Single app window: reuse an existing --app window if present.
$existing = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -match '^(chrome|msedge)\.exe$' -and $_.CommandLine -match '--app=https?://127\.0\.0\.1:8770'
})
if ($existing.Count -gt 0) {
    try { (New-Object -ComObject WScript.Shell).AppActivate("ValuationOS") | Out-Null } catch {}
    Finish "ValuationOS window already open." 0
}

$browser = Find-Browser
if (-not $browser) {
    Show-Box "No Chrome or Edge found. Install Chrome/Edge or set CHROME_EXE." "Error"
    exit 1
}
New-Item -ItemType Directory -Force -Path $profileDir | Out-Null
$browserArgs = @(
    "--app=$appUrl",
    "--user-data-dir=$profileDir",
    "--no-first-run",
    "--no-default-browser-check",
    "--window-size=1440,900"
)
Start-Process -FilePath $browser -ArgumentList $browserArgs | Out-Null
Finish "ValuationOS window opened. Closing the window keeps the scheduler/backend running; run Windows-Desktop-Stop.cmd (or desktop.ps1 -Stop) to stop the backend." 0
