<#
.SYNOPSIS
    Compares load times, latency and video playback of TyTon Browser and Chrome.

.DESCRIPTION
    Each browser runs with a throwaway data folder and default settings, one at a time, taking
    turns. Everything is read from the pages through the DevTools port.

    - Load: from asking for the address until the page's load event, with an empty cache.
      Answer: until the first byte arrives. Content: until something is drawn.
      A page that isn't done after 40 seconds counts as 40 seconds.
    - Input: from a key press reaching the page until the frame that shows it is drawn.
    - Video: YouTube asked for 2160p; resolution, frames and use of the CPU and graphics card.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\benchmark-pages.ps1
#>
param(
    [string]$Exe = (Join-Path $PSScriptRoot '..\target\release\tyton-browser.exe'),
    [string]$Chrome = "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    [string[]]$Pages = @('https://www.youtube.com/', 'https://www.cnn.com/', 'https://weather.com/',
        'https://www.theverge.com/', 'https://en.wikipedia.org/wiki/Web_browser'),
    [string]$Video = 'https://www.youtube.com/watch?v=aqz-KE-bpKQ',
    [int]$Rounds = 3,
    [int]$VideoSeconds = 20,
    [int]$Port = 9235
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'devtools.ps1')
$cores = [Environment]::ProcessorCount
$data = Join-Path $env:TEMP ('pb-benchmark-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $data | Out-Null
$start = Join-Path $data 'start.html'
Set-Content $start -Encoding ASCII -Value @'
<!doctype html><title>start</title><h1 id="count">0</h1>
<script>
window.times = [];
addEventListener("keydown", (event) => {
  document.getElementById("count").textContent = times.length + 1;
  requestAnimationFrame(() => {
    const channel = new MessageChannel();
    channel.port1.onmessage = () => times.push(performance.now() - event.timeStamp);
    channel.port2.postMessage(0);
  });
});
</script>
'@
$startUrl = ([Uri]$start).AbsoluteUri

function Get-Tree([int]$Root) {
    $all = @(Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, CreationDate)
    $found = @($all | Where-Object ProcessId -eq $Root)
    for ($i = 0; $i -lt $found.Count; $i++) {
        $parent = $found[$i]
        $found += @($all | Where-Object { $_.ParentProcessId -eq $parent.ProcessId -and $_.ProcessId -ne $parent.ProcessId -and $_.CreationDate -ge $parent.CreationDate })
    }
    $found.ProcessId
}

function Get-Cpu($Ids) {
    $times = @{}
    Get-Process -Id $Ids -ErrorAction SilentlyContinue | ForEach-Object { $times[$_.Id] = $_.TotalProcessorTime.TotalSeconds }
    $times
}
function Get-Median($Values) { $sorted = @($Values | Where-Object { $null -ne $_ } | Sort-Object); if ($sorted) { $sorted[[math]::Floor(($sorted.Count - 1) / 2)] } }

function Measure-Page([string]$Url) {
    Invoke-Cdp $page.webSocketDebuggerUrl 'Network.clearBrowserCache' | Out-Null
    $from = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    Invoke-Cdp $page.webSocketDebuggerUrl 'Page.navigate' @{ url = $Url } | Out-Null
    $deadline = (Get-Date).AddSeconds(40)
    $times = $null
    while ((Get-Date) -lt $deadline -and -not ($times -and $times.load)) {
        Start-Sleep -Milliseconds 300
        try {
            $times = Invoke-Js $page "(() => {
                const entry = performance.getEntriesByType('navigation')[0];
                if (!entry || location.protocol !== 'https:' || performance.timeOrigin < $from - 50) return null;
                const paint = performance.getEntriesByName('first-contentful-paint')[0];
                const since = (time) => time ? Math.round(performance.timeOrigin + time - $from) : null;
                return { answer: since(entry.responseStart), content: since(paint && paint.startTime), load: since(entry.loadEventEnd) };
            })()"
        } catch { }
    }
    $times
}

