"""check-on-pc.py <program> <folder for results> [part ...]: how TyTon does with real websites.

Starts the program with an empty profile and without sound, puts its window behind all others, and writes
results.json and pictures into the folder. Parts: lists, requests, youtube, twitch, protected, pages, films, memory;
without any part: all of these. "films" needs the folder "films" beside this script (tools/make-films.sh). "account" says what each process holds its memory for. "front" as well keeps the
window in front, for measuring how much work drawing is.
Needs connection.py beside it, and nothing else.
"""

import base64
import ctypes
import http.server
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from connection import Connection  # noqa: E402

PREFS = {
    "marionette.port": 0,
    "remote.prefs.recommended": False,  # keeps TyTon's own settings
    "media.volume_scale": "0.0",
    "media.autoplay.default": 0,
    "browser.dom.window.dump.enabled": True,
    "devtools.console.stdout.chrome": True,
    # The engine stops drawing a window that others cover; this check goes on behind them.
    "widget.windows.window_occlusion_tracking.enabled": False,
}
YOUTUBE = "https://www.youtube.com/watch?v=aqz-KE-bpKQ"
TWITCH = "https://www.twitch.tv/directory/all?sort=VIEWER_COUNT"
PAGES = {
    "wikipedia": "https://en.wikipedia.org/wiki/Firefox",
    "news": "https://www.cnn.com/",
    "blocker-test": "https://adblock.turtlecute.org/",
}
# What must not load, and one address that must.
REQUESTS = [
    "https://securepubads.g.doubleclick.net/tag/js/gpt.js",
    "https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js",
    "https://www.googletagmanager.com/gtm.js?id=GTM-ABC123",
    "https://www.google-analytics.com/analytics.js",
    "https://static.ads-twitter.com/uwt.js",
    "https://cdn.taboola.com/libtrc/test/loader.js",
    "https://c.amazon-adsystem.com/aax2/apstag.js",
    "https://cdnjs.cloudflare.com/ajax/libs/jquery/3.7.1/jquery.min.js",
]

# Codecs of the films that a page sends to the engine piece by piece, as media servers' pages do.
CODECS = {"h264": "avc1.640028", "hevc": "hvc1.2.4.L150.90", "av1": "av01.0.12M.10"}
FILM = """<!doctype html><title>Film</title><video autoplay muted style="width: 100%"></video><script>
const [name, codec] = decodeURIComponent(location.search.slice(1)).split("&");
const video = document.querySelector("video");
const strip = new OffscreenCanvas(12, 1).getContext("2d", { willReadFrequently: true });
window.seen = [];
// Every picture has its number in 12 black or white fields along its upper edge.
function look(now, { mediaTime }) {
  strip.drawImage(video, 0, 0, video.videoWidth, video.videoWidth / 24, 0, 0, 12, 1);
  const { data } = strip.getImageData(0, 0, 12, 1);
  let number = 0;
  for (let field = 0; field < 12; field++) { number += data[4 * field] > 127 ? 1 << field : 0; }
  seen.push([number, mediaTime]);
  video.requestVideoFrameCallback(look);
}
video.requestVideoFrameCallback(look);
if (codec) {
  const source = new MediaSource();
  source.onsourceopen = async () => {
    const buffer = source.addSourceBuffer(`video/mp4; codecs="${codec},mp4a.40.2"`);
    buffer.onupdateend = () => source.readyState === "open" && source.endOfStream();
    buffer.appendBuffer(await (await fetch(name)).arrayBuffer());
  };
  video.src = URL.createObjectURL(source);
} else {
  video.src = name;
}
</script>"""


