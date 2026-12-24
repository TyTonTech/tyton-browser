<#
.SYNOPSIS
    Compares the memory and CPU that TyTon Browser and Chrome need for the same pages.

.DESCRIPTION
    Starts each browser with a throwaway data folder, as installed: no extensions, default
    settings, TyTon Browser with its built-in ad blocker. Opens an empty page, then a set of
    websites in tabs, and measures only the processes it started, so browsers that are already
    open don't count. The browsers take turns, and the median of the rounds is reported.

    Memory is the private working set (the "Memory" column in Task Manager). CPU time is what
    all of the browser's processes used from the start until the measurement.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\benchmark.ps1
#>
param(
    [string]$Exe = (Join-Path $PSScriptRoot '..\target\release\tyton-browser.exe'),
    [string]$Chrome = "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    [string[]]$Pages = @('https://www.youtube.com/watch?v=aqz-KE-bpKQ', 'https://www.cnn.com/',
        'https://weather.com/', 'https://www.theverge.com/', 'https://en.wikipedia.org/wiki/Web_browser'),
    [int]$Rounds = 3,
    [int]$Seconds = 30
)

$ErrorActionPreference = 'Stop'
$data = Join-Path $env:TEMP ('pb-benchmark-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $data | Out-Null

function Get-Tree([int]$Root) {
    $all = @(Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, CreationDate)
    $found = @($all | Where-Object ProcessId -eq $Root)
    for ($i = 0; $i -lt $found.Count; $i++) {
        $parent = $found[$i]
        # Windows reuses numbers: a real child is younger than its parent.
        $found += @($all | Where-Object { $_.ParentProcessId -eq $parent.ProcessId -and $_.ProcessId -ne $parent.ProcessId -and $_.CreationDate -ge $parent.CreationDate })
    }
    $found.ProcessId
}

function Measure-Run([string]$Browser, [string[]]$Urls, [int]$Wait) {
    if ($Browser -eq 'TyTon Browser') {
        $env:TYTON_BROWSER_DATA = Join-Path $data 'tyton'
        $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = $engine -join ' '
        try { $app = Start-Process $Exe $Urls -PassThru }
        finally { Remove-Item Env:TYTON_BROWSER_DATA, Env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS }
    } else {
        $app = Start-Process $Chrome (@("--user-data-dir=`"$data\chrome`"", '--no-first-run', '--no-default-browser-check', '--window-size=1296,840') + $engine + $Urls) -PassThru
    }
    try {
        Start-Sleep -Seconds $Wait
        $ids = @(Get-Tree $app.Id)
        $cpu = (Get-Process -Id $ids -ErrorAction SilentlyContinue | ForEach-Object { $_.TotalProcessorTime.TotalSeconds } | Measure-Object -Sum).Sum
        $memory = (Get-CimInstance Win32_PerfRawData_PerfProc_Process | Where-Object { $ids -contains $_.IDProcess } | Measure-Object WorkingSetPrivate -Sum).Sum
        [pscustomobject]@{ Browser = $Browser; Pages = $Urls.Count; Empty = $Urls[0] -eq 'about:blank'; MemoryMB = [math]::Round($memory / 1MB); CpuSeconds = [math]::Round($cpu, 1); Processes = $ids.Count }
    } finally {
        $app.Refresh()
        [void]$app.CloseMainWindow()
        if (-not $app.WaitForExit(8000)) { Stop-Process -Id $app.Id -Force }
        Start-Sleep -Seconds 2
    }
}

function Get-Median($Values) { $sorted = @($Values | Sort-Object); $sorted[[math]::Floor(($sorted.Count - 1) / 2)] }

# Without the second one, only some browsers start the video by themselves.
$engine = '--mute-audio', '--autoplay-policy=no-user-gesture-required'

try {
    # Once without counting: fills the caches and fetches the ad blocker's lists.
    foreach ($browser in 'TyTon Browser', 'Chrome') { Measure-Run $browser $Pages 20 | Out-Null }
    $results = foreach ($round in 1..$Rounds) {
        $order = if ($round % 2) { 'TyTon Browser', 'Chrome' } else { 'Chrome', 'TyTon Browser' }
        foreach ($browser in $order) {
            Measure-Run $browser @('about:blank') 8
            Measure-Run $browser $Pages $Seconds
        }
    }
    'Every run:'
    $results | Format-Table -AutoSize | Out-String -Width 150
    "Median of $Rounds rounds:"
    $results | Group-Object Browser, Empty | ForEach-Object {
        [pscustomobject]@{
            Browser    = $_.Group[0].Browser
            Test       = if ($_.Group[0].Empty) { 'empty page' } else { "$($Pages.Count) websites" }
            MemoryMB   = Get-Median $_.Group.MemoryMB
            CpuSeconds = Get-Median $_.Group.CpuSeconds
            Processes  = Get-Median $_.Group.Processes
        }
    } | Sort-Object Test, Browser | Format-Table -AutoSize | Out-String -Width 150
} finally {
    Remove-Item $data -Recurse -Force -ErrorAction SilentlyContinue
}
