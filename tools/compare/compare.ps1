<#
.SYNOPSIS
    Compares the new TyTon Browser (Firefox's engine) with today's (Microsoft's Chromium engine) and Chrome.

.DESCRIPTION
    One browser at a time, with a throwaway data folder. The test window stays on top, because
    Windows and the browsers do less work for a covered window. The script measures and closes
    only what it started.

    new      the new TyTon Browser, copied from its build
    tyton    the installed TyTon Browser, copied
    chrome   the installed Chrome

    Round 0 is a rehearsal. It gets first-time work out of the way, such as fetching the ad
    blocker's lists, and checks a live Twitch stream. Its numbers don't count.
    Run it with powershell -Mta.

.EXAMPLE
    compare.ps1 -Setup -Exe C:\path\to\tyton-browser.exe -New C:\path\to\dist\tyton
    compare.ps1 -Browser new -Round 0
    compare.ps1 -Browser tyton -Round 1
    compare.ps1 -Report
    compare.ps1 -CleanUp
#>
param(
    [ValidateSet('new', 'tyton', 'chrome')][string]$Browser = 'new',
    [int]$Round = -1,
    [switch]$Setup,
    [switch]$Report,
    [switch]$CleanUp,
    [string]$Exe = '',
    [string]$New = '',
    [string]$Chrome = "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    [string[]]$Sites = @('https://www.youtube.com/watch?v=aqz-KE-bpKQ', 'https://www.cnn.com/',
        'https://weather.com/', 'https://www.theverge.com/', 'https://en.wikipedia.org/wiki/Web_browser'),
    [string[]]$Loads = @('https://www.youtube.com/', 'https://www.cnn.com/', 'https://weather.com/',
        'https://www.theverge.com/', 'https://en.wikipedia.org/wiki/Web_browser'),
    [string]$VideoId = 'aqz-KE-bpKQ',
    # The sample starts about 13 seconds after this moment in the video.
    [int]$StartAt = 60,
    [int]$Seconds = 30,
    [int]$PageWidth = 1280,
    [int]$PageHeight = 720,
    [int]$Left = 60,
    [int]$Top = 40,
    [int]$Port = 9238
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
. (Join-Path $PSScriptRoot 'devtools.ps1')

$gecko = $Browser -eq 'new'
$cores = [Environment]::ProcessorCount
$heights = [ordered]@{ hd2160 = 2160; hd1080 = 1080 }
$data = Join-Path $PSScriptRoot 'data'
$results = Join-Path $PSScriptRoot 'results'
$folder = Join-Path $data $Browser
$program = switch ($Browser) { 'new' { Join-Path $folder 'tyton.exe' } 'tyton' { Join-Path $folder 'tyton-browser.exe' } 'chrome' { $Chrome } }
$userData = Join-Path $data "$Browser-data"
$startPage = Join-Path $data 'start.html'
$app = $null; $window = [IntPtr]::Zero; $startedAt = 0; $version = ''
$page = $null; $client = $null; $wire = $null; $wireId = 0

Add-Type -TypeDefinition @'
using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

// A web page on this PC that says when it has loaded.
public static class StartPage {
    const string Page = "<!doctype html><link rel=icon href='data:,'><title>start</title><h1>Test</h1>"
        + "<script>addEventListener('load', () => fetch('/loaded?' + Date.now()));</script>";
    static TcpListener listener;
    public static long LoadedAt;

    public static string Open() {
        listener = new TcpListener(IPAddress.Loopback, 0);
        listener.Start();
        Run(() => { while (true) { TcpClient client = listener.AcceptTcpClient(); Run(() => Answer(client)); } });
        return "http://127.0.0.1:" + ((IPEndPoint)listener.LocalEndpoint).Port + "/start.html";
    }

    static void Run(ThreadStart work) {
        Thread thread = new Thread(work);
        thread.IsBackground = true;
        thread.Start();
    }

    static void Answer(TcpClient client) {
        try {
            StreamReader reader = new StreamReader(client.GetStream(), Encoding.ASCII);
            string request = reader.ReadLine() ?? "";
            while (!string.IsNullOrEmpty(reader.ReadLine())) { }
            if (request.StartsWith("GET /loaded?")) LoadedAt = long.Parse(request.Split(' ')[1].Split('?')[1]);
            string body = request.StartsWith("GET /start.html") ? Page : "";
            byte[] answer = Encoding.ASCII.GetBytes("HTTP/1.1 200 OK\r\nContent-Type: text/html\r\nCache-Control: no-store\r\nContent-Length: "
                + body.Length + "\r\nConnection: close\r\n\r\n" + body);
            client.GetStream().Write(answer, 0, answer.Length);
        } catch (Exception) { // a connection that the browser opened to be quick, but didn't need
        } finally { client.Close(); }
    }
}

// Works in real pixels, whatever the display scaling.
public static class TestWindow {
    [StructLayout(LayoutKind.Sequential)] struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct POINT { public int X, Y; }
    [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window, out RECT rect);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr window, int command);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr window, IntPtr after, int x, int y, int width, int height, uint flags);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(POINT point);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr window, uint which);

    [DllImport("kernel32.dll")] static extern uint SetThreadExecutionState(uint flags);

    static readonly IntPtr PerMonitor = new IntPtr(-4);

    // With the screen off, Windows reports every window as covered and the browsers stop drawing.
    public static void KeepScreenOn(bool on) {
        SetThreadExecutionState(on ? 0x80000003u : 0x80000000u); // continuous, system and display required
    }

    public static int[] Size(IntPtr window) {
        IntPtr before = SetThreadDpiAwarenessContext(PerMonitor);
        try {
            RECT r;
            GetWindowRect(window, out r);
            return new int[] { r.Right - r.Left, r.Bottom - r.Top };
        } finally { SetThreadDpiAwarenessContext(before); }
    }

    // On top of all other windows, without taking the keyboard.
    public static bool Place(IntPtr window, int x, int y, int width, int height) {
        IntPtr before = SetThreadDpiAwarenessContext(PerMonitor);
        try {
            ShowWindow(window, 4);
            return SetWindowPos(window, new IntPtr(-1), x, y, width, height, 0x0010 | 0x0040);
        } finally { SetThreadDpiAwarenessContext(before); }
    }

    // How many of 81 points spread over the window show something else.
    public static int Covered(IntPtr window) {
        IntPtr before = SetThreadDpiAwarenessContext(PerMonitor);
        try {
            RECT r;
            GetWindowRect(window, out r);
            int covered = 0;
            for (int i = 1; i <= 9; i++) {
                for (int j = 1; j <= 9; j++) {
                    POINT p;
                    p.X = r.Left + (r.Right - r.Left) * i / 10;
                    p.Y = r.Top + (r.Bottom - r.Top) * j / 10;
                    if (GetAncestor(WindowFromPoint(p), 2) != window) covered++;
                }
            }
            return covered;
        } finally { SetThreadDpiAwarenessContext(before); }
    }
}
'@