class Program(Connection):
    patience = 30  # seconds for closing

    def __init__(self, path, folder, prefs=None, profile=None):
        """With a copy of `profile`, or an empty one."""
        self.path = path
        self.folder = folder
        self.profile = tempfile.mkdtemp(prefix="profile-", dir=folder)
        if profile:
            shutil.copytree(profile, self.profile, dirs_exist_ok=True)
        with open(os.path.join(self.profile, "user.js"), "w") as file:
            for name, value in {**PREFS, **(prefs or {})}.items():
                file.write(f"user_pref({json.dumps(name)}, {json.dumps(value)});\n")
        self.log_path = os.path.join(folder, "log.txt")
        self.log = open(self.log_path, "w")
        self.began = time.time()
        beside = os.path.dirname(path)
        mixed = ["-app", os.path.join(beside, "application.ini")] if os.path.exists(os.path.join(beside, "stand-ins.json")) else []  # see mix.py
        self.program = subprocess.Popen(
            [path, *mixed, "--marionette", "--no-remote", "--profile", self.profile],
            # A new TyTon takes over the bookmarks of the one that is installed, from there: these tests leave them alone.
            env={**os.environ, "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1", "LOCALAPPDATA": os.path.join(folder, "nobody")},
            stdout=self.log, stderr=self.log)
        active = os.path.join(self.profile, "MarionetteActivePort")
        self.wait(lambda: os.path.exists(active) and open(active).read().strip(), "the test connection", 60)
        self.connect(int(open(active).read()))
        self.wait_ready()

    def wait_ready(self):
        self.wait_js("!!tyton?.tabs?.active", seconds=30)

    def log_text(self):
        with open(self.log_path, errors="replace") as file:
            return file.read()

    @property
    def handle(self):
        """Windows' number for the window."""
        return ctypes.c_void_p(int(self.value("""window.docShell.treeOwner.QueryInterface(Ci.nsIInterfaceRequestor)
                                                       .getInterface(Ci.nsIBaseWindow).nativeHandle"""), 16))

    def place(self, in_front, small=False):
        """`small`: in the corner of the screen, out of the way of whoever works at the PC."""
        if os.name == "nt":
            user32 = ctypes.windll.user32
            user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            box = (user32.GetSystemMetrics(0) - 1280, user32.GetSystemMetrics(1) - 960, 1280, 900) if small else (0, 0, 1920, 1080)
            user32.SetWindowPos(self.handle, ctypes.c_void_p(-1 if in_front else 1), *box,
                                0x50 if small or not in_front else 0x40)  # 0x10: without making it the active window
            time.sleep(1)

    def picture(self, name):
        data = self.command("WebDriver:TakeScreenshot", {"full": False})
        with open(os.path.join(self.folder, name + ".png"), "wb") as file:
            file.write(base64.b64decode(data))

    def open(self, url, seconds=30):
        self.js("tyton.tabs.load(tyton.tabs.active, args[0]);", url)
        began = time.time()
        time.sleep(0.5)
        try:
            self.wait_js("!tyton.tabs.active.loading", seconds=seconds)
        except TimeoutError:
            return f"still loading after {seconds} s"
        return round(time.time() - began, 1)

    def blocked(self):
        return self.js("""
          const { Shield } = ChromeUtils.importESModule("resource://tyton/modules/Shield.sys.mjs");
          return Shield.blockedIn(tyton.tabs.active);""")

    def video(self):
        """What the page's video says about itself."""
        found = self.in_page("""(() => {
          const video = [...document.querySelectorAll("video")].find(one => one.videoWidth) ?? document.querySelector("video");
          if (!video) { return null; }
          const { totalVideoFrames, droppedVideoFrames } = video.getVideoPlaybackQuality();
          return { time: video.currentTime, paused: video.paused, size: video.videoWidth + "x" + video.videoHeight,
                   frames: totalVideoFrames, dropped: droppedVideoFrames, error: video.error?.message ?? null };
        })()""")
        return found

    def decoder(self):
        return self.in_page("""(async () => {
          const video = [...content.document.querySelectorAll("video")].find(one => one.videoWidth);
          const { decoder } = await video.mozRequestDebugInfo();
          const reader = decoder.reader;
          return { type: reader.videoType, name: reader.videoDecoderName, rate: reader.videoRate,
                   onGraphicsCard: reader.videoHardwareAccelerated, skipped: reader.videoNumSamplesSkippedTotal };
        })()""", as_engine=True)

    def watch(self, seconds):
        """Plays for a while: how far it got, and what was lost on the way."""
        before, began = self.video(), time.time()
        time.sleep(seconds)
        after, took = self.video(), time.time() - began
        return {
            "watched seconds": round(took, 1), "played seconds": round(after["time"] - before["time"], 1),
            "size": after["size"], "frames per second": round((after["frames"] - before["frames"]) / took, 1),
            "dropped frames": after["dropped"] - before["dropped"], "error": after["error"],
        }

    def quit(self, keep=None):
        """Closes the program. Its profile goes away, or to the folder `keep`."""
        began = time.time()
        try:
            self.js("window.setTimeout(() => Services.startup.quit(Ci.nsIAppStartup.eAttemptQuit), 100);")
            code = self.program.wait(self.patience)
            result = {"exit code": code, "seconds": round(time.time() - began, 1)}
        except Exception as error:
            self.program.kill()
            result = f"had to be stopped: {error}"
        self.log.close()
        time.sleep(1)
        if keep:
            shutil.copytree(self.profile, keep, dirs_exist_ok=True, ignore=shutil.ignore_patterns("lock", "parent.lock", "MarionetteActivePort"))
        shutil.rmtree(self.profile, ignore_errors=True)
        return result


