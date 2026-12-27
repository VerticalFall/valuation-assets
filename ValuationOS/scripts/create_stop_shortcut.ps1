$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$desktop = [Environment]::GetFolderPath("Desktop")
$name = (-join ([char[]](0x5173, 0x95ED, 0x4F30, 0x503C, 0x5DE5, 0x574A))) + ".lnk"
$lnkPath = Join-Path $desktop $name
$icon = Join-Path $root "scripts\assets\stop.ico"

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnkPath)
$sc.TargetPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$sc.Arguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $root "scripts\stop_app.ps1") + '"'
$sc.WorkingDirectory = $root
if (Test-Path $icon) {
    $sc.IconLocation = "$icon,0"
} else {
    $sc.IconLocation = (Join-Path $env:SystemRoot "System32\SHELL32.dll") + ",0"
}
$sc.Description = "Stop ValuationOS backend (port 8770)"
$sc.Save()

$check = $ws.CreateShortcut($lnkPath)
Write-Output "LNK=$lnkPath"
Write-Output "TARGET=$($check.TargetPath)"
Write-Output "ARGS=$($check.Arguments)"
Write-Output "ICON=$($check.IconLocation)"
Write-Output "EXISTS=$(Test-Path $lnkPath)"
