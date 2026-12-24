<#
  Compares the memory, CPU and GPU that TyTon Browser and Google Chrome use right now.

  Memory is the private working set (the "Memory" column in Task Manager), which does not
  double-count memory that processes share. CPU and GPU are averaged over the sample window.

  Usage (from the project folder):
    powershell -ExecutionPolicy Bypass -File tools\measure.ps1 -Seconds 30
#>
param([int]$Seconds = 30)

$ErrorActionPreference = 'Stop'
$cores = (Get-CimInstance Win32_ComputerSystem).NumberOfLogicalProcessors

function Get-Kind($p) {
    $cl = [string]$p.CommandLine
    if ($p.Name -eq 'tyton-browser.exe') { return 'app window (Rust)' }
    if ($cl -match '--type=renderer') {
        if ($cl -match '--extension-process') { return 'extension' }
        return 'page'
    }
    if ($cl -match '--type=gpu-process') { return 'gpu' }
    if ($cl -match '--type=utility') {
        if ($cl -match 'network\.mojom') { return 'network' }
        if ($cl -match 'audio\.mojom') { return 'audio' }
        if ($cl -match 'storage\.mojom') { return 'storage' }
        return 'utility (other)'
    }
    if ($cl -match '--type=crashpad-handler') { return 'crash reporter' }
    if ($cl -match '--type=') { return 'other' }
    return 'browser core'
}

# TyTon Browser = the app plus every process it started (WebView2), recursively.
# Google Chrome = every chrome.exe process.
function Get-Groups {
    $procs = @(Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, CommandLine)
    $children = @{}
    foreach ($p in $procs) {
        $parent = [int]$p.ParentProcessId
        if (-not $children.ContainsKey($parent)) { $children[$parent] = New-Object System.Collections.ArrayList }
        [void]$children[$parent].Add($p)
    }
    $ours = New-Object System.Collections.ArrayList
    $seen = @{}
    $queue = New-Object System.Collections.Queue
    foreach ($p in $procs) { if ($p.Name -eq 'tyton-browser.exe') { $queue.Enqueue($p) } }
    while ($queue.Count -gt 0) {
        $p = $queue.Dequeue()
        $id = [int]$p.ProcessId
        if ($seen.ContainsKey($id)) { continue }
        $seen[$id] = $true
        [void]$ours.Add($p)
        if ($children.ContainsKey($id)) { foreach ($c in $children[$id]) { $queue.Enqueue($c) } }
    }
    $chrome = @($procs | Where-Object { $_.Name -eq 'chrome.exe' })
    return @{ 'TyTon Browser' = @($ours); 'Google Chrome' = $chrome }
}

$groups = Get-Groups
$names = @('TyTon Browser', 'Google Chrome')
$groupOf = @{}
$cpuStart = @{}
foreach ($name in $names) {
    foreach ($p in $groups[$name]) {
        $id = [int]$p.ProcessId
        $groupOf[$id] = $name
        $gp = Get-Process -Id $id -ErrorAction SilentlyContinue
        if ($gp) { $cpuStart[$id] = $gp.TotalProcessorTime.TotalSeconds }
    }
}

# Sample GPU engines once a second for the whole window (this also sets its length).
$start = Get-Date
$gpuTotals = @{}
$gpuByProcess = @{}
$samples = 0
$sets = @(Get-Counter '\GPU Engine(*)\Utilization Percentage' -SampleInterval 1 -MaxSamples $Seconds -ErrorAction SilentlyContinue)
if ($sets.Count -eq 0) { Write-Warning 'GPU counters unavailable; reporting CPU and memory only.' }
foreach ($set in $sets) {
    $samples++
    foreach ($s in $set.CounterSamples) {
        if ($s.InstanceName -match 'pid_(\d+)_.*engtype_(.+)$') {
            $id = [int]$Matches[1]
            $engine = $Matches[2]
            # Drivers name the video decoder differently, e.g. 'VideoDecode' or 'video codec engine'.
            if ($engine -match '^video ?(decode|codec)') { $engine = 'VideoDecode' }
            if ($groupOf.ContainsKey($id)) {
                $key = "$($groupOf[$id])|$engine"
                $gpuTotals[$key] = [double]$gpuTotals[$key] + $s.CookedValue
                $pkey = "$id|$engine"
                $gpuByProcess[$pkey] = [double]$gpuByProcess[$pkey] + $s.CookedValue
            }
        }
    }
}
$remaining = $Seconds - ((Get-Date) - $start).TotalSeconds
if ($remaining -gt 0) { Start-Sleep -Seconds ([math]::Ceiling($remaining)) }
$elapsed = ((Get-Date) - $start).TotalSeconds
if ($samples -eq 0) { $samples = 1 }