def lists(browser):
    """The ad blocker gets its lists at the first start."""
    try:
        browser.wait(lambda: browser.js("""
          return ChromeUtils.importESModule("resource://tyton/modules/Shield.sys.mjs").Shield.isOn;"""), "the lists", 120)
    finally:
        folder = os.path.join(browser.profile, "shield")
        sizes = {os.path.relpath(os.path.join(where, name), folder).replace("\\", "/"): os.path.getsize(os.path.join(where, name))
                 for where, _, names in os.walk(folder) for name in names}
    return {"seconds after the start": round(time.time() - browser.began, 1), "files": sizes}


def requests(browser):
    browser.open("https://example.com/")
    result = {}
    for url in REQUESTS:
        result[url] = browser.in_page("""new Promise(answer => {
          const script = document.createElement("script");
          script.src = %s;
          script.onload = () => answer("loaded, " + (performance.getEntriesByName(script.src).at(-1)?.decodedBodySize ?? "?") + " bytes");
          script.onerror = () => answer("not loaded");
          document.head.append(script);
          setTimeout(() => answer("no answer in 10 s"), 10000);
        })""" % json.dumps(url))
    result["what googletag is"] = browser.in_page("typeof googletag === 'undefined' ? null : Object.keys(googletag).slice(0, 12).join(' ')")
    result["blocked"] = browser.blocked()
    return result


def youtube(browser):
    result = {"loaded after": browser.open(YOUTUBE)}
    began = time.time()
    playing = lambda: (browser.video() or {}).get("time", 0) > 1  # noqa: E731
    browser.wait(playing, "the video to play", 40)
    result["playing after"] = round(time.time() - began, 1)
    result["ad showing"] = browser.in_page("!!document.querySelector('.ad-showing')")
    result["ads in the page's data"] = browser.in_page("""(() => {
      const data = window.ytInitialPlayerResponse ?? {};
      return [data.adPlacements, data.adSlots, data.playerAds].map(one => one?.length ?? 0).join(" ");
    })()""")
    result["qualities"] = browser.in_page("document.querySelector('#movie_player').getAvailableQualityLevels()")
    result["at first"] = browser.video()
    browser.in_page("document.querySelector('#movie_player').setPlaybackQualityRange('hd2160', 'hd2160')")
    time.sleep(10)
    result["quality"] = browser.in_page("document.querySelector('#movie_player').getPlaybackQuality()")
    result["watching"] = browser.watch(20)
    result["decoder"] = browser.decoder()
    result["ad showing later"] = browser.in_page("!!document.querySelector('.ad-showing')")
    result["blocked"] = browser.blocked()
    browser.picture("youtube")
    return result