function Measure-Browser([string]$Browser, [int]$Round) {
    $engine = "--remote-debugging-port=$Port --mute-audio --autoplay-policy=no-user-gesture-required --disable-backgrounding-occluded-windows"
    if ($Browser -eq 'TyTon Browser') {
        $env:TYTON_BROWSER_DATA = Join-Path $data 'tyton'
        $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = $engine
        try { $app = Start-Process $Exe $startUrl -PassThru }
        finally { Remove-Item Env:TYTON_BROWSER_DATA, Env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS }
    } else {
        $app = Start-Process $Chrome "--user-data-dir=`"$data\chrome`" --no-first-run --no-default-browser-check --window-size=1296,840 $engine $startUrl" -PassThru
    }
    try {
        $script:page = Wait-For { Get-Targets $false | Where-Object url -eq $startUrl | Select-Object -First 1 } 30 'the first page'
        Start-Sleep -Seconds 3
        foreach ($i in 1..20) {
            foreach ($type in 'keyDown', 'keyUp') { Invoke-Cdp $page.webSocketDebuggerUrl 'Input.dispatchKeyEvent' @{ type = $type; key = 'a'; code = 'KeyA' } | Out-Null }
            Start-Sleep -Milliseconds (Get-Random -Minimum 20 -Maximum 60)
        }
        $input = @((Invoke-Js $page 'JSON.stringify(times)') | ConvertFrom-Json | ForEach-Object { $_ })
        [pscustomobject]@{ Round = $Round; Browser = $Browser; Test = 'input'; Input = [math]::Round((Get-Median $input), 1) }

        foreach ($url in $Pages) {
            $times = Measure-Page $url
            [pscustomobject]@{ Round = $Round; Browser = $Browser; Test = ([Uri]$url).Host; Answer = $times.answer; Content = $times.content; Load = if ($times.load) { $times.load } else { 40000 } }
        }

        Invoke-Cdp $page.webSocketDebuggerUrl 'Page.navigate' @{ url = $Video } | Out-Null
        # Ads count as another video, so wait until they are over.
        $probe = "(() => {
            const player = document.getElementById('movie_player');
            const video = player && player.querySelector('video');
            if (!video || player.classList.contains('ad-showing') || video.paused || video.currentTime < 1) return null;
            player.setPlaybackQualityRange && player.setPlaybackQualityRange('hd2160', 'hd2160');
            const quality = video.getVideoPlaybackQuality();
            return { height: video.videoHeight, width: video.videoWidth, dropped: quality.droppedVideoFrames, total: quality.totalVideoFrames, time: video.currentTime, at: performance.now(),
                waits: window.waits ??= (video.addEventListener('waiting', () => window.waitCount = (window.waitCount || 0) + 1), true), stalls: window.waitCount || 0 };
        })()"
        Wait-For { Invoke-Js $page $probe } 90 'the video' | Out-Null
        Start-Sleep -Seconds 8
        $ids = @(Get-Tree $app.Id)
        $first = Wait-For { Invoke-Js $page $probe } 60 'the video'
        $cpu = Get-Cpu $ids
        $clock = [Diagnostics.Stopwatch]::StartNew()
        $gpu = @{ '3D' = 0.0; Decode = 0.0 }
        $sets = @(Get-Counter '\GPU Engine(*)\Utilization Percentage' -SampleInterval 1 -MaxSamples $VideoSeconds -ErrorAction SilentlyContinue)
        foreach ($sample in $sets.CounterSamples) {
            if ($sample.InstanceName -match 'pid_(\d+)_.*engtype_(.+)$' -and $ids -contains [int]$Matches[1]) {
                if ($Matches[2] -eq '3d') { $gpu['3D'] += $sample.CookedValue } elseif ($Matches[2] -match '^video ?(decode|codec)') { $gpu.Decode += $sample.CookedValue }
            }
        }
        # Processes that ended meanwhile can't be read any more, so they are left out.
        $after = Get-Cpu $ids
        $cpu = ($after.Keys | ForEach-Object { $after[$_] - $cpu[$_] } | Measure-Object -Sum).Sum
        $elapsed = $clock.Elapsed.TotalSeconds
        $last = Wait-For { Invoke-Js $page $probe } 30 'the video'
        $memory = (Get-CimInstance Win32_PerfRawData_PerfProc_Process | Where-Object { $ids -contains $_.IDProcess } | Measure-Object WorkingSetPrivate -Sum).Sum
        [pscustomobject]@{
            Round = $Round; Browser = $Browser; Test = 'video'; Resolution = "$($last.width)x$($last.height)"
            Fps = [math]::Round(($last.total - $first.total - $last.dropped + $first.dropped) / (($last.at - $first.at) / 1000), 1)
            Dropped = $last.dropped - $first.dropped; Frames = $last.total - $first.total; Stalls = $last.stalls - $first.stalls
            CpuPct = [math]::Round(100 * $cpu / $elapsed / $cores, 2); Gpu3D = [math]::Round($gpu['3D'] / $sets.Count, 1); GpuDecode = [math]::Round($gpu.Decode / $sets.Count, 1)
            MemoryMB = [math]::Round($memory / 1MB)
        }
    } finally {
        $app.Refresh()
        [void]$app.CloseMainWindow()
        if (-not $app.WaitForExit(8000)) { Stop-Process -Id $app.Id -Force }
        Start-Sleep -Seconds 2
    }
}

try {
    $results = foreach ($round in 0..$Rounds) {
        $order = if ($round % 2) { 'TyTon Browser', 'Chrome' } else { 'Chrome', 'TyTon Browser' }
        foreach ($browser in $order) {
            # Round 0 only gets first-time work, such as fetching the ad blocker's lists, out of the way.
            $rows = @(try { Measure-Browser $browser $round } catch { Write-Warning "${browser}, round ${round}: $_" })
            if ($round) { $rows }
        }
    }
    foreach ($test in $results | Group-Object Test) {
        "== $($test.Name) =="
        $names = $test.Group[0].PSObject.Properties.Name | Where-Object { $_ -ne 'Test' }
        $test.Group | Sort-Object Browser, Round | Format-Table $names -AutoSize | Out-String -Width 180
        $test.Group | Group-Object Browser | ForEach-Object {
            $rows = $_.Group
            $line = foreach ($name in $names | Where-Object { $_ -notin 'Round', 'Browser' }) { "$name $(Get-Median $rows.$name)" }
            "median  $($_.Name): $($line -join ', ')"
        }
        ''
    }
} finally {
    Remove-Item $data -Recurse -Force -ErrorAction SilentlyContinue
}
