# TyTon Browser

A lightweight personal web browser for Windows. Since version 0.5.0 it is built on Gecko, the
open-source engine that Mozilla makes for Firefox, slimmed down and with a window, an ad blocker
and an updater of its own. Versions up to 0.4 used Microsoft's WebView2.

TyTon Browser is a separate project. It isn't made, supported or endorsed by Mozilla or by the
Tor Project.

![TyTon Browser's dark window with one tab open on NASA's Earth page. The shield button beside the address bar shows 3 blocked requests.](docs/screenshot.png)

## Get it

**[Download the installer](https://github.com/TyTonTech/tyton-browser/releases/latest/download/TyTon-Browser-Setup.exe)**
and open it. It needs 64-bit Windows and no administrator rights, and from then on the browser
updates itself.

Installing it again repairs the program and keeps your logins and bookmarks. Uninstalling it,
from Windows' list of installed apps, keeps them as well. To remove your data too, delete
`%APPDATA%\TyTon` and `%LOCALAPPDATA%\TyTon` afterwards.

> [!NOTE]
> **This app is not signed, so Windows will show a SmartScreen pop-up.** The first time you open
> the installer, you will probably see "Windows protected your PC". That is because Windows
> doesn't know who made the app, not because it found something harmful. If you downloaded it
> from this page and want to run it, click **More info**, then **Run anyway**. Your web browser
> may also warn you about the download. If you would rather not, you can read the code and build
> it yourself.

### Coming from version 0.4

The browser updates itself to the new one. Your bookmarks come along. Logins can't be moved
between the two engines, so you have to **sign in to your websites again**. The data of the old
version stays in `%LOCALAPPDATA%\PersonalBrowser` until you delete it.

## What it does

- **Tabs** that you can drag, reopen and move through with the keyboard. A tab that is out of
  sight gives memory back after a few seconds, and one that wasn't used for an hour goes to sleep
  and gives back all of it, unless it still plays, records or holds something you typed.
- **Built-in ad and tracker blocker**, inside the engine (below).
- **Built-in VPN** for single tabs, free and without an account, over the Tor network (below).
- **Video**: YouTube, Twitch, 4K, HDR and HEVC where the graphics card supports them,
  protected video (Widevine), and a small window that stays in front while you do something else.
- **Bookmarks bar** with each website's icon, and an address bar that suggests pages you visited.
  What you type there isn't sent anywhere until you press Enter.
- **Passwords**: it offers to save them, keeps them encrypted and fills them in. The menu button's
  *Import passwords* takes over those of another browser from the CSV file that it exports.
- **Downloads** list, printing, PDF files with search, spell checking, find on page, page zoom,
  picture and page saving, developer tools.
- **Permissions**: camera, microphone, screen, location and notifications are asked for in the
  window. A right-click on the shield button shows and changes what a website may do.
- **Warnings** before websites that spread malware or steal logins, from public lists that are
  kept on your PC. The pages you visit aren't sent to anyone for this check.
- **After a crash or an update** the open tabs come back.
- **No telemetry.** Usage reports to Mozilla or to us aren't sent.

| Shortcut | |
| --- | --- |
| Ctrl+T, Ctrl+W, Ctrl+Shift+T | New tab, close it, open it again |
| Ctrl+N | New window |
| Ctrl+Tab, Ctrl+Shift+Tab, Ctrl+1 to Ctrl+8, Ctrl+9 | Next and previous tab, tab by position, last tab |
| Ctrl+L, Alt+D or F6 | Address bar |
| Alt+Left, Alt+Right, Alt+Home | Back, forward, home |
| F5, Ctrl+F5 | Reload, reload without what is stored |
| Ctrl+D, Ctrl+Shift+B | Bookmark the page, show or hide the bookmarks bar |
| Ctrl+F, Ctrl+P, Ctrl+S, Ctrl+J | Find, print, save, downloads |
| Ctrl+Shift+] | Video in a small window |
| Ctrl with +, - or 0 | Zoom |
| F11, F12 | Whole screen, developer tools |

## Know before you use it

- It is a personal project. Nobody has audited its security, and bigger browsers have teams for
  that. If security matters most to you, use one of those.
- Security fixes for the engine come from Mozilla and reach you with a new version of TyTon, so
  later than they reach Firefox.
- The program isn't signed. Updates come from this repository and are checked against GitHub's
  checksum, so they are as safe as the GitHub account that publishes them. Small updates, which
  only change the window, are also signed with a key that isn't on GitHub.
- Netflix and other services may refuse a browser that they don't know.
- Its warnings come from public lists. It doesn't use Google Safe Browsing or Microsoft's
  SmartScreen for websites.
- It has no extensions, no sync between devices and no private windows, and no pages yet for the
  history and the saved passwords.

## Updates

The browser looks at this repository's newest release while it runs. A newer version is
downloaded, checked against the SHA-256 checksum that GitHub lists for it, and put beside the
running one. A button in the toolbar then offers to restart with the same tabs. Without a click,
the new version runs the next time the browser is opened.

## Ad blocker

