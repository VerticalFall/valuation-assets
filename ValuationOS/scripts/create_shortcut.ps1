$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")
$name = (-join ([char[]](0x4F30, 0x503C, 0x5DE5, 0x574A))) + ".lnk"
$lnkPath = Join-Path $desktop $name

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnkPath)
$sc.TargetPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$sc.Arguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $root "scripts\open_app.ps1") + '"'
$sc.WorkingDirectory = $root
$chrome = $env:CHROME_EXE
if (-not $chrome -or -not (Test-Path $chrome)) {
    $chrome = Join-Path $env:SystemRoot "System32\SHELL32.dll"
}
$sc.IconLocation = "$chrome,0"
$sc.Description = "Open ValuationOS (auto-start backend + browser)"
$sc.Save()

$check = $ws.CreateShortcut($lnkPath)
Write-Output "LNK=$lnkPath"
Write-Output "TARGET=$($check.TargetPath)"
Write-Output "ARGS=$($check.Arguments)"
Write-Output "ICON=$($check.IconLocation)"
Write-Output "EXISTS=$(Test-Path $lnkPath)"
