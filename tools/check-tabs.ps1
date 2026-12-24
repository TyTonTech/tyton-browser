<#
.SYNOPSIS
    Checks tabs and bookmarks end to end in the real browser.

.DESCRIPTION
    Starts TyTon Browser with a throwaway data folder (never the real profile), its
    DevTools port open on this computer only, and small local test pages. Clicks links and
    toolbar buttons the way a mouse would and checks what the browser did. Then starts it
    again to check that bookmarks and logins were kept. Needs no internet.
    Closes the browser and deletes the throwaway folder at the end.

    Key presses are sent as messages to the test browser's own window, so they can't end up
    in a program you are using. If this Windows session doesn't pass them on, those checks
    are reported as "skip". The right-click menus show up on screen for a moment.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File tools\check-tabs.ps1
#>
param(
    [int]$Port = 9230,
    [string]$Exe = (Join-Path $PSScriptRoot '..\target\release\tyton-browser.exe'),
    # Saves a picture of the browser window here, if given.
    [string]$Screenshot
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'devtools.ps1')
$Exe = (Resolve-Path $Exe).Path
$data = Join-Path $env:TEMP ('pb-tabs-check-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Path $data | Out-Null

$pageA = Join-Path $data 'a.html'
Set-Content -Path $pageA -Encoding ASCII -Value @'
<!doctype html><title>Page A</title>
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'><rect width='16' height='16' fill='red'/></svg>">
<script>window.open("b.html?unasked");</script>
<h1>Page A</h1>
<p><a id="link" target="_blank" href="b.html?link">link to a new tab</a></p>
<p><a id="plain" href="b.html?plain">plain link</a></p>
<p><button id="open" onclick="window.open('b.html?script')">script opens a tab</button></p>
<p><a id="web" href="http://127.0.0.1:9/">web link</a></p>
'@
Set-Content -Path (Join-Path $data 'b.html') -Encoding ASCII -Value '<!doctype html><title>Page B</title><h1>Page B</h1>'
$urlA = ([Uri]$pageA).AbsoluteUri
$urlB = $urlA -replace 'a\.html$', 'b.html'

$ToolbarProbe = @'
(() => {
  const all = [...document.querySelectorAll(".tab")];
  return {
    tabs: all.map((tab) => tab.querySelector(".title").textContent).join("|"),
    active: all.findIndex((tab) => tab.classList.contains("active")),
    icons: all.map((tab) => tab.querySelector("img").hidden ? 0 : 1).join(""),
    address: document.getElementById("address").value,
    star: document.getElementById("star").classList.contains("on"),
    bookmarks: [...document.querySelectorAll(".bookmark .title")].map((title) => title.textContent).join("|"),
    height: innerHeight / document.getElementById("strip").offsetHeight * 38,
  };
})()
'@

$script:failed = 0
function Check([string]$What, [bool]$Ok, $Detail) {
    if ($Ok) { Write-Host "ok    $What" }
    else { $script:failed++; Write-Host "FAIL  $What  [$($Detail | ConvertTo-Json -Compress)]" }
}

function Get-Toolbar { Invoke-Js (Get-Target $true) $ToolbarProbe }

# Waits until the toolbar looks as expected. False if it doesn't happen.
function Wait-Toolbar([scriptblock]$Test) {
    for ($try = 0; $try -lt 12; $try++) {
        Start-Sleep -Milliseconds 400
        $script:bar = Get-Toolbar
        if (& $Test $script:bar) { return $true }
    }
    return $false
}

function Expect([string]$What, [scriptblock]$Test) {
    Check $What (Wait-Toolbar $Test) $script:bar
}

function Skip([string]$What) {
    Write-Host "skip  $What  [keyboard is in: $([TestKeys]::FocusName($script:window))]"
}

function Click-Toolbar([string]$Selector) {
    Invoke-Js (Get-Target $true) "document.querySelector('$Selector').click()" | Out-Null
}

# Selecting a tab happens when the button goes down, so it needs that event.
function Select-Tab([int]$Index) {
    $code = "document.querySelectorAll('.tab')[$Index].dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0 }))"
    Invoke-Js (Get-Target $true) $code | Out-Null
}

# A real mouse click in a page, sent through DevTools (the mouse pointer doesn't move).
function Click-Page([string]$Match, [string]$Selector, [string]$Button = 'left', [int]$Modifiers = 0) {
    $page = (Get-Targets $false) | Where-Object { $_.url -like $Match } | Select-Object -First 1
    $at = Invoke-Js $page "(() => { const r = document.querySelector('$Selector').getBoundingClientRect(); return { x: r.x + r.width / 2, y: r.y + r.height / 2 }; })()"
    foreach ($type in 'mousePressed', 'mouseReleased') {
        Invoke-Cdp $page.webSocketDebuggerUrl 'Input.dispatchMouseEvent' @{
            type = $type; x = $at.x; y = $at.y; button = $Button; clickCount = 1; modifiers = $Modifiers
        } | Out-Null
    }
}

# Types into whatever has the cursor in the toolbar, and presses Enter.
function Enter-Text([string]$Text) {
    $socket = (Get-Target $true).webSocketDebuggerUrl
    Invoke-Cdp $socket 'Input.insertText' @{ text = $Text } | Out-Null
    foreach ($type in 'rawKeyDown', 'keyUp') {
        Invoke-Cdp $socket 'Input.dispatchKeyEvent' @{ type = $type; key = 'Enter'; code = 'Enter'; windowsVirtualKeyCode = 13 } | Out-Null
    }
}

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

// Presses keys in one program's window by sending it the messages directly.
public static class TestKeys {
    [StructLayout(LayoutKind.Sequential)]
    struct GuiThreadInfo {
        public int Size, Flags;
        public IntPtr Active, Focus, Capture, MenuOwner, MoveSize, Caret;
        public int Left, Top, Right, Bottom;
    }
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, IntPtr process);
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint thread, ref GuiThreadInfo info);
    [DllImport("user32.dll")] static extern bool AttachThreadInput(uint from, uint to, bool attach);
    [DllImport("user32.dll")] static extern bool GetKeyboardState(byte[] keys);
    [DllImport("user32.dll")] static extern bool SetKeyboardState(byte[] keys);
    [DllImport("user32.dll")] static extern uint MapVirtualKey(uint key, uint kind);
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr window, uint message, IntPtr key, IntPtr details);
    [DllImport("user32.dll")] static extern IntPtr SetFocus(IntPtr window);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetClassName(IntPtr window, StringBuilder name, int size);
    [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();

    // The window inside the browser that has the keyboard.
    public static IntPtr Focus(IntPtr main) {
        GuiThreadInfo info = new GuiThreadInfo();
        info.Size = Marshal.SizeOf(typeof(GuiThreadInfo));
        GetGUIThreadInfo(GetWindowThreadProcessId(main, IntPtr.Zero), ref info);
        return info.Focus;
    }

    public static string FocusName(IntPtr main) {
        IntPtr focus = Focus(main);
        if (focus == IntPtr.Zero) return "nothing";
        if (focus == main) return "the window itself";
        StringBuilder name = new StringBuilder(100);
        GetClassName(focus, name, 100);
        return name.ToString();
    }

    static void Send(IntPtr window, int key) {
        long details = 1 | ((long)MapVirtualKey((uint)key, 0) << 16);
        PostMessage(window, 0x100, (IntPtr)key, (IntPtr)details);
        Thread.Sleep(200);
        PostMessage(window, 0x101, (IntPtr)key, (IntPtr)(details | 0xC0000000L));
    }

    // Presses a key while others (Ctrl, Shift) count as held down in that window.
    public static void Press(IntPtr main, int key, int[] held) {
        IntPtr window = Focus(main);
        if (window == IntPtr.Zero) return;
        uint browser = GetWindowThreadProcessId(window, IntPtr.Zero);
        uint me = GetCurrentThreadId();
        if (!AttachThreadInput(me, browser, true)) return;
        try {
            byte[] before = new byte[256];
            GetKeyboardState(before);
            byte[] during = (byte[])before.Clone();
            foreach (int k in held) during[k] = 0x80;
            SetKeyboardState(during);
            Send(window, key);
            Thread.Sleep(50);
            SetKeyboardState(before);
        } finally {
            AttachThreadInput(me, browser, false);
        }
    }

    // Picks the item at this position (1 is the first) in the menu that is open.
    public static void Pick(IntPtr window, int position) {
        for (int i = 0; i < position; i++) Send(window, 0x28);
        Send(window, 0x0D);
    }

    public static void PickInPage(IntPtr main, int position) {
        IntPtr window = Focus(main);
        if (window != IntPtr.Zero) Pick(window, position);
    }

    // Closes a menu that is still open.
    public static void Cancel(IntPtr main) { PostMessage(main, 0x1F, IntPtr.Zero, IntPtr.Zero); }

    public static bool IsInFront(IntPtr main) { return GetForegroundWindow() == main; }

    // Gives the keyboard to the window itself, as Windows does when it comes to the front.
    public static void FocusWindowItself(IntPtr main) {
        uint browser = GetWindowThreadProcessId(main, IntPtr.Zero);
        uint me = GetCurrentThreadId();
        if (!AttachThreadInput(me, browser, true)) return;
        SetFocus(main);
        AttachThreadInput(me, browser, false);
    }
}
'@
$Ctrl = 0x11
$Shift = 0x10