# ---- What the pages are asked ----

# What the YouTube player is doing. Also counts interruptions from the first call on.
$look = @'
(() => {
  const player = document.getElementById('movie_player');
  const video = player && player.querySelector('video');
  if (!video || !player.getPlayerState) return { playing: false, title: document.title, address: location.href };
  if (!window.__seen) {
    const seen = window.__seen = { waits: 0, ads: 0, hides: 0 };
    video.addEventListener('waiting', () => { seen.waits += 1; });
    document.addEventListener('visibilitychange', () => { if (document.hidden) seen.hides += 1; });
    new MutationObserver(() => { if (player.classList.contains('ad-showing')) seen.ads += 1; })
      .observe(player, { attributes: true, attributeFilter: ['class'] });
  }
  const ad = player.classList.contains('ad-showing');
  const frames = video.getVideoPlaybackQuality();
  let codecs = '';
  try { codecs = String(player.getStatsForNerds().codecs || ''); } catch (error) { codecs = 'unknown'; }
  return {
    playing: !ad && !video.paused && video.readyState >= 3 && video.currentTime > 1,
    ad, title: document.title, time: video.currentTime, at: performance.now(),
    width: video.videoWidth, height: video.videoHeight, player: video.clientWidth + 'x' + video.clientHeight,
    frames: frames.totalVideoFrames, dropped: frames.droppedVideoFrames, codecs,
    hidden: document.hidden, waits: window.__seen.waits, ads: window.__seen.ads, hides: window.__seen.hides,
  };
})()
'@

$choose = @'
(() => {
  const player = document.getElementById('movie_player');
  player.setPlaybackQualityRange('QUALITY', 'QUALITY');
  player.seekTo(MOMENT, true);
  player.playVideo();
  return true;
})()
'@

$channels = @'
(() => [...new Set([...document.querySelectorAll('a[data-a-target="preview-card-image-link"], article a[href^="/"]')]
  .map((link) => link.href).filter((href) => /^https:\/\/www\.twitch\.tv\/[a-z0-9_]+$/i.test(href)))])()
'@

$lookTwitch = @'
(() => {
  const video = [...document.querySelectorAll('video')].sort((a, b) => b.clientWidth - a.clientWidth)[0];
  if (!video) return { playing: false };
  const frames = video.getVideoPlaybackQuality();
  return {
    playing: !video.paused && video.readyState >= 3 && video.videoWidth > 0 && video.currentTime > 1,
    width: video.videoWidth, height: video.videoHeight, time: video.currentTime, at: performance.now(),
    frames: frames.totalVideoFrames, dropped: frames.droppedVideoFrames,
  };
})()
'@

# For the new TyTon: runs an expression in the page and returns its value as JSON.
$askPage = @'
const { tyton } = Services.wm.getMostRecentWindow("navigator:browser");
const [expression] = arguments;
return new Promise((resolve, reject) => {
  const { messageManager } = tyton.tabs.active.page;
  const id = "tyton-test:" + Math.random();
  const listener = ({ data }) => {
    messageManager.removeMessageListener(id, listener);
    data.error ? reject(new Error(data.error)) : resolve(data.value);
  };
  messageManager.addMessageListener(id, listener);
  const inPage = `(async () => JSON.stringify(await (${expression})) ?? null)()`;
  const code = `(async () => {
    try {
      const value = await Cu.evalInSandbox(${JSON.stringify(inPage)}, Cu.Sandbox(content, { sandboxPrototype: content, wantXrays: false }));
      sendAsyncMessage(${JSON.stringify(id)}, { value });
    } catch (error) {
      sendAsyncMessage(${JSON.stringify(id)}, { error: String(error) });
    }
  })()`;
  messageManager.loadFrameScript("data:text/javascript;charset=utf-8," + encodeURIComponent(code), false);
});
'@

