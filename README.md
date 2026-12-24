# TyTon Browser

A lightweight personal web browser for Windows, written in Rust. Pages are drawn by
Microsoft's WebView2 engine (the same engine as Edge, already installed on Windows 10/11),
driven through the [`wry`](https://github.com/tauri-apps/wry) and
[`tao`](https://github.com/tauri-apps/tao) crates.

## Get it

**[Download the installer](https://github.com/TyTonTech/tyton-browser/releases/latest/download/TyTon-Browser-Setup.exe)**
and open it. It needs no administrator rights, and from then on the browser updates itself.

Installing it again repairs the program and keeps your logins and bookmarks. So does uninstalling
it, from Windows' list of installed apps: to remove your data as well, delete
`%LOCALAPPDATA%\PersonalBrowser` afterwards.

Without the installer: download `tyton-browser.exe` from the
[latest release](https://github.com/TyTonTech/tyton-browser/releases/latest), put it in a folder of
its own and open it.

> [!NOTE]
> **This app is not signed, so Windows will show a SmartScreen pop-up.** The first time you open
> the installer, you will probably see "Windows protected your PC". That is because Windows
> doesn't know who made the app, not because it found something harmful. If you downloaded it
> from this page and want to run it, click **More info**, then **Run anyway**. Your web browser
> may also warn you about the download. If you would rather not, you can read the code and build
> it yourself.

## Benchmarks

Lower is better, except for video. Medians of 3 rounds, measured on 23 December 2026 with version
0.4.1, before SmartScreen was turned on.

| Used resources | TyTon Browser | Competitors |
| --- | ---: | ---: |
| Memory, 5 websites open | 1,001 MB | 1,918 MB |
| Memory, empty page | 103 MB | 157 MB |
| Processor time, 5 websites, first 30 s | 13.3 s | 28.9 s |

| Full load, empty cache | TyTon Browser | Competitors |
| --- | ---: | ---: |
| weather.com | 0.42 s | 2.37 s |
| theverge.com | 1.46 s | 5.29 s |
| cnn.com | 1.51 s | 1.54 s |
| wikipedia.org | 0.33 s | 0.33 s |
| youtube.com | 1.79 s | 1.54 s |

| Latency | TyTon Browser | Competitors |
| --- | ---: | ---: |
| First answer from the website, middle of the 5 sites | 133 ms | 104 ms |
| Key press to drawn frame, inside the page | 0.6 ms | 0.7 ms |

| Video, YouTube at 4K 60 | TyTon Browser | Competitors |
| --- | ---: | ---: |
| Resolution | 3840x2160 | 3840x2160 |
| Frames per second | 60 | 60 |
| Dropped frames | 0 | 0 |

How to read these numbers:

- "Competitors" is one popular browser built on Chromium, with default settings and no
  extensions. Others may do better or worse.
- One PC (Core Ultra 7 270K Plus, 32 GB, Radeon RX 7900 XT, Windows 11), with other programs
  running. Websites change all the time, so expect other numbers.
- On theverge.com, one of the competitor's 3 loads wasn't finished after 40 seconds.

## Know before you use it

- It is a personal project. Nobody has audited its security, and bigger browsers have teams for
  that. If security matters most to you, use one of those.
- Pages run in Microsoft's WebView2 engine, which Windows keeps up to date with security fixes.
- The program isn't signed. Updates come from this repository and are checked against GitHub's
  checksum, so they are as safe as the GitHub account that publishes them.
- It has no extensions, password manager, sync between devices or private windows.

## Build it

```
cargo run --release
```

The first build takes a few minutes; later ones are quick. The finished program is
`target\release\tyton-browser.exe`. Give it an address or search to open that first:
`tyton-browser.exe youtube.com`.

## What works

- Tabs: open, close, switch, and drag to reorder. Links that ask for a new window open a tab
  beside their page; middle-click, Ctrl+click or right-click > Open link in new tab opens a
  link in the background. A new tab is empty and loads nothing. Closing the last tab closes
  the browser. Tabs in the background are told to use less memory.
- Bookmarks: the star button adds the page to the bookmarks bar (or removes it). Middle-click
  a bookmark to open it in a new tab, drag it to reorder, right-click it to rename or delete.
- Address bar: type an address (`youtube.com`) or a search (searches go to Google).
- Back, forward, reload/stop and home buttons.
- Fullscreen video: the window goes fullscreen with the video; Esc leaves.
- Logins and cookies are kept between restarts, in `%LOCALAPPDATA%\PersonalBrowser\Profile`.
  It's the same set whichever program opens the browser (see Opened by another app).
- Pop-up windows that sites open for sign-in or pop-out chat. Pop-ups that open without a
  click are refused.
- Tab shortcuts: Ctrl+T new, Ctrl+W close, Ctrl+Shift+T reopen, Ctrl+Tab / Ctrl+Shift+Tab next
  and previous, Ctrl+1 to Ctrl+8 by position, Ctrl+9 last.
- Bookmark shortcuts: Ctrl+D bookmark the page, Ctrl+Shift+B show or hide the bar.
- Other shortcuts: Ctrl+L / Alt+D / F6 address bar, Alt+Left / Alt+Right back and forward,
  F5 reload, Ctrl + / Ctrl - zoom, Ctrl+F find, F12 developer tools.
- Built-in ad and tracker blocker (below).

- Updates itself (below).
- Microsoft's SmartScreen warns about dangerous websites and downloads. To do that, it sends
  Microsoft information about the pages you visit and the files you download.

Bookmarks are kept in `%LOCALAPPDATA%\PersonalBrowser\bookmarks.json`.

Coming next: history, downloads list and sleeping tabs.

The data folder has the browser's first name, Personal Browser, so that renaming the browser
didn't lose anyone's logins.

## Updates

The browser looks at this repository's newest release shortly after it starts, and every 3 hours
while it is open. A newer version is downloaded, checked against the SHA-256 checksum GitHub
lists for it, and put in the program's place. An "Update available" button then appears in the
toolbar: it restarts the browser with the same tabs. Without a click, the new version runs the
next time the browser is opened. Logins, bookmarks and settings are in another folder and aren't touched.

To publish an update, raise `version` in `Cargo.toml`, run `cargo build` so that `Cargo.lock`
follows, and push to `main`. GitHub then runs the tests, builds the program and publishes it as
a release (`.github/workflows/release.yml`). Pushes that leave the version alone are only tested.

A copy in Cargo's `target` folder doesn't update itself, so it can't replace your own build.

## Opened by another app

Windows gives apps from the Store, and others installed as a package such as the Claude desktop
app, a private copy of `%LOCALAPPDATA%`. Programs they start save their files there as well. A
browser window opened that way would have its own logins and bookmarks, which are missing the
next time the browser is opened from the Start menu or the taskbar. So when the browser notices
this, it has Explorer open it instead and quits. The new window has `--reopened` on its command
line.

## Ad blocker

Uses Brave's open-source blocking engine (the [`adblock`](https://crates.io/crates/adblock)
crate) with the lists uBlock Origin turns on by default: uBlock filters, privacy, quick fixes,
unbreak and badware, plus EasyList and EasyPrivacy.

- Ad and tracker requests are refused before they load. Some, such as Google's ad scripts,
  get a harmless stand-in instead so the page doesn't break.
- Site rules hide leftover ad boxes, and uBlock Origin's site scripts (the ones that remove
  YouTube's video ads, for example) run before the page's own scripts.
- The shield button right of the address bar shows how much was blocked on the page. Click it
  to turn blocking off for that site, and again to turn it back on.

Files, all in `%LOCALAPPDATA%\PersonalBrowser`:

- `Filters\` holds the downloaded lists (refreshed every 4 days, in the background) and
  `engine.dat`, the compiled lists, so startup takes milliseconds. Deleting the folder makes
  the browser fetch everything again.
- `adblock-allowlist.txt` lists the sites where blocking is turned off, one per line.

Not done yet: generic "hide this kind of box everywhere" rules (only site rules are applied),
procedural hiding rules (`:has-text()` and similar), and filtering inside pop-up windows.
Twitch puts its ads inside the video stream itself, so blocking requests can't remove them.

### uBlock Origin's scripts

`src/ubo-resources.json` bundles uBlock Origin's scriptlets and stand-in files, which the
lists refer to by name. They are licensed under the GPLv3, like uBlock Origin. To update them:

```
git clone --depth 1 https://github.com/gorhill/uBlock.git ubo
python -I tools/build_ubo_resources.py ubo src/ubo-resources.json
```

The script only reads uBlock Origin's source files; it runs none of them.

## Testing

- `cargo test` runs the address bar, tab order, bookmark, ad blocker and update tests.
- `powershell -ExecutionPolicy Bypass -File tools\check-adblock.ps1` checks the ad blocker
  in the real browser on a YouTube video, with blocking on, turned off for the site, and back
  on. It uses a throwaway data folder and never touches the real profile.
- `powershell -ExecutionPolicy Bypass -File tools\check-tabs.ps1` checks tabs, bookmarks and
  that logins survive a restart, in the real browser on local test pages. It also uses a
  throwaway data folder.
- `tools\measure.ps1` compares memory, CPU and GPU use with a competitor's while both play a video.
- `tools\benchmark.ps1` and `tools\benchmark-pages.ps1` make the numbers under Benchmarks.
- Setting `TYTON_BROWSER_DATA` to a folder makes the browser keep all its data there
  instead of `%LOCALAPPDATA%\PersonalBrowser`.

## Code

- `src/main.rs` starts the browser.
- `src/browser.rs` builds the window, the toolbar and the tabs' pages, and handles their events,
  including routing the page's requests through the ad blocker.
- `src/package.rs` notices when another app's private copy would be used, and has Explorer open
  the browser instead.
- `src/updates.rs` finds, checks and installs new versions (`cargo test`).
- `src/adblock.rs` loads, updates and applies the filter lists (`cargo test`).
- `src/tabs.rs` keeps the order of the tabs and decides which one shows next (`cargo test`).
- `src/bookmarks.rs` keeps the bookmarks and their file (`cargo test`).
- `src/toolbar.html` is the toolbar's look and behaviour.
- `src/address.rs` decides whether address bar text is an address or a search (`cargo test`).
- `assets/icon.ico` is the icon (the TyTon bot), and `build.rs` puts it into the .exe. To change
  it, run `python -I tools/build_icon.py picture.png assets/icon.ico` with a square 1024 px
  picture; the crop positions are at the top of that script.
- `installer/tyton-browser.iss` makes the installer, with [Inno Setup](https://jrsoftware.org/isinfo.php).
- `tools/` holds the test and measuring scripts, and the scripts that bundle uBlock Origin's
  scriptlets and make the icon.

## License

[GPL-3.0](LICENSE), because uBlock Origin's scripts are built into the program.