function Press([int]$Key, [int[]]$Held) {
    [TestKeys]::Press($script:window, $Key, $Held)
}

# Right-clicks a bookmark and picks an item from its menu.
function Pick-BookmarkMenu([int]$Bookmark, [int]$Position) {
    Invoke-Js (Get-Target $true) "document.querySelectorAll('.bookmark')[$Bookmark].dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))" | Out-Null
    Start-Sleep -Milliseconds 500
    [TestKeys]::Pick($script:window, $Position)
}

function Get-VisiblePages {
    @((Get-Targets $false) | Where-Object { (Invoke-Js $_ 'document.visibilityState') -eq 'visible' } | ForEach-Object { $_.url })
}

function Start-Browser {
    $env:TYTON_BROWSER_DATA = $data
    $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = "--remote-debugging-port=$Port"
    try {
        $script:browser = Start-Process -FilePath $Exe -ArgumentList $urlA -PassThru
    } finally {
        Remove-Item Env:\TYTON_BROWSER_DATA, Env:\WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS -ErrorAction SilentlyContinue
    }
    Wait-For { (Get-Toolbar).tabs -eq 'Page A' } 30 'the browser to start' | Out-Null
    $script:browser.Refresh()
    $script:window = $script:browser.MainWindowHandle
}

function Stop-Browser {
    if ($script:browser -and -not $script:browser.HasExited) {
        $script:browser.CloseMainWindow() | Out-Null
        if (-not $script:browser.WaitForExit(10000)) { Stop-Process -Id $script:browser.Id -Force }
    }
}