function Write-Step([string]$Text) { Write-Host "$(Get-Date -Format 'HH:mm:ss')  $Text" }
function Get-Sum($Values) { [double](($Values | Measure-Object -Sum).Sum) }
function Get-Median($Values) { $sorted = @($Values | Where-Object { $null -ne $_ } | Sort-Object); if ($sorted.Count) { $sorted[[math]::Floor(($sorted.Count - 1) / 2)] } }

# ---- The new TyTon: one connection to its engine stays open for the whole run ----

function Read-Answer {
    $length = ''
    while ($true) {
        $byte = $script:wire.ReadByte()
        if ($byte -lt 0) { throw 'The new TyTon closed the connection.' }
        if ($byte -eq 58) { break } # a colon
        $length += [char]$byte
    }
    $buffer = New-Object byte[] ([int]$length)
    $have = 0
    while ($have -lt $buffer.Length) {
        $got = $script:wire.Read($buffer, $have, $buffer.Length - $have)
        if ($got -le 0) { throw 'The new TyTon closed the connection.' }
        $have += $got
    }
    [Text.Encoding]::UTF8.GetString($buffer)
}

function Invoke-Engine([string]$Name, [hashtable]$Params = @{}) {
    $script:wireId++
    $text = [Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject @(0, $script:wireId, $Name, $Params) -Depth 10 -Compress))
    [byte[]]$message = [Text.Encoding]::ASCII.GetBytes("$($text.Length):") + $text
    $script:wire.Write($message, 0, $message.Length)
    while ($true) {
        $reply = Read-Answer | ConvertFrom-Json
        if ($reply[1] -ne $script:wireId) { continue }
        if ($reply[2]) { throw "The new TyTon refused ${Name}: $($reply[2].error) $($reply[2].message)" }
        return $reply[3].value
    }
}

function Connect-Engine {
    $portFile = Join-Path $userData 'MarionetteActivePort'
    [void](Wait-For {
        $script:client = New-Object System.Net.Sockets.TcpClient('127.0.0.1', [int](Get-Content $portFile -Raw))
        $script:client.ReceiveTimeout = 60000
        $script:wire = $script:client.GetStream()
        [void](Read-Answer)
        $true
    } 40 "the new TyTon's test connection")
    $script:wireId = 0
    [void](Invoke-Engine 'WebDriver:NewSession' @{ capabilities = @{ alwaysMatch = @{ unhandledPromptBehavior = 'ignore' } } })
    [void](Invoke-Engine 'Marionette:SetContext' @{ value = 'chrome' })
    $script:version = 'Gecko ' + (Invoke-Window 'return Services.appinfo.platformVersion;')
}

# Runs code in TyTon's window.
function Invoke-Window([string]$Code, [object[]]$Arguments = @()) {
    Invoke-Engine 'WebDriver:ExecuteScript' @{ script = $Code; args = @($Arguments); newSandbox = $true; sandbox = 'system'; scriptTimeout = 8000 }
}

# ---- The same for all browsers ----

function Invoke-Page([string]$Expression) {
    if (-not $gecko) { return Invoke-Js $script:page $Expression }
    $json = Invoke-Window $askPage @($Expression)
    if ($json) { $json | ConvertFrom-Json }
}

function Find-Page([string]$Like) {
    if ($gecko) { return (Invoke-Window 'return Services.wm.getMostRecentWindow("navigator:browser").tyton.tabs.active.url;') -like $Like }
    $found = @(Get-Targets $false | Where-Object { $_.url -like $Like })
    if ($found.Count) { $script:page = $found[0]; $true }
}

function Open-Address([string]$Url) {
    if ($gecko) { [void](Invoke-Window 'const { tabs } = Services.wm.getMostRecentWindow("navigator:browser").tyton; tabs.load(tabs.active, arguments[0]); return true;' @($Url)) }
    else { [void](Invoke-Cdp $script:page.webSocketDebuggerUrl 'Page.navigate' @{ url = $Url }) }
}

function Clear-Cache {
    if ($gecko) { [void](Invoke-Window 'Services.cache2.clear(); return true;') }
    else { [void](Invoke-Cdp $script:page.webSocketDebuggerUrl 'Network.clearBrowserCache') }
}

function Save-Picture([string]$Name) {
    try {
        $picture = if ($gecko) { Invoke-Engine 'WebDriver:TakeScreenshot' @{ full = $false } }
        else { (Invoke-Cdp $script:page.webSocketDebuggerUrl 'Page.captureScreenshot' @{ format = 'png' }).data }
        [IO.File]::WriteAllBytes((Join-Path $results $Name), [Convert]::FromBase64String($picture))
    } catch { Write-Warning "No picture: $_" }
}

function Find-Window {
    if ($gecko) {
        # Its first process may only start the real one.
        foreach ($entry in @(Get-CimInstance Win32_Process -Filter "Name = 'tyton.exe'" | Where-Object { $_.ExecutablePath -eq $program -and $_.CommandLine -notmatch '-contentproc' })) {
            $candidate = Get-Process -Id $entry.ProcessId -ErrorAction SilentlyContinue
            if ($candidate -and [int64]$candidate.MainWindowHandle) { $script:app = $candidate }
        }
    }
    $script:app.Refresh()
    $handle = [int64]$script:app.MainWindowHandle
    $script:window = [IntPtr]$handle
    $handle -ne 0
}