def twitch(browser):
    result = {"loaded after": browser.open(TWITCH)}
    links = """[...document.querySelectorAll('a[data-a-target="preview-card-image-link"]')].map(one => one.href).slice(0, 4)"""
    channels = browser.wait(lambda: browser.in_page(links), "live channels", 40)
    result["channels found"] = len(channels)
    for channel in channels:
        browser.open(channel)
        try:
            browser.wait(lambda: (browser.video() or {}).get("time", 0) > 1, "the stream to play", 40)
        except TimeoutError as error:
            result["did not play"] = str(error)
            browser.picture("twitch-not-playing")
            continue
        time.sleep(15)
        result["channel"] = channel
        result["watching"] = browser.watch(20)
        result["decoder"] = browser.decoder()
        result["chat lines"] = browser.in_page("document.querySelectorAll('.chat-line__message').length")
        result["messages on the page"] = browser.in_page(
            """[...document.querySelectorAll('[data-a-target="player-overlay-content-gate"], [role="alert"]')].map(one => one.textContent.slice(0, 200))""")
        break
    result["blocked"] = browser.blocked()
    browser.picture("twitch")
    return result


def protected(browser):
    """Video that only plays with Google's Widevine, which the engine fetches when a page asks for it."""
    result = {"loaded after": browser.open("https://reference.dashif.org/dash.js/latest/samples/drm/widevine.html")}
    try:
        browser.wait(lambda: (browser.video() or {}).get("time", 0) > 1, "the protected video to play", 90)
        result["watching"] = browser.watch(8)
    finally:
        folder = os.path.join(browser.profile, "gmp-widevinecdm")
        result["plug-in"] = os.listdir(folder) if os.path.isdir(folder) else None
        browser.picture("protected")
        print(json.dumps(result), flush=True)
    return result


def pages(browser):
    result = {}
    for name, url in PAGES.items():
        loaded = browser.open(url)
        time.sleep(6)
        result[name] = {"loaded after": loaded, "title": browser.value("tyton.tabs.active.title"), "blocked": browser.blocked()}
        browser.picture(name)
        if name == "blocker-test":
            time.sleep(10)
            result[name]["text"] = browser.in_page("document.body.innerText.replace(/\\s+/g, ' ').slice(0, 400)")
            browser.picture(name)
    return result


class FilmServer(http.server.SimpleHTTPRequestHandler):
    extensions_map = {".mp4": "video/mp4", ".mkv": "video/x-matroska"}

    def do_GET(self):
        if not self.path.startswith("/?"):
            super().do_GET()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(FILM.encode())

    def log_message(self, *_):
        pass


FILMS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "films")


def film_server():
    """The address of a media server with the films."""
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *all: FilmServer(*all, directory=FILMS))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/"


def films(browser):
    """Films as from a media server at home: do all pictures arrive, in the right order, and from the graphics card?"""
    server, result = film_server(), {}
    for name in sorted(os.listdir(FILMS)):
        for way in ("whole", "in pieces") if name.endswith(".mp4") else ("whole",):
            codec = "&" + CODECS[name.split("-")[0]] if way == "in pieces" else ""
            browser.open(f"{server}?{name}{codec}")
            time.sleep(10)
            seen, video = json.loads(browser.in_page("JSON.stringify(window.seen)")), browser.video()
            ahead = [number - round(at * 24) for number, at in seen]
            result[f"{name}, {way}"] = {
                "pictures looked at": len(seen),
                "went backwards": sum(next_one < one for (one, _), (next_one, _) in zip(seen, seen[1:])),
                # A page may get to see the picture before the one it was called for.
                "not the one for its time": sum(abs(one - max(set(ahead), key=ahead.count)) > 1 for one in ahead),
                # From the first picture to the last: [how many pictures ahead of its time, for how many in a row].
                "ahead": [[one, len(list(row))] for one, row in itertools.groupby(ahead)][:40],
                **video, "decoder": browser.decoder() if video["frames"] else None,
            }
            print(name, way, json.dumps(result[f"{name}, {way}"]), flush=True)
    return result