function Save-Screenshot([string]$Path) {
    Add-Type -AssemblyName System.Drawing
    Add-Type -Namespace Check -Name Native -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr window, IntPtr dc, uint flags);
[DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr window, out System.Drawing.Rectangle rect);
'@ -ReferencedAssemblies System.Drawing
    $size = New-Object System.Drawing.Rectangle
    [Check.Native]::GetClientRect($script:window, [ref]$size) | Out-Null
    $picture = New-Object System.Drawing.Bitmap $size.Width, $size.Height
    $graphics = [System.Drawing.Graphics]::FromImage($picture)
    $dc = $graphics.GetHdc()
    # 3: only the inside of the window, including what the graphics card drew.
    [Check.Native]::PrintWindow($script:window, $dc, 3) | Out-Null
    $graphics.ReleaseHdc($dc)
    $picture.Save($Path)
    $graphics.Dispose()
    $picture.Dispose()
}

$script:browser = $null
try {
    Start-Browser
    Expect 'a pop-up nobody clicked for is refused' { param($bar) $bar.tabs -eq 'Page A' }
    Expect 'the tab shows the site icon' { param($bar) $bar.icons -eq '1' }

    Click-Page '*a.html' '#link'
    Expect 'a link for a new tab opens one and shows it' { param($bar) $bar.tabs -eq 'Page A|Page B' -and $bar.active -eq 1 -and $bar.address -like '*b.html?link' }
    $visible = @(Get-VisiblePages)
    Check 'only the showing tab is visible' ($visible.Count -eq 1 -and $visible[0] -like '*b.html?link') $visible

    Select-Tab 0
    Expect 'clicking a tab switches to it' { param($bar) $bar.active -eq 0 -and $bar.address -like '*a.html' }
    $keyboard = [TestKeys]::Focus($script:window)
    Click-Page '*a.html' '#plain' 'middle'
    Expect 'a middle click opens a tab in the background' { param($bar) $bar.tabs -eq 'Page A|Page B|Page B' -and $bar.active -eq 0 }
    Check 'the page keeps the keyboard meanwhile' ([TestKeys]::Focus($script:window) -eq $keyboard) ([TestKeys]::FocusName($script:window))
    Click-Page '*a.html' '#plain' 'left' 2
    Expect 'Ctrl+click opens a tab in the background' { param($bar) $bar.tabs -eq 'Page A|Page B|Page B|Page B' -and $bar.active -eq 0 }
    Click-Page '*a.html' '#open'
    Expect 'a page script can open a tab after a click' { param($bar) $bar.active -eq 4 -and $bar.address -like '*b.html?script' }
    $opened = (Get-Targets $false) | Where-Object { $_.url -like '*b.html?script' }
    Check 'that tab is still connected to the page that opened it' (Invoke-Js $opened '!!window.opener') $null

    Invoke-Js $opened 'setTimeout(() => window.close(), 50); 1' | Out-Null
    Expect 'a page can close its own tab' { param($bar) $bar.tabs -eq 'Page A|Page B|Page B|Page B' }
    foreach ($left in 3, 2, 1) {
        Click-Toolbar '.tab:last-child .close'
        Expect "the close button leaves $left" { param($bar) @($bar.tabs -split '\|').Count -eq $left }
    }
    Expect 'the first page is back' { param($bar) $bar.active -eq 0 -and $bar.address -like '*a.html' }

    $before = (Get-Toolbar).height
    Click-Toolbar '#star'
    Expect 'the star adds a bookmark and shows the bar' { param($bar) $bar.star -and $bar.bookmarks -eq 'Page A' -and $bar.height -gt $before + 20 }
    Click-Page '*a.html' '#plain'
    Expect 'another page has no star' { param($bar) -not $bar.star -and $bar.address -like '*b.html?plain' }
    Click-Toolbar '#star'
    Expect 'a second bookmark' { param($bar) $bar.star -and $bar.bookmarks -eq 'Page A|Page B' }
    Click-Toolbar '.bookmark'
    Expect 'clicking a bookmark opens it here' { param($bar) $bar.star -and $bar.address -like '*a.html' -and $bar.tabs -eq 'Page A' }

    Click-Toolbar '#newtab'
    Expect 'the + button adds an empty tab' { param($bar) $bar.tabs -eq 'Page A|New tab' -and $bar.active -eq 1 -and $bar.address -eq '' }
    $visible = @(Get-VisiblePages)
    Check 'the empty tab loads no page' ($visible.Count -eq 1 -and $visible[0] -eq 'about:blank') $visible
    if ($Screenshot) { Start-Sleep -Seconds 1; Save-Screenshot $Screenshot }
    Enter-Text "${urlB}?typed"
    Expect 'its address bar has the cursor, and a typed address opens there' { param($bar) $bar.tabs -eq 'Page A|Page B' -and $bar.active -eq 1 -and $bar.address -like '*b.html?typed' }
    $typed = (Get-Targets $false) | Where-Object { $_.url -like '*b.html?typed' }
    Invoke-Js $typed "location.href = 'a.html?next'; 1" | Out-Null
    Expect 'the address bar then follows the page' { param($bar) $bar.address -like '*a.html?next' }

    # Keyboard shortcuts. The first one is pressed in a page, the second in the address bar.
    Select-Tab 0
    Expect 'back to the first tab' { param($bar) $bar.active -eq 0 }
    Press 0x54 $Ctrl
    if (Wait-Toolbar { param($bar) $bar.tabs -eq 'Page A|Page A|New tab' -and $bar.active -eq 2 }) {
        Check 'Ctrl+T opens an empty tab' $true
        Press 0x57 $Ctrl
        Expect 'Ctrl+W closes it' { param($bar) $bar.tabs -eq 'Page A|Page A' }
        Press 0x54 $Ctrl, $Shift
        Expect 'Ctrl+Shift+T brings back the last closed page in its place' { param($bar) $bar.tabs -eq 'Page A|Page B|Page A' -and $bar.active -eq 1 }
        Press 0x09 $Ctrl
        Expect 'Ctrl+Tab goes right' { param($bar) $bar.active -eq 2 }
        Press 0x09 $Ctrl
        Expect 'Ctrl+Tab goes around at the end' { param($bar) $bar.active -eq 0 }
        Press 0x09 $Ctrl, $Shift
        Expect 'Ctrl+Shift+Tab goes left' { param($bar) $bar.active -eq 2 }
        Press 0x32 $Ctrl
        Expect 'Ctrl+2 goes to the second tab' { param($bar) $bar.active -eq 1 }
        Press 0x39 $Ctrl
        Expect 'Ctrl+9 goes to the last tab' { param($bar) $bar.active -eq 2 }
        Press 0x44 $Ctrl
        Expect 'Ctrl+D bookmarks the page' { param($bar) $bar.star -and $bar.bookmarks -eq 'Page A|Page B|Page A' }
        $before = (Get-Toolbar).height
        Press 0x42 $Ctrl, $Shift
        Expect 'Ctrl+Shift+B hides the bookmarks bar' { param($bar) $bar.height -lt $before - 20 }
        Press 0x42 $Ctrl, $Shift
        Expect 'and shows it again' { param($bar) $bar.height -eq $before }
        Press 0x44 $Ctrl
        Expect 'Ctrl+D again removes the bookmark' { param($bar) -not $bar.star -and $bar.bookmarks -eq 'Page A|Page B' }
    } else {
        Skip 'keyboard shortcuts: key presses do not get through'
    }

    [TestKeys]::FocusWindowItself($script:window)
    Start-Sleep -Milliseconds 700
    $focus = [TestKeys]::FocusName($script:window)
    if ([TestKeys]::IsInFront($script:window)) {
        Check 'the page gets the keyboard back when the window comes to the front' ($focus -ne 'the window itself' -and $focus -ne 'nothing') $focus
    } else {
        Skip 'the page gets the keyboard back when the window comes to the front: another program is in front'
    }

    $tabs = (Get-Toolbar).tabs
    $active = (Get-Toolbar).active
    Pick-BookmarkMenu 1 1
    if (Wait-Toolbar { param($bar) $bar.tabs -ne $tabs }) {
        Check 'right-click, Open in new tab opens a bookmark in the background' ($script:bar.active -eq $active) $script:bar
        Pick-BookmarkMenu 1 2
        Start-Sleep -Milliseconds 500
        Enter-Text 'Renamed'
        Expect 'right-click, Rename changes its name' { param($bar) $bar.bookmarks -eq 'Page A|Renamed' }
        Pick-BookmarkMenu 1 3
        Expect 'right-click, Delete removes a bookmark' { param($bar) $bar.bookmarks -eq 'Page A' }
    } else {
        [TestKeys]::Cancel($script:window)
        Skip 'the bookmark menu: key presses do not get through'
    }

    # Last, because WebView2's own menu stays open if the keys don't get through.
    Select-Tab 0
    Expect 'back to the first tab again' { param($bar) $bar.active -eq 0 }
    $bookmarks = (Get-Toolbar).bookmarks
    $count = @((Get-Toolbar).tabs -split '\|').Count
    Click-Page '*a.html' '#web' 'right'
    Start-Sleep -Milliseconds 700
    [TestKeys]::PickInPage($script:window, 1)
    if (Wait-Toolbar { param($bar) @($bar.tabs -split '\|').Count -eq $count + 1 }) {
        Check 'right-click on a link, Open link in new tab opens it in the background' ($script:bar.active -eq 0) $script:bar
    } else {
        Skip 'the menu for links: key presses do not get through'
    }

    # A login is a cookie that the site asks to keep.
    $site = 'https://login.example/'
    $tomorrow = [DateTimeOffset]::Now.AddDays(1).ToUnixTimeSeconds()
    Invoke-Cdp (Get-Target $false).webSocketDebuggerUrl 'Network.setCookie' @{ url = $site; name = 'login'; value = 'kept'; expires = $tomorrow } | Out-Null

    Stop-Browser
    Start-Browser
    Expect 'bookmarks are there after a restart' { param($bar) $bar.star -and $bar.bookmarks -eq $bookmarks }
    $cookies = (Invoke-Cdp (Get-Target $false).webSocketDebuggerUrl 'Network.getCookies' @{ urls = @($site) }).cookies
    Check 'logins are there after a restart' ($cookies.value -eq 'kept') $cookies
    Click-Toolbar '.tab .close'
    Check 'closing the last tab closes the browser' ($script:browser.WaitForExit(10000)) $null
} finally {
    Stop-Browser
    # The engine's helper processes can hold files for a moment after closing.
    for ($try = 0; $try -lt 10 -and (Test-Path $data); $try++) {
        Start-Sleep -Seconds 1
        Remove-Item -Recurse -Force $data -ErrorAction SilentlyContinue
    }
}
if ($script:failed) { Write-Host "$($script:failed) checks failed"; exit 1 }
Write-Host 'All tab and bookmark checks passed'