function Start-Browser([string[]]$Urls, [switch]$Listen) {
    $script:startedAt = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    if ($gecko) {
        $options = @('-no-remote', '-profile', "`"$userData`"")
        if ($Listen) {
            Remove-Item (Join-Path $userData 'MarionetteActivePort') -ErrorAction SilentlyContinue
            $options += '--marionette'
            $env:MOZ_REMOTE_ALLOW_SYSTEM_ACCESS = '1'
        }
        try { $script:app = Start-Process $program ($options + $Urls) -PassThru }
        finally { Remove-Item Env:MOZ_REMOTE_ALLOW_SYSTEM_ACCESS -ErrorAction SilentlyContinue }
    } else {
        $engine = '--mute-audio --autoplay-policy=no-user-gesture-required --disable-component-update'
        if ($Listen) { $engine += " --remote-debugging-port=$Port" }
        if ($Browser -eq 'chrome') {
            $script:app = Start-Process $program (@("--user-data-dir=`"$userData`"", '--no-first-run', '--no-default-browser-check', $engine) + $Urls) -PassThru
        } else {
            $env:TYTON_BROWSER_DATA = $userData
            $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = $engine
            try { $script:app = Start-Process $program $Urls -PassThru }
            finally { Remove-Item Env:TYTON_BROWSER_DATA, Env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS }
        }
    }
    [void](Wait-For { Find-Window } 40 'the window')
}

function Stop-Browser {
    if ($script:app) {
        try { if (Find-Window) { [void]$script:app.CloseMainWindow() } } catch { Write-Step "  closing: $_" }
        if (-not $script:app.WaitForExit(15000)) { Stop-Process -Id $script:app.Id -Force -ErrorAction SilentlyContinue }
        $script:app = $null
    }
    if ($script:client) { $script:client.Dispose(); $script:client = $null }
    Start-Sleep -Seconds 4
    # Whatever still runs from the test's own copy.
    foreach ($left in @(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -like "$folder\*" })) {
        Write-Step "  still running, stopped: $($left.Name) $($left.ProcessId)"
        Stop-Process -Id $left.ProcessId -Force -ErrorAction SilentlyContinue
    }
}

# Gives the page the same size in all browsers and keeps the window on top.
function Set-PageSize {
    foreach ($try in 1..5) {
        $now = Invoke-Page '({ width: innerWidth, height: innerHeight, scale: devicePixelRatio })'
        if ($try -gt 1 -and $now.width -eq $PageWidth -and $now.height -eq $PageHeight) { break }
        $size = [TestWindow]::Size($script:window)
        $newWidth = $size[0] + [int](($PageWidth - $now.width) * $now.scale)
        $newHeight = $size[1] + [int](($PageHeight - $now.height) * $now.scale)
        [void][TestWindow]::Place($script:window, $Left, $Top, $newWidth, $newHeight)
        Start-Sleep -Milliseconds 1200
    }
    $now = Invoke-Page '({ width: innerWidth, height: innerHeight, scale: devicePixelRatio })'
    "$($now.width)x$($now.height) at scale $($now.scale)"
}

# The browser and everything it started.
function Get-Processes {
    $all = @(Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, CreationDate, Name, CommandLine, ExecutablePath)
    # Nothing else runs from the test's own copy.
    $found = @($all | Where-Object { $_.ProcessId -eq $script:app.Id -or $_.ExecutablePath -like "$folder\*" })
    for ($i = 0; $i -lt $found.Count; $i++) {
        $parent = $found[$i]
        # Windows reuses numbers: a real child is younger than its parent.
        $found += @($all | Where-Object {
            $_.ParentProcessId -eq $parent.ProcessId -and $_.CreationDate -ge $parent.CreationDate -and @($found.ProcessId) -notcontains $_.ProcessId
        })
    }
    $found
}

function Get-Kind($Process) {
    $line = [string]$Process.CommandLine
    if ($gecko) {
        if ($Process.Name -ne 'tyton.exe') { return $Process.Name }
        if ($line -notmatch '-contentproc') { return 'browser core' }
        if ($line -match '(\w+)\s*$') { return $Matches[1] }
        return 'other'
    }
    if ($Process.Name -eq 'tyton-browser.exe') { return 'app window' }
    if ($line -match '--type=renderer') { return 'page' }
    if ($line -match '--type=gpu-process') { return 'gpu' }
    if ($line -match '--type=utility') { return 'utility' }
    if ($line -match '--type=') { return 'other' }
    'browser core'
}

function Get-Cpu([int[]]$Ids) {
    $times = @{}
    foreach ($process in @(Get-Process -Id $Ids -ErrorAction SilentlyContinue)) {
        $time = $process.TotalProcessorTime
        if ($null -ne $time) { $times[[int]$process.Id] = $time.TotalSeconds }
    }
    $times
}

# The "Memory" column of Task Manager, per process.
function Get-Memory {
    $bytes = @{}
    foreach ($row in Get-CimInstance Win32_PerfRawData_PerfProc_Process) { $bytes[[int]$row.IDProcess] = [double]$row.WorkingSetPrivate }
    $bytes
}

