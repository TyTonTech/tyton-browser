<#
.SYNOPSIS
    Checks the built-in ad blocker end to end on a YouTube video.

.DESCRIPTION
    Starts TyTon Browser with a throwaway data folder (never the real profile) and
    its DevTools port open on this computer only. Waits for the filter lists to download,
    then loads the video three times: with blocking on, after turning blocking off for the
    site with the toolbar's shield button, and after turning it back on. Each pass reports
    the shield's blocked count, whether YouTube's ad data reached the page, whether an ad
    is playing, which ad boxes take up space, whether the site's hide rules are in place
    and whether the video plays.
    Closes the browser and deletes the throwaway folder at the end.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\check-adblock.ps1
#>
param(
    [string]$Url = 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
    [int]$Port = 9229,
    [string]$Exe = (Join-Path $PSScriptRoot '..\target\release\tyton-browser.exe'),
    # How long each pass lets the page load and the video play before looking.
    [int]$SettleSeconds = 15,
    [switch]$KeepData
)

$ErrorActionPreference = 'Stop'
$Exe = (Resolve-Path $Exe).Path
$data = Join-Path $env:TEMP ('pb-adblock-check-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $data | Out-Null

# What the page reports. The YouTube fields are null on other sites.
$PageProbe = @'
(() => {
  const response = window.ytInitialPlayerResponse;
  const onYouTube = location.hostname.endsWith("youtube.com");
  const has = (key) => onYouTube && !!response && typeof response === "object" && response[key] != null;
  const player = document.getElementById("movie_player");
  const video = document.querySelector("video");
  const shown = (selector) =>
    [...document.querySelectorAll(selector)]
      .filter((element) => element.offsetWidth * element.offsetHeight > 0)
      .map((element) => element.tagName.toLowerCase() + (element.id ? "#" + element.id : ""));
  return {
    url: location.href,
    adDataInPage: onYouTube ? has("adPlacements") || has("playerAds") || has("adSlots") : null,
    adPlaying: onYouTube ? !!player && player.classList.contains("ad-showing") : null,
    adBoxesShown: onYouTube
      ? shown("ytd-ad-slot-renderer, ytd-in-feed-ad-layout-renderer, ytd-promoted-sparkles-web-renderer, #player-ads, ytd-companion-slot-renderer").join(" ") || "none"
      : null,
    hideRulesInPlace: [...document.querySelectorAll("style")].some((style) => style.textContent.includes("{display:none!important}")),
    videoPlaying: !!video && !video.paused && video.currentTime > 0,
    videoSeconds: video ? Math.round(video.currentTime) : null,
  };
})()
'@

$ShieldProbe = @'
(() => {
  const shield = document.getElementById("shield");
  return { state: shield.className, blocked: Number(shield.querySelector(".count").textContent.replace("+", "") || 0) };
})()
'@

. (Join-Path $PSScriptRoot 'devtools.ps1')

function Measure-Pass([string]$Name) {
    Start-Sleep -Seconds $SettleSeconds
    $page = Wait-For { Get-Target $false } 30 'the page'
    $probe = Invoke-Js $page $PageProbe
    $shield = Invoke-Js (Get-Target $true) $ShieldProbe
    [pscustomobject]@{
        Pass           = $Name
        Shield         = $shield.state
        Blocked        = $shield.blocked
        AdDataInPage   = $probe.adDataInPage
        AdPlaying      = $probe.adPlaying
        AdBoxesShown   = $probe.adBoxesShown
        HideRules      = $probe.hideRulesInPlace
        VideoPlaying   = $probe.videoPlaying
        VideoSeconds   = $probe.videoSeconds
    }
}

function Switch-Shield {
    Invoke-Js (Get-Target $true) 'document.getElementById("shield").click()' | Out-Null
}

$browser = $null
$results = @()
try {
    $env:TYTON_BROWSER_DATA = $data
    $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = "--remote-debugging-port=$Port --autoplay-policy=no-user-gesture-required"
    try {
        $browser = Start-Process -FilePath $Exe -ArgumentList $Url -PassThru
    } finally {
        Remove-Item Env:\TYTON_BROWSER_DATA, Env:\WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS -ErrorAction SilentlyContinue
    }
    $started = Get-Date

    Wait-For { Get-Target $true } 30 'the browser to start' | Out-Null
    $engine = Join-Path $data 'Filters\engine.dat'
    Wait-For { Test-Path $engine } 180 'the filter lists to download' | Out-Null
    $listsReady = [math]::Round(((Get-Date) - $started).TotalSeconds, 1)
    Wait-For { (Invoke-Js (Get-Target $true) $ShieldProbe).state -eq 'on' } 30 'the shield to turn on' | Out-Null

    $lists = Get-ChildItem (Join-Path $data 'Filters') -Filter *.txt
    Write-Host ("Filter lists: {0} downloaded, {1:N1} MB, compiled engine {2:N1} MB, ready {3} s after start" -f
        $lists.Count, (($lists | Measure-Object Length -Sum).Sum / 1MB), ((Get-Item $engine).Length / 1MB), $listsReady)

    # The first load happened before the lists existed, so open the video again.
    Invoke-Cdp (Get-Target $false).webSocketDebuggerUrl 'Page.navigate' @{ url = $Url } | Out-Null
    $results += Measure-Pass 'Blocking on'

    Switch-Shield
    $results += Measure-Pass 'Turned off for site'
    $allowlist = Join-Path $data 'adblock-allowlist.txt'
    $remembered = if (Test-Path $allowlist) { (Get-Content $allowlist) -join ', ' } else { '(no file)' }

    Switch-Shield
    $results += Measure-Pass 'Turned back on'

    $results | Format-Table -AutoSize | Out-String -Width 200 | Write-Host
    Write-Host "Sites with blocking off while it was off: $remembered"
} finally {
    if ($browser -and -not $browser.HasExited) {
        $browser.CloseMainWindow() | Out-Null
        if (-not $browser.WaitForExit(10000)) { Stop-Process -Id $browser.Id -Force }
    }
    if (-not $KeepData) {
        # The engine's helper processes can hold files for a moment after closing.
        for ($try = 0; $try -lt 10 -and (Test-Path $data); $try++) {
            Start-Sleep -Seconds 1
            Remove-Item -Recurse -Force $data -ErrorAction SilentlyContinue
        }
    } else {
        Write-Host "Test data kept in $data"
    }
}