def memory(browser):
    """Private memory that is in use (what the task manager shows), per process, in MB."""
    browser.open(PAGES["wikipedia"])
    time.sleep(10)
    if os.name != "nt":
        return None
    command = """$all = Get-CimInstance Win32_Process -Filter "Name='%s'" | Where-Object { $_.ExecutablePath -eq '%s' };
      $used = @{}; Get-CimInstance Win32_PerfRawData_PerfProc_Process | ForEach-Object { $used[[int]$_.IDProcess] = $_.WorkingSetPrivate };
      $all | ForEach-Object { "$([math]::Round($used[[int]$_.ProcessId] / 1MB, 1)) $(($_.CommandLine -split ' ')[-1])" }
    """ % (os.path.basename(browser.path), browser.path)
    lines = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True).stdout.split("\n")
    processes = [line.strip() for line in lines if line.strip()]
    return {"processes": processes, "sum": round(sum(float(line.split()[0]) for line in processes), 1)}


def account(browser):
    """What the engine says it holds memory for with one page open."""
    browser.open(PAGES["wikipedia"])
    time.sleep(15)
    return held(browser)


TOTALS = ("private", "resident-unique", "heap-allocated", "resident", "gpu-committed", "gpu-dedicated", "gpu-shared")


def held(browser, least=0.3):
    """What the engine says it holds memory for, per process, in MB."""
    reports = json.loads(browser.js("""
      const manager = Cc["@mozilla.org/memory-reporter-manager;1"].getService(Ci.nsIMemoryReporterManager);
      const found = [];
      await new Promise(resolve => manager.getReports((process, path, kind, units, amount) => {
        if (units === Ci.nsIMemoryReporter.UNITS_BYTES) { found.push([process || "main", path, kind, amount]); }
      }, null, resolve, null, false));
      return JSON.stringify(found);"""))
    result = {}
    for process in sorted({process for process, *_ in reports}):
        groups, known, totals = {}, 0, {}
        for _, path, kind, amount in (report for report in reports if report[0] == process):
            if path.startswith("explicit/"):
                known += amount if kind == 1 else 0  # nsIMemoryReporter.KIND_HEAP
                name = "/".join(path.split("/")[1:4])[:100]
                groups[name] = groups.get(name, 0) + amount
            elif "/" not in path:
                totals[path] = totals.get(path, 0) + amount
        groups["(not explained)"] = totals.get("heap-allocated", 0) - known
        result[process[:80]] = {
            "in all": {name: round(totals[name] / 1e6, 1) for name in TOTALS if name in totals},
            **{name: round(amount / 1e6, 1) for name, amount in sorted(groups.items(), key=lambda one: -one[1]) if amount >= least * 1e6},
        }
    return result


def main():
    program, folder, *parts = sys.argv[1:]
    in_front = "front" in parts
    parts = [part for part in parts if part != "front"]
    os.makedirs(folder, exist_ok=True)
    browser = Program(os.path.abspath(program), os.path.abspath(folder))
    results = {"window after": round(time.time() - browser.began, 1)}
    try:
        browser.place(in_front)
        for part in parts or ["lists", "requests", "youtube", "twitch", "protected", "pages", "films", "memory"]:
            began = time.time()
            try:
                results[part] = globals()[part](browser)
            except Exception as error:
                results[part] = {"failed": str(error)[:1200], "where": traceback.format_exc()[-500:]}
                try:
                    browser.picture(part + "-failed")
                except Exception:
                    pass
            print(part, round(time.time() - began), "s", flush=True)
            if browser.program.poll() is not None:
                results["stopped by itself"] = browser.program.returncode
                break
    finally:
        results["end"] = browser.quit()
        with open(browser.log_path, errors="replace") as file:
            lines = file.read().splitlines()
        results["errors"] = sorted({line[:300] for line in lines if "error" in line.lower() or "Failed to load" in line})[:40]
        with open(os.path.join(folder, "results.json"), "w", encoding="utf-8") as file:
            json.dump(results, file, indent=1)
    print(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