function Get-Parts($List, $Bytes, $Used) {
    @($List | Group-Object { Get-Kind $_ } | ForEach-Object {
        $members = @($_.Group | ForEach-Object { [int]$_.ProcessId })
        [pscustomobject]@{
            Kind = $_.Name; Number = $members.Count
            Cpu = [math]::Round((Get-Sum ($members | ForEach-Object { $Used[$_] })), 3)
            MemoryMB = [math]::Round((Get-Sum ($members | ForEach-Object { $Bytes[$_] })) / 1MB, 1)
        }
    })
}

function New-Row([string]$Test, [System.Collections.IDictionary]$Values) {
    $row = [ordered]@{ Round = $Round; Browser = $Browser; Test = $Test }
    foreach ($name in $Values.Keys) { $row[$name] = $Values[$name] }
    $shown = @($Values.Keys | Where-Object { $_ -notin 'Parts', 'Gpu' } | ForEach-Object { "$_ $($Values[$_])" }) -join ', '
    Write-Step "${Browser}, ${Test}: $shown"
    [pscustomobject]$row
}

# ---- The tests ----

function Measure-Load([string]$Url) {
    Clear-Cache
    $from = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
    Open-Address $Url
    $deadline = (Get-Date).AddSeconds(40)
    $times = $null
    while ((Get-Date) -lt $deadline -and -not ($times -and $times.load)) {
        Start-Sleep -Milliseconds 300
        try {
            $times = Invoke-Page "(() => {
                const entry = performance.getEntriesByType('navigation')[0];
                if (!entry || location.protocol !== 'https:' || performance.timeOrigin < $from - 50) return null;
                const paint = performance.getEntriesByName('first-contentful-paint')[0];
                const since = (time) => time ? Math.round(performance.timeOrigin + time - $from) : null;
                return { answer: since(entry.responseStart), content: since(paint && paint.startTime), load: since(entry.loadEventEnd) };
            })()"
        } catch { }
    }
    New-Row "load $(([Uri]$Url).Host)" ([ordered]@{ AnswerMs = $times.answer; ContentMs = $times.content; LoadMs = $(if ($times.load) { $times.load } else { 40000 }) })
}

# Speedometer 3.1: how fast web apps react. Higher is better.
function Measure-Speed {
    Open-Address 'https://browserbench.org/Speedometer3.1/?startAutomatically=true'
    Start-Sleep -Seconds 8
    [void](Invoke-Page "(() => {
        const client = window.benchmarkClient;
        const number = document.getElementById('result-number');
        if (client && !client._isRunning && number && !/\d/.test(number.textContent)) client.start();
        return true;
    })()")
    $deadline = (Get-Date).AddSeconds(240)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 5
        $now = Invoke-Page "(() => {
            const text = (id) => { const part = document.getElementById(id); return part ? part.textContent.trim() : ''; };
            return { score: text('result-number'), margin: text('confidence-number'), running: !!(window.benchmarkClient && window.benchmarkClient._isRunning), hidden: document.hidden };
        })()"
        if ($now.score -match '\d' -and -not $now.running) {
            return New-Row 'speedometer' ([ordered]@{ Score = [double]$now.score; Margin = $now.margin; Hidden = $now.hidden; Covered = [TestWindow]::Covered($script:window) })
        }
    }
    throw 'Speedometer did not finish.'
}

# Windows' own window drawing, which can take over part of a browser's work.
function Get-DwmCpu {
    $sum = (Get-CimInstance Win32_PerfRawData_PerfProc_Process -Filter "Name LIKE 'dwm%'" | Measure-Object PercentProcessorTime -Sum).Sum
    [double]$sum / 1e7
}