It uses the lists that uBlock Origin turns on by default (uBlock filters, privacy, quick fixes,
unbreak and badware, EasyList, EasyPrivacy and Peter Lowe's list) and keeps them fresh by itself.

- Ad and tracker requests are refused before they load. Some get a harmless stand-in instead, so
  that the page doesn't break.
- Leftover ad boxes are hidden, and uBlock Origin's site scripts (the ones that remove YouTube's
  video ads, for example) run before the page's own scripts.
- The shield button right of the address bar shows how much was blocked on the page. Click it to
  turn blocking off for that site, and again to turn it back on.

Twitch puts its ads inside the video stream itself, so blocking requests can't remove them.

## VPN

The key button beside the shield sends one tab through the [Tor network](https://www.torproject.org),
which is run by volunteers around the world. Websites in that tab then see an address of that network
instead of yours. It is off at first, and all other tabs keep their full speed.

- The first use downloads a small program (5 MB) from this repository's releases. TyTon only runs it
  if its checksum is the one that it knows.
- **If the connection breaks, the tab stops loading** instead of going on with your own address.
- Calls (WebRTC) don't work in a VPN tab, because they could give your address away.
- It is slower than a normal tab, and some websites refuse visitors from Tor or ask them for more checks.
- It only covers the tab. Other programs, the browser's own updates and the ad blocker's lists don't
  go through it. It isn't meant for torrents, which overload the network.
- It hides your address, but **it doesn't make you anonymous**. A website can still recognize the
  browser, or you when you sign in. If you need to be anonymous, use
  [Tor Browser](https://www.torproject.org/download/).

This product is produced independently from the Tor® anonymity software and carries no guarantee
from [The Tor Project](https://www.torproject.org) about quality, suitability or anything else.

## What is where

- `tyton/` is the browser on top of the engine: `window/` (the window and its helpers in pages),
  `shield/` (the ad blocker, in Rust), `config/` (how the engine is built, and what is left out
  of it), `branding/` and `installer/` (which files belong to the finished program).
- `patches/engine.patch` holds TyTon's changes to the engine's own files.
- `launcher/` is `tyton-browser.exe`, in Rust. It starts the newest version and brings updates in.
- `vpn/` is `tyton-vpn.exe`, in Rust. It connects VPN tabs to the Tor network, with the Tor Project's
  [Arti](https://gitlab.torproject.org/tpo/core/arti).
- `installer/` makes the installer, with [Inno Setup](https://jrsoftware.org/isinfo.php).
- `tests/` drives the finished browser with a real mouse and keyboard.
- `tools/` builds, checks and measures.

## Build it

The engine's source isn't in this repository. TyTon 0.5.5 is made from Firefox 162.0.2, tag
[`FIREFOX_162_0_2_RELEASE`](https://github.com/mozilla-firefox/firefox/tree/FIREFOX_162_0_2_RELEASE).

1. Get what [Mozilla's guide for Windows](https://firefox-source-docs.mozilla.org/setup/windows_build.html)
   asks for, and that source.
2. Apply `patches/engine.patch` to it with `git apply`, and copy `tyton/` into it, beside `browser/`.
3. Build it with `MOZCONFIG` set to one of the `tyton/config/mozconfig-windows-*` files
   (`./mach build`, then `./mach package`). `tools/build-tyton.ps1` does that with the folders of
   the PC that makes the releases.
4. `tools/make-release.ps1` makes the three files of a release out of the result.

If only the window changed (`tyton/window`), no build is needed. `tools/make-small-update.py` puts
the new files into the last built engine, and `make-release.ps1 -Small` makes a release with a
small update in it, which browsers with that engine fetch instead of the whole version. Small
updates are signed with a key that isn't in this repository; `launcher/src/update-key.pub` is
its other half. If such an update never gets as far as looking for the next one, the starter goes
back to the version before.

A release is also tuned with a recording of the browser at work: `tools/record-profile.py`. Some
scripts contain the folders of the computers they were written for.

`cargo build --release` in `vpn/` builds the VPN's program. Its address and checksum are in the setting
`tyton.vpn.program` (`tyton/window/defaults/preferences/tyton.js`), so each version of TyTon takes only
the one that it was made with.

`cargo test` in `launcher/` tests the starter, in `vpn/` the VPN's program, `tools/test-shield.sh` the ad blocker, and
`tests/run.sh` the window.

## License

TyTon Browser as a whole is under the [GPL-3.0](LICENSE), because uBlock Origin's scripts
(`tyton/shield/stand-ins.json`, made by `tools/build_ubo_resources.py`) are part of it.

The engine is made by Mozilla and its contributors and is under the
[Mozilla Public License 2.0](https://www.mozilla.org/MPL/2.0/). So are TyTon's changes to it
(`patches/engine.patch`) and the files in `tyton/` that say so. Other parts of the engine have
licenses of their own, which `about:license` in the browser lists.

The VPN's program contains Arti and other packages, whose licenses are in
[`vpn/THIRD-PARTY.txt`](vpn/THIRD-PARTY.txt).

Firefox and Mozilla are trademarks of the Mozilla Foundation.