$privateBytes = @{}
foreach ($r in Get-CimInstance Win32_PerfRawData_PerfProc_Process) { $privateBytes[[int]$r.IDProcess] = [double]$r.WorkingSetPrivate }

$rows = foreach ($name in $names) {
    foreach ($p in $groups[$name]) {
        $id = [int]$p.ProcessId
        $gp = Get-Process -Id $id -ErrorAction SilentlyContinue
        if (-not $gp -or -not $cpuStart.ContainsKey($id)) { continue }
        [pscustomobject]@{
            Browser   = $name
            Kind      = Get-Kind $p
            Id        = $id
            MemoryMB  = [math]::Round($privateBytes[$id] / 1MB, 1)
            CpuPct    = [math]::Round(100 * ($gp.TotalProcessorTime.TotalSeconds - $cpuStart[$id]) / ($elapsed * $cores), 2)
            Gpu3D     = [math]::Round([double]$gpuByProcess["$id|3D"] / $samples, 1)
            GpuDecode = [math]::Round([double]$gpuByProcess["$id|VideoDecode"] / $samples, 1)
        }
    }
}

"Sampled for $([math]::Round($elapsed)) s on $cores logical CPUs. CPU % is a share of the whole CPU."
""
"== Totals =="
$totals = foreach ($name in $names) {
    $r = @($rows | Where-Object { $_.Browser -eq $name })
    $pages = @($r | Where-Object { $_.Kind -eq 'page' })
    $busiest = $pages | Sort-Object CpuPct -Descending | Select-Object -First 1
    [pscustomobject]@{
        Browser        = $name
        Processes      = $r.Count
        PageProcesses  = $pages.Count
        Extensions     = @($r | Where-Object { $_.Kind -eq 'extension' }).Count
        MemoryMB       = [math]::Round(($r | Measure-Object MemoryMB -Sum).Sum)
        CpuPct         = [math]::Round(($r | Measure-Object CpuPct -Sum).Sum, 2)
        Gpu3DPct       = [math]::Round([double]$gpuTotals["$name|3D"] / $samples, 1)
        GpuDecodePct   = [math]::Round([double]$gpuTotals["$name|VideoDecode"] / $samples, 1)
        VideoTabMB     = if ($busiest) { $busiest.MemoryMB } else { 0 }
        VideoTabCpuPct = if ($busiest) { $busiest.CpuPct } else { 0 }
    }
}
$totals | Format-List | Out-String -Width 200
""
"== Video only: browser core + gpu + network + audio + the busiest page (no other tabs or extensions) =="
$videoOnly = foreach ($name in $names) {
    $r = @($rows | Where-Object { $_.Browser -eq $name })
    $busiest = @($r | Where-Object { $_.Kind -eq 'page' } | Sort-Object CpuPct -Descending | Select-Object -First 1)
    $core = @($r | Where-Object { $_.Kind -in @('app window (Rust)', 'browser core', 'gpu', 'network', 'audio') }) + $busiest
    [pscustomobject]@{
        Browser  = $name
        MemoryMB = [math]::Round(($core | Measure-Object MemoryMB -Sum).Sum)
        CpuPct   = [math]::Round(($core | Measure-Object CpuPct -Sum).Sum, 2)
    }
}
$videoOnly | Format-Table -AutoSize | Out-String -Width 200
""
"== By process type =="
$rows | Group-Object Browser, Kind | ForEach-Object {
    [pscustomobject]@{
        Browser  = $_.Group[0].Browser
        Kind     = $_.Group[0].Kind
        Count    = $_.Count
        MemoryMB = [math]::Round(($_.Group | Measure-Object MemoryMB -Sum).Sum, 1)
        CpuPct   = [math]::Round(($_.Group | Measure-Object CpuPct -Sum).Sum, 2)
    }
} | Sort-Object Browser, MemoryMB -Descending | Format-Table -AutoSize | Out-String -Width 200