# What the browser needs for some seconds, seen from outside.
function Measure-Work([int]$Length) {
    $ids = @(Get-Processes | ForEach-Object { [int]$_.ProcessId })
    $dwm = @(Get-Process dwm -ErrorAction SilentlyContinue | ForEach-Object { [int]$_.Id })
    $covered = [TestWindow]::Covered($script:window)
    $dwmBefore = Get-DwmCpu
    $dwmClock = [Diagnostics.Stopwatch]::StartNew()
    $before = Get-Cpu $ids
    $clock = [Diagnostics.Stopwatch]::StartNew()

    $sets = @(Get-Counter @('\GPU Engine(*)\Utilization Percentage', '\Processor(_Total)\% Processor Time') -SampleInterval 1 -MaxSamples $Length -ErrorAction SilentlyContinue)

    # Taken again, so that a process that started meanwhile counts too.
    $list = @(Get-Processes)
    $ids = @($list | ForEach-Object { [int]$_.ProcessId })
    $after = Get-Cpu $ids
    $elapsed = $clock.Elapsed.TotalSeconds
    $dwmCpu = (Get-DwmCpu) - $dwmBefore
    $dwmElapsed = $dwmClock.Elapsed.TotalSeconds
    $covered = [math]::Max($covered, [TestWindow]::Covered($script:window))

    $gpu = @{}
    $pc = 0.0
    foreach ($sample in $sets.CounterSamples) {
        if ($sample.InstanceName -match '^pid_(\d+)_luid_0x[0-9a-f]+_0x[0-9a-f]+_.*engtype_(.*)$') {
            if ($sample.CookedValue -le 0) { continue }
            $id = [int]$Matches[1]
            $who = if ($ids -contains $id) { 'browser' } elseif ($dwm -contains $id) { 'dwm' } else { '' }
            if ($who) {
                $key = "$who|$($Matches[2])"
                $gpu[$key] = [double]$gpu[$key] + $sample.CookedValue / $sets.Count
            }
        } elseif ($sample.InstanceName -eq '_total') { $pc += $sample.CookedValue / $sets.Count }
    }
    foreach ($key in @($gpu.Keys)) { $gpu[$key] = [math]::Round($gpu[$key], 2) }
    $share = { param($Pattern) [math]::Round((Get-Sum ($gpu.Keys | Where-Object { $_ -match $Pattern } | ForEach-Object { $gpu[$_] })), 2) }

    $bytes = Get-Memory
    $graphicsMemory = 0.0
    foreach ($sample in (Get-Counter '\GPU Process Memory(*)\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples) {
        if ($sample.InstanceName -match '^pid_(\d+)_' -and $ids -contains [int]$Matches[1]) { $graphicsMemory += $sample.CookedValue }
    }
    $used = @{}
    foreach ($id in $ids) {
        if ($after.ContainsKey($id)) {
            $from = if ($before.ContainsKey($id)) { $before[$id] } else { 0 }
            $used[$id] = 100 * ($after[$id] - $from) / $elapsed / $cores
        }
    }

    [ordered]@{
        CpuPct = [math]::Round((Get-Sum $used.Values), 2)
        GpuDraw = & $share '^browser\|(high priority )?3d$'
        GpuDecode = & $share '^browser\|video ?(decode|codec)'
        GpuOther = & $share '^browser\|(?!(high priority )?3d$|video ?(decode|codec))'
        MemoryMB = [math]::Round((Get-Sum ($ids | ForEach-Object { $bytes[$_] })) / 1MB)
        GpuMemoryMB = [math]::Round($graphicsMemory / 1MB)
        Processes = $ids.Count
        Covered = $covered
        DwmCpuPct = [math]::Round(100 * $dwmCpu / $dwmElapsed / $cores, 2)
        DwmDraw = & $share '^dwm\|(high priority )?3d$'
        PcCpuPct = [math]::Round($pc, 1)
        Gpu = $gpu; Parts = Get-Parts $list $bytes $used
    }
}

function Measure-Playing([string]$Quality, [int]$Length) {
    $first = Invoke-Page $look
    $values = Measure-Work $Length
    $last = Invoke-Page $look
    $values.Resolution = "$($last.width)x$($last.height)"
    $values.Fps = [math]::Round(($last.frames - $first.frames - $last.dropped + $first.dropped) / (($last.at - $first.at) / 1000), 1)
    $values.Dropped = $last.dropped - $first.dropped
    $values.Waits = $last.waits - $first.waits; $values.Ads = $last.ads - $first.ads
    $values.Hidden = [bool]($last.hidden -or $first.hidden -or $last.hides -ne $first.hides)
    $values.Codecs = $last.codecs; $values.Player = $last.player
    New-Row "video $($heights[$Quality])p" $values
}

function Measure-Video {
    Open-Address "https://www.youtube.com/watch?v=$VideoId"
    [void](Wait-For { $now = Invoke-Page $look; if ($now.playing) { $now } } 180 'the video to play without an ad')
    $length = if ($Round) { $Seconds } else { 6 }
    foreach ($quality in @($heights.Keys | Select-Object -First $(if ($Round) { $heights.Count } else { 1 }))) {
        foreach ($attempt in 1..2) {
            $wanted = $heights[$quality]
            [void](Invoke-Page ($choose.Replace('QUALITY', $quality).Replace('MOMENT', "$StartAt")))
            [void](Wait-For { $now = Invoke-Page $look; if ($now.playing -and $now.height -eq $wanted -and $now.time -gt $StartAt + 1) { $now } } 120 "the video at $quality")
            Start-Sleep -Seconds 12
            $row = Measure-Playing $quality $length
            if (-not $row.Ads -and -not $row.Covered -and -not $row.Hidden) { break }
            Write-Warning "$quality was disturbed (ads $($row.Ads), covered $($row.Covered) of 81, hidden $($row.Hidden))."
        }
        if (-not $Round) { Save-Picture "$Browser-youtube.png" }
        $row
    }
    # As if picked from the player's menu, for the next start in a normal window.
    [void](Invoke-Page "(() => { const now = Date.now(); localStorage.setItem('yt-player-quality', JSON.stringify({
        data: JSON.stringify({ quality: 2160, previousQuality: 1080 }), expiration: now + 2592000000, creation: now })); return true; })()")
}

function Test-Twitch {
    Open-Address 'https://www.twitch.tv/directory/all'
    $links = @(Wait-For { $now = Invoke-Page $channels; if ($now.Count -ge 3) { $now } } 60 'the list of live channels')
    foreach ($link in @($links | Select-Object -First 6)) {
        Open-Address $link
        try {
            [void](Wait-For { $now = Invoke-Page $lookTwitch; if ($now.playing) { $now } } 45 'the stream')
            Start-Sleep -Seconds 20
            $first = Invoke-Page $lookTwitch
            Start-Sleep -Seconds 20
            $last = Invoke-Page $lookTwitch
            Save-Picture "$Browser-twitch.png"
            return New-Row 'twitch' ([ordered]@{
                Channel = $link; Resolution = "$($last.width)x$($last.height)"
                Fps = [math]::Round(($last.frames - $first.frames - $last.dropped + $first.dropped) / (($last.at - $first.at) / 1000), 1)
                Dropped = $last.dropped - $first.dropped; Played = [math]::Round($last.time - $first.time, 1)
            })
        } catch { Write-Step "  $link didn't play: $_" }
    }
    throw 'No stream played.'
}

