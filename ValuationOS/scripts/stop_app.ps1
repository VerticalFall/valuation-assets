param([switch]$Quiet)

$ErrorActionPreference = "Stop"
$Port = 8770
$Root = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $Root "backend\.venv\Scripts\python.exe"

function Show-Box([string]$Message, [string]$Kind) {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show($Message, "估值工坊", "OK", $Kind) | Out-Null
}

function Finish([string]$Message, [string]$Kind, [int]$Code) {
    if ($Quiet) {
        Write-Output $Message
    } else {
        Show-Box $Message $Kind
    }
    exit $Code
}

try {
    $listeners = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
    if ($listeners.Count -eq 0) {
        Finish "估值工坊未在运行（端口 $Port 没有监听）。" "Information" 0
    }

    # Identify the owner: venv python by path, or a python process whose
    # command line clearly runs this app on port 8770. Anything else is foreign.
    $owned = @()
    $foreign = @()
    foreach ($procId in ($listeners | Select-Object -ExpandProperty OwningProcess | Sort-Object -Unique)) {
        $proc = Get-Process -Id $procId -ErrorAction SilentlyContinue
        if (-not $proc) { continue }
        $exePath = $null
        try { $exePath = $proc.Path } catch { $exePath = $null }
        $cmdLine = ""
        $cim = Get-CimInstance Win32_Process -Filter "ProcessId=$procId" -ErrorAction SilentlyContinue
        if ($cim -and $cim.CommandLine) { $cmdLine = [string]$cim.CommandLine }

        $isOurs = $false
        if ($exePath -and ($exePath -ieq $VenvPython)) { $isOurs = $true }
        if ((-not $isOurs) -and ($proc.ProcessName -match '^python') -and
            ($cmdLine -match 'uvicorn') -and ($cmdLine -match 'app\.main:app') -and ($cmdLine -match '8770')) {
            $isOurs = $true
        }

        if ($isOurs) {
            $owned += $proc
        } else {
            $label = $cmdLine
            if (-not $label) { $label = $exePath }
            if (-not $label) { $label = $proc.ProcessName }
            if ($label.Length -gt 120) { $label = $label.Substring(0, 120) + "..." }
            $foreign += ("PID {0}（{1}）" -f $procId, $label)
        }
    }

    if ($foreign.Count -gt 0) {
        Finish ("端口 $Port 被其他程序占用：" + ($foreign -join "；") + "。未关闭任何进程。") "Error" 1
    }
    if ($owned.Count -eq 0) {
        Finish "无法确认端口 $Port 的监听进程属于估值工坊，未关闭任何进程。" "Error" 1
    }

    # Collect descendants (e.g. research agent CLI) so they are stopped with the app.
    $all = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
    $childrenOf = @{}
    foreach ($item in $all) {
        $parentId = [int]$item.ParentProcessId
        if (-not $childrenOf.ContainsKey($parentId)) {
            $childrenOf[$parentId] = New-Object System.Collections.ArrayList
        }
        [void]$childrenOf[$parentId].Add([int]$item.ProcessId)
    }
    $queue = New-Object System.Collections.Queue
    foreach ($proc in $owned) { $queue.Enqueue([int]$proc.Id) }
    $descendants = New-Object System.Collections.ArrayList
    while ($queue.Count -gt 0) {
        $current = $queue.Dequeue()
        if ($childrenOf.ContainsKey($current)) {
            foreach ($childId in $childrenOf[$current]) {
                if (-not $descendants.Contains($childId)) {
                    [void]$descendants.Add($childId)
                    $queue.Enqueue($childId)
                }
            }
        }
    }
    foreach ($childId in $descendants) {
        Stop-Process -Id $childId -Force -ErrorAction SilentlyContinue
    }

    $stoppedIds = @()
    foreach ($proc in $owned) {
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        $stoppedIds += [string]$proc.Id
    }

    $freed = $false
    for ($i = 0; $i -lt 50; $i++) {
        Start-Sleep -Milliseconds 200
        $still = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
        if ($still.Count -eq 0) { $freed = $true; break }
    }
    if (-not $freed) {
        Finish "端口 $Port 仍在监听，关闭未完成。" "Error" 1
    }
    Finish ("估值工坊已关闭（PID " + ($stoppedIds -join "、") + "）。") "Information" 0
} catch {
    Finish ("关闭失败：" + $_.Exception.Message) "Error" 1
}