# YouTube in 4K in a normal window. YouTube stops a video after a minute in a window that a program controls.
function Measure-Watching([int]$Wait, [int]$Length) {
    try {
        Start-Browser @("https://www.youtube.com/watch?v=$VideoId")
        [void][TestWindow]::Place($script:window, $Left, $Top, 1296, 840)
        $rest = $script:startedAt + 1000 * $Wait - [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
        if ($rest -gt 0) { Start-Sleep -Milliseconds $rest }
        New-Row "watching from second $Wait" (Measure-Work $Length)
    } finally { Stop-Browser }
}

# From starting the browser until a first web page has loaded, without the test connection.
function Measure-Start([int]$Times) {
    $address = [StartPage]::Open()
    $took = foreach ($number in 1..$Times) {
        [StartPage]::LoadedAt = 0
        try {
            Start-Browser @($address)
            [void](Wait-For { [StartPage]::LoadedAt -gt 0 } 30 'the first page')
            [StartPage]::LoadedAt - $script:startedAt
        } finally { Stop-Browser }
    }
    New-Row 'start' ([ordered]@{ StartMs = Get-Median $took; Fastest = ($took | Measure-Object -Minimum).Minimum; Slowest = ($took | Measure-Object -Maximum).Maximum })
}

# Without the test connection, like normal use.
function Measure-Open([string]$Test, [string[]]$Urls, [int]$Wait) {
    try {
        Start-Browser $Urls
        [void][TestWindow]::Place($script:window, $Left, $Top, 1296, 840)
        $rest = $script:startedAt + 1000 * $Wait - [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
        if ($rest -gt 0) { Start-Sleep -Milliseconds $rest }
        $list = @(Get-Processes)
        $ids = @($list | ForEach-Object { [int]$_.ProcessId })
        $cpu = Get-Cpu $ids
        $bytes = Get-Memory
        New-Row $Test ([ordered]@{
            MemoryMB = [math]::Round((Get-Sum ($ids | ForEach-Object { $bytes[$_] })) / 1MB)
            CpuSeconds = [math]::Round((Get-Sum $cpu.Values), 1); Processes = $ids.Count
            Parts = Get-Parts $list $bytes $cpu
        })
    } finally { Stop-Browser }
}

# Which of the new TyTon's processes needs what, with the websites open.
function Show-Inside {
    try {
        Start-Browser $Sites -Listen
        Connect-Engine
        [void][TestWindow]::Place($script:window, $Left, $Top, 1296, 840)
        Start-Sleep -Seconds 30
        $bytes = Get-Memory
        Invoke-Window 'return ChromeUtils.requestProcInfo().then(info => [{ id: info.pid, type: "browser core", origin: "" }].concat(info.children.map(child => ({ id: child.pid, type: child.type, origin: child.origin || "" }))));' | ForEach-Object { $_ } | ForEach-Object {
            [pscustomobject]@{ MemoryMB = [math]::Round($bytes[[int]$_.id] / 1MB); Type = $_.type; Site = $_.origin }
        } | Sort-Object MemoryMB -Descending | Format-Table -AutoSize | Out-String -Width 150 | Write-Host
    } finally { Stop-Browser }
}

# One test that fails doesn't stop the others.
function Invoke-Test([string]$Name, [scriptblock]$Body) {
    try { & $Body } catch {
        Write-Warning "$Browser, ${Name}: $_ ($($_.InvocationInfo.ScriptLineNumber))"
        if ($script:wire -or $script:page) { Save-Picture "$Browser-problem-$($Name -replace '\W', '-').png" }
    }
}

# ---- What to do ----

if ($CleanUp) {
    Remove-Item $data -Recurse -Force -ErrorAction SilentlyContinue
    "Throwaway data left behind: $(Test-Path $data)"
} elseif ($Setup) {
    [void](New-Item -ItemType Directory -Force -Path $results, $data, (Join-Path $data 'tyton'), (Join-Path $data 'new-data'))
    $copy = Join-Path $data 'tyton\tyton-browser.exe'
    Copy-Item (Resolve-Path $Exe).Path $copy -Force
    # Marks the copy as a test build, so it doesn't replace itself with an update.
    Set-Content (Join-Path $data 'tyton\CACHEDIR.TAG') 'test copy'
    Write-Step "TyTon Browser $((Get-Item $copy).VersionInfo.ProductVersion) is ready"
    Remove-Item (Join-Path $data 'new') -Recurse -Force -ErrorAction SilentlyContinue
    Copy-Item (Resolve-Path $New).Path (Join-Path $data 'new') -Recurse
    @(
        '// Only for the test: muted, videos start by themselves, and the test connection.'
        'user_pref("media.volume_scale", "0.0");'
        'user_pref("media.autoplay.default", 0);'
        'user_pref("marionette.port", 0);'
        '// Keeps the test connection from changing other settings.'
        'user_pref("remote.prefs.recommended", false);'
    ) | Set-Content (Join-Path $data 'new-data\user.js') -Encoding ASCII
    Write-Step 'The new TyTon Browser is ready'
    Set-Content $startPage '<!doctype html><title>start</title><h1>Test</h1>' -Encoding ASCII
} elseif ($Report) {
    $rows = @(Get-ChildItem $results -Filter 'round-*.json' | ForEach-Object { Get-Content $_.FullName -Raw | ConvertFrom-Json } | ForEach-Object { $_ } | Where-Object { $_.Round -gt 0 })
    foreach ($group in $rows | Group-Object { if ($_.Test -like 'load *') { 'load' } elseif ($_.Test -like 'video *') { 'video' } elseif ($_.Test -like 'open *') { 'open' } else { $_.Test } }) {
        "== $($group.Name) =="
        $names = @($group.Group[0].PSObject.Properties.Name | Where-Object { $_ -notin 'Parts', 'Gpu', 'Codecs', 'Player', 'Resolution' })
        $group.Group | Sort-Object Test, Browser, Round | Format-Table $names -AutoSize | Out-String -Width 260
        'Medians:'
        $group.Group | Group-Object Test, Browser | ForEach-Object {
            $members = $_.Group
            $line = [ordered]@{ Test = $members[0].Test; Browser = $members[0].Browser; Rounds = $members.Count }
            foreach ($name in $names | Where-Object { $_ -notin 'Round', 'Browser', 'Test', 'Margin', 'Hidden', 'Covered' }) { $line[$name] = Get-Median $members.$name }
            [pscustomobject]$line
        } | Format-Table -AutoSize | Out-String -Width 260
    }
    'Medians by kind of process:'
    $rows | Where-Object { $_.Parts } | ForEach-Object { $row = $_; $row.Parts | ForEach-Object { [pscustomobject]@{ Test = $row.Test; Browser = $row.Browser; Kind = $_.Kind; Number = $_.Number; Cpu = $_.Cpu; MemoryMB = $_.MemoryMB } } } |
        Group-Object Test, Browser, Kind | ForEach-Object {
            [pscustomobject]@{ Test = $_.Group[0].Test; Browser = $_.Group[0].Browser; Kind = $_.Group[0].Kind; Number = Get-Median $_.Group.Number; Cpu = Get-Median $_.Group.Cpu; MemoryMB = Get-Median $_.Group.MemoryMB }
        } | Format-Table -AutoSize | Out-String -Width 200
    'Video format:'
    $rows | Where-Object Codecs | Group-Object Test, Browser, Codecs, Resolution | ForEach-Object { $_.Name }
} elseif ($Round -ge 0) {
    if (-not (Test-Path $program) -or -not (Test-Path $startPage)) { throw 'Run -Setup first.' }
    [void](New-Item -ItemType Directory -Force -Path $results, $userData)
    [TestWindow]::KeepScreenOn($true)
    Write-Step "Round $Round, $Browser"
    $rows = @(
        try {
            Start-Browser @(([Uri]$startPage).AbsoluteUri) -Listen
            if ($gecko) { Connect-Engine }
            else { $version = (Wait-For { Invoke-RestMethod -Uri "http://127.0.0.1:$Port/json/version" -TimeoutSec 5 } 30 'the engine').Browser }
            [void](Wait-For { Find-Page '*/start.html' } 30 'the start page')
            New-Row 'version' ([ordered]@{ Version = $version })
            if (-not $Round) { Start-Sleep -Seconds 40 }
            Write-Step "  page $(Set-PageSize)"
            if ([TestWindow]::Covered($window) -gt 40) { throw 'covered: is the screen off or locked?' }
            foreach ($url in $Loads) { Invoke-Test "load $url" { Measure-Load $url } }
            if ($Round) { Invoke-Test 'speedometer' { Measure-Speed } }
            Invoke-Test 'video' { Measure-Video }
            if (-not $Round) { Invoke-Test 'twitch' { Test-Twitch } }
        } finally { Stop-Browser }
        $page = $null; $wire = $null
        Invoke-Test 'start' { Measure-Start $(if ($Round) { 5 } else { 1 }) }
        Invoke-Test 'watching' { if ($Round) { Measure-Watching 90 30 } else { Measure-Watching 30 5 } }
        # Late enough for what a browser gives back when nobody clicks.
        Invoke-Test 'open empty' { Measure-Open 'open empty page' @('about:blank') $(if ($Round) { 50 } else { 8 }) }
        Invoke-Test 'open one' { Measure-Open 'open 1 website' @($Sites[-1]) $(if ($Round) { 50 } else { 15 }) }
        Invoke-Test 'open websites' { Measure-Open 'open 5 websites' $Sites $(if ($Round) { 60 } else { 20 }) }
        if (-not $Round -and $gecko) { Invoke-Test 'inside' { Show-Inside } }
    )
    ConvertTo-Json -InputObject $rows -Depth 6 | Set-Content (Join-Path $results "round-$Round-$Browser.json") -Encoding UTF8
    [TestWindow]::KeepScreenOn($false)
    Write-Step "Round $Round, $Browser is done"
} else {
    throw 'Use -Setup, -Round <number>, -Report or -CleanUp.'
}
