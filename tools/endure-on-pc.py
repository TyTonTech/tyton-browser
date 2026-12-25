"""endure-on-pc.py <program> <folder for results> starts [times] | browse [minutes [seed]] | leftovers ... | kinds ...: does TyTon hold out?

starts   starts the program 200 times, four at once, one half with an empty profile and the other half with one that was
         used before, and closes it again. No start may end by itself
browse   for 20 minutes, what somebody does all day: opens real websites, follows links, scrolls, goes back, changes tabs
         and windows, closes them and opens them again, with a video in between. Counts processes that ended by
         themselves and how often the window didn't answer, and says how much memory is left in use when all tabs but one
         were closed, after each round of about four minutes. In the end it is stopped as in a crash, and has to come
         back with all its tabs.
         To try more at the same time: several of these side by side, with a folder and a number (`seed`) of their own
leftovers  opens each of these websites once, one after the other, and closes it again: which of them leave memory behind
         in the main process and in the one that draws? About 10 minutes. Also says what both hold memory for, in the
         beginning and in the end
kinds    the same with pages of its own (kinds.html), each with one kind of content: text, pictures, 3D, each kind of film
         and so on, ten times one after the other. What stays behind once is what the graphics driver sets up for it, what
         stays behind each time is a leak. With words: only the kinds whose name contains one of them; with a number: that
         many times; with "gfx.canvas.accelerated=false": with that setting; with "beside=3d": with such a page open all
         the time, so that the engine doesn't start and stop its part for it each time; with "ram": also what the real
         memory of the process that draws consists of, after each kind (in-ram.py)
All ask Windows at the end which of the program's processes crashed since the beginning.
Works behind all other windows, without sound. Writes results.json. Needs connection.py, check-on-pc.py and in-ram.py beside it, and
"kinds" also kinds.html, record-webgl.html and the folder "films" (make-films.sh).
"""

import collections
import ctypes
import http.server
import importlib
import json
import os
import random
import shutil
import subprocess
import sys
import threading
import time
import traceback
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
check = importlib.import_module("check-on-pc")
in_ram = importlib.import_module("in-ram")

WEBSITES = [
    "https://en.wikipedia.org/wiki/Special:Random", "https://www.youtube.com/watch?v=aqz-KE-bpKQ", "https://www.twitch.tv/directory",
    "https://github.com/trending", "https://developer.mozilla.org/en-US/docs/Web/CSS", "https://edition.cnn.com/",
    "https://www.bbc.com/news", "https://www.theguardian.com/international", "https://news.ycombinator.com/",
    "https://old.reddit.com/r/all/", "https://www.reddit.com/", "https://www.imdb.com/", "https://www.espn.com/",
    "https://weather.com/", "https://www.amazon.com/", "https://www.ebay.com/", "https://www.apple.com/", "https://www.microsoft.com/",
    "https://store.steampowered.com/", "https://www.ign.com/", "https://www.theverge.com/", "https://arstechnica.com/",
    "https://stackoverflow.com/questions", "https://www.openstreetmap.org/", "https://www.google.com/maps", "https://archive.org/",
    "https://threejs.org/examples/", "https://codepen.io/trending", "https://excalidraw.com/", "https://mozilla.github.io/pdf.js/web/viewer.html",
    "https://www.nasa.gov/", "https://www.ikea.com/", "https://www.booking.com/", "https://www.tiktok.com/explore", "https://x.com/explore",
    "https://discord.com/", "https://open.spotify.com/", "https://www.netflix.com/", "https://vscode.dev/", "https://www.speedtest.net/",
]
# Keeps a record of what goes wrong for as long as the program runs, in one of TyTon's own modules: windows come and go.
WATCH = """
  const { Shield } = ChromeUtils.importESModule("resource://tyton/modules/Shield.sys.mjs");
  const seen = Shield.seenByTest = { ended: [], silent: [], hung: 0, start: Date.now() };
  const note = (kind, pid) => seen.ended.push([Math.round((Date.now() - seen.start) / 1000), kind, String(pid)]);
  seen.observer = (subject, topic, data) => {
    if (topic === "process-hang-report") { seen.hung++; return; }
    if (topic === "compositor:process-aborted") { note("graphics", ""); return; }
    const facts = subject.QueryInterface(Ci.nsIPropertyBag2);
    if (facts.hasKey("abnormal") && facts.get("abnormal")) { note(topic, data); }
  };
  for (const topic of ["ipc:content-shutdown", "ipc:utility-shutdown", "compositor:process-aborted", "process-hang-report"]) {
    Services.obs.addObserver(seen.observer, topic);
  }
  let last = ChromeUtils.now();
  seen.timer = Cc["@mozilla.org/timer;1"].createInstance(Ci.nsITimer);
  seen.timer.initWithCallback(() => {
    const now = ChromeUtils.now();
    if (now - last > 350) { seen.silent.push([Math.round((Date.now() - seen.start) / 1000), Math.round(now - last - 50)]); }
    last = now;
  }, 50, Ci.nsITimer.TYPE_REPEATING_PRECISE);
"""
SEEN = """(() => {
  const { ended, silent, hung } = ChromeUtils.importESModule("resource://tyton/modules/Shield.sys.mjs").Shield.seenByTest;
  return { ended, silent, hung };
})()"""
MEMORY = """
  for (let time = 0; time < 3; time++) {
    Services.obs.notifyObservers(null, "memory-pressure", "heap-minimize");
    await new Promise(done => window.setTimeout(done, 1000));
  }
  const info = await ChromeUtils.requestProcInfo();
  const all = [["main", info.memory], ...info.children.map(child => [child.type, child.memory])];
  return Object.fromEntries([...new Set(all.map(([kind]) => kind))].map(kind => {
    const own = all.filter(([other]) => other === kind).map(([, bytes]) => Math.round(bytes / 1e6));
    return [kind, own.length > 1 ? own.sort((a, b) => b - a) : own[0]];
  }));
"""


def crashed(path, since):
    """What Windows wrote down about processes of this program that crashed or hung."""
    if os.name != "nt":
        return None
    command = """Get-WinEvent -FilterHashtable @{ LogName = 'Application'; ProviderName = 'Application Error', 'Application Hang';
      StartTime = [DateTimeOffset]::FromUnixTimeSeconds(%d).LocalDateTime } -ErrorAction SilentlyContinue |
      Where-Object { $_.Message -like '*%s*' } | ForEach-Object { ($_.Message -replace '\\s+', ' ') }""" % (since, path)
    lines = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True).stdout.split("\n")
    return [line.strip()[:600] for line in lines if line.strip()]


def starts(path, folder, times="200"):
    page = "data:text/html,<!doctype html><title>started</title><p>Started"
    kept = os.path.join(folder, "used")
    shutil.rmtree(kept, ignore_errors=True)
    browser = check.Program(path, folder)
    browser.open(page)
    browser.quit(keep=kept)
    left, took, wrong = list(range(int(times))), [], []

    def start_some(number):
        own = os.path.join(folder, f"line-{number}")
        os.makedirs(own, exist_ok=True)
        while left:
            one = left.pop()
            browser = None
            try:
                browser = check.Program(path, own, profile=kept if one % 2 else None)
                took.append(round(time.time() - browser.began, 2))
                browser.open(page)
                end = browser.quit()
                if not isinstance(end, dict) or end["exit code"]:
                    wrong.append([one, "closing", end])
            except Exception as error:
                wrong.append([one, "starting" if browser is None else "using", str(error)[:300]])
                if browser:
                    browser.quit()

    lines = [threading.Thread(target=start_some, args=(number,)) for number in range(4)]
    for line in lines:
        line.start()
    for line in lines:
        line.join()
    return {"starts": int(times), "wrong": wrong, "until it answered, s": {"median": sorted(took)[len(took) // 2], "longest": max(took)}}


# ---- What somebody does ----

def follow_link(browser, chance):
    """To another page of the same website."""
    browser.in_page("""(() => {
      const links = [...document.querySelectorAll("a[href]")].filter(link => link.origin === location.origin &&
        link.pathname !== location.pathname && !/logout|download|\\.(zip|exe|msi|dmg)$/i.test(link.href) && link.checkVisibility());
      links[Math.floor(%f * links.length)]?.click();
    })()""" % chance.random())
    time.sleep(chance.uniform(0.2, 4))


def scroll(browser, chance):
    for _ in range(chance.randint(5, 40)):
        browser.js("""
          const { left, top, width, height } = tyton.tabs.active.page.getBoundingClientRect();
          window.windowUtils.sendWheelEvent(left + width / 2, top + height / 2, 0, args[0], 0, 0, 0, 0, Math.sign(args[0]), 0);""",
                   chance.choice([120, 120, 240, 360, -240]))
        time.sleep(chance.uniform(0.01, 0.08))


def go_back(browser, chance):
    browser.js("const { page } = tyton.tabs.active; if (page.canGoBack) { page.goBack(); }")
    time.sleep(chance.uniform(0.1, 1.5))


def reload(browser, chance):
    browser.js("tyton.tabs.reload(tyton.tabs.active, { fresh: args[0] });", chance.random() < 0.3)
    time.sleep(chance.uniform(0, 2))


def change_tabs(browser, chance):
    for _ in range(chance.randint(1, 12)):
        browser.js("tyton.tabs.showNext(args[0]);", chance.choice([1, 1, -1]))
        time.sleep(chance.uniform(0.03, 0.5))


def close_tab(browser, chance):
    browser.js("""
      const { list } = tyton.tabs;
      if (list.length > 3) { await tyton.tabs.close(list[Math.floor(args[0] * list.length)], { ask: false }); }""", chance.random())


def reopen(browser, chance):
    browser.js("tyton.tabs.reopen();")
    time.sleep(chance.uniform(0.2, 2))


def zoom(browser, chance):
    for factor in (chance.choice([0.5, 1.5, 2]), 1):
        browser.js("tyton.tabs.active.page.browsingContext.fullZoom = args[0];", factor)
        time.sleep(chance.uniform(0.1, 0.8))


def let_sleep(browser, chance):
    browser.js("""
      const others = tyton.tabs.list.filter(tab => !tab.active && !tab.asleep && tab !== tyton.tabs.active);
      const tab = others[Math.floor(args[0] * others.length)];
      if (tab) { await tyton.tabs.sleep(tab, { unlessBusy: true }); }""", chance.random())


def second_window(browser, chance):
    """Opens another window with a website, and closes it after a while."""
    browser.js("""
      const { App } = ChromeUtils.importESModule("resource://tyton/modules/App.sys.mjs");
      App.openWindow({ tabs: [{ url: args[0] }] });""", chance.choice(browser.websites))
    time.sleep(chance.uniform(2, 6))
    browser.js("""
      const all = [...Services.wm.getEnumerator("navigator:browser")];
      if (all.length > 1) { window.close(); }""")
    time.sleep(0.5)


THINGS = {follow_link: 6, scroll: 8, go_back: 3, reload: 1, change_tabs: 4, close_tab: 2, reopen: 1, zoom: 1, let_sleep: 1, second_window: 0.5}


def one_round(browser, chance, seconds):
    """Returns what couldn't be done."""
    failed, end = [], time.time() + seconds
    while time.time() < end:
        try:
            url = chance.choice(browser.websites)
            browser.js("tyton.tabs.open({ url: args[0], background: args[1] });", url, chance.random() < 0.3)
            time.sleep(chance.uniform(0.3, 5))
            for do in chance.choices(list(THINGS), THINGS.values(), k=chance.randint(1, 5)):
                do(browser, chance)
            browser.js("while (tyton.tabs.list.length > 12) { await tyton.tabs.close(tyton.tabs.list[0], { ask: false }); }")
        except RuntimeError as error:  # such as a page that went away in the middle of a question
            failed.append(str(error).split("\n")[0][:200])
            if browser.program.poll() is not None:
                raise
    return failed


def browse(path, folder, minutes="20", seed="1", websites=WEBSITES, round_seconds=240):
    chance = random.Random(int(seed))
    kept = os.path.join(folder, "after")
    shutil.rmtree(kept, ignore_errors=True)
    browser = check.Program(path, folder)
    browser.websites = websites
    result = {"rounds": []}
    try:
        browser.place(False)
        check.lists(browser)
        browser.js(WATCH)
        result["memory at the beginning"] = browser.js(MEMORY)
        end = time.time() + 60 * float(minutes)
        while time.time() < end:
            browser.js("tyton.tabs.load(tyton.tabs.active, args[0]);", websites[0])  # it is empty after a round
            failed = one_round(browser, chance, min(round_seconds, end - time.time()))
            browser.js("""
              const { tabs } = tyton;
              const last = tabs.open({});
              for (const tab of [...tabs.list]) { if (tab !== last) { await tabs.close(tab, { ask: false }); } }""")
            time.sleep(35)  # TyTon lets its empty process go after 30 s
            result["rounds"].append({"not done": failed, "memory": browser.js(MEMORY)})
            print(json.dumps(result["rounds"][-1]), flush=True)
        result.update(browser.value(SEEN))
    except Exception:
        result["stopped by"] = traceback.format_exc()[-900:]
        try:
            result.update(browser.value(SEEN))
        except Exception:
            pass
        return result
    finally:
        result["errors of TyTon's own files"] = sorted({line[:300] for line in browser.log_text().splitlines()
                                                        if "://tyton" in line and "error" in line.lower()})[:30]
        result["closing"] = browser.quit(keep=kept)
    try:
        result["tabs before a crash and after the next start"] = crash_and_start(path, folder, kept, websites)
    except Exception:
        result["start after a crash FAILED"] = traceback.format_exc()[-900:]
    shutil.rmtree(kept, ignore_errors=True)
    return result


def both(browser):
    """What the main process and the one that draws use, in MB, once they gave back what they could."""
    memory = browser.js(MEMORY)
    return [sum(value) if isinstance(value, list) else value or 0 for value in (memory.get("main"), memory.get("gpu"))]


def account(browser):
    """What both say that they hold memory for, and what Windows says about the one that draws."""
    held = check.held(browser, least=2)
    result = {name: groups for name, groups in held.items() if name.startswith(("main", "GPU", "Gpu", "gpu"))}
    if os.name == "nt":
        found = browser.js("return (await ChromeUtils.requestProcInfo()).children.filter(one => one.type === 'gpu').map(one => [one.pid, one.memory]);")
        result["Windows about the one that draws"] = [regions(pid, memory) for pid, memory in found]
    return result


class Region(ctypes.Structure):
    _fields_ = [("start", ctypes.c_void_p), ("whole", ctypes.c_void_p), ("first", ctypes.c_uint32), ("partition", ctypes.c_uint16),
                ("size", ctypes.c_size_t), ("state", ctypes.c_uint32), ("protection", ctypes.c_uint32), ("kind", ctypes.c_uint32)]


def regions(pid, memory):
    """The private memory of a process, by the size of the pieces that were reserved at once, in MB. The rest belongs to
    the process without being anywhere in it: that is what Windows keeps for the graphics card."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    process = ctypes.c_void_p(kernel32.OpenProcess(0x400, False, pid))  # PROCESS_QUERY_INFORMATION
    if not process:
        return f"Windows says no: {ctypes.get_last_error()}"
    pieces, one, at = collections.defaultdict(lambda: [0, 0]), Region(), 0
    kernel32.VirtualQueryEx.restype = ctypes.c_size_t
    while kernel32.VirtualQueryEx(process, ctypes.c_void_p(at), ctypes.byref(one), ctypes.sizeof(one)):
        if one.kind == 0x20000:  # MEM_PRIVATE
            piece = pieces[one.whole]
            piece[0] += one.size
            piece[1] += one.size if one.state == 0x1000 else 0  # MEM_COMMIT
        at = (one.start or 0) + one.size
    kernel32.CloseHandle(process)
    sizes = collections.defaultdict(lambda: [0, 0])
    for reserved, used in pieces.values():
        size = sizes[1 << max(16, (reserved - 1).bit_length())]
        size[0] += 1
        size[1] += used
    inside = sum(used for _, used in pieces.values())
    return {"private": round(memory / 1e6), "in the process": round(inside / 1e6), "for the graphics card": round((memory - inside) / 1e6),
            "pieces": {f"up to {size >> 10} KB": f"{count} with {used / 1e6:.1f}" for size, (count, used) in sorted(sizes.items()) if used >= 2e6}}


def leftovers(path, folder, *patterns):
    """With words: only the websites whose address contains one of them, each three times."""
    websites = [url for url in WEBSITES if any(word in url for word in patterns)] * 3 if patterns else WEBSITES
    browser = check.Program(path, folder)
    result = {"websites": {}}
    try:
        browser.place(False)
        check.lists(browser)
        browser.js("const last = tyton.tabs.open({}); await tyton.tabs.close(tyton.tabs.list[0], { ask: false });")
        before = both(browser)
        result["at the beginning"] = {"main, graphics": before, "held": account(browser)}
        for url in websites:
            browser.js("tyton.tabs.open({ url: args[0] });", url)
            time.sleep(8)
            try:
                scroll(browser, random.Random(1))
            except RuntimeError as error:
                print(url, str(error)[:200], flush=True)
            browser.js("await tyton.tabs.close(tyton.tabs.active, { ask: false });")
            time.sleep(1)
            after = both(browser)
            result["websites"].setdefault(url, []).append([new - old for new, old in zip(after, before)])
            print(url, "main %+d, graphics %+d" % tuple(result["websites"][url][-1]), after, flush=True)
            before = after
        time.sleep(35)
        result["at the end"] = {"main, graphics": both(browser), "held": account(browser)}
    finally:
        result["closing"] = browser.quit()
    return result


# ---- Kinds of content ----

class KindServer(http.server.SimpleHTTPRequestHandler):
    """kinds.html, the 3D page in a short version, pictures and films."""

    def do_GET(self):
        if self.path.startswith("/picture"):
            self.answer("image/png", picture(int(self.path.split("?")[1])))
        elif self.path == "/3d":
            with open(os.path.join(os.path.dirname(check.FILMS), "record-webgl.html"), "rb") as file:
                self.answer("text/html; charset=utf-8", file.read().replace(b"const SECONDS = 20;", b"const SECONDS = 1;"))
        elif self.path.startswith("/kinds.html"):
            with open(os.path.join(os.path.dirname(check.FILMS), "kinds.html"), "rb") as file:
                self.answer("text/html; charset=utf-8", file.read())
        else:
            super().do_GET()

    def answer(self, kind, content):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *_):
        pass


def picture(number, width=1600, height=1200):
    """A PNG with a pattern of its own."""
    def part(name, content):
        return len(content).to_bytes(4, "big") + name + content + zlib.crc32(name + content).to_bytes(4, "big")
    line = bytes((x * (number + 3) // 7 + channel * 80) % 256 for x in range(width) for channel in range(3))
    lines = b"".join(b"\0" + line[3 * y % 600:] + line[:3 * y % 600] for y in range(height))
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", width.to_bytes(4, "big") + height.to_bytes(4, "big") + b"\x08\x02\0\0\0")
            + part(b"IDAT", zlib.compress(lines, 1)) + part(b"IEND", b""))


def graphics(browser):
    """The process that draws: what it uses in MB, by several ways of counting, and how many threads it has."""
    found = browser.js("""
      const info = await ChromeUtils.requestProcInfo();
      return [["main", info]].concat(info.children.map(child => [child.type, child])).map(([kind, one]) => [kind, one.pid, one.memory, one.threads.length]);""")
    kind, pid, memory, threads = next((one for one in found if one[0] == "gpu"), found[0])
    result = {"private": round(memory / 1e6), "threads": threads}
    if os.name == "nt":
        command = r"""Get-CimInstance Win32_PerfRawData_PerfProc_Process -Filter "IDProcess=%d" | ForEach-Object { "in RAM=$($_.WorkingSetPrivate)" }
          (Get-Counter '\GPU Process Memory(pid_%d_*)\*' -ErrorAction SilentlyContinue).CounterSamples | ForEach-Object {
            "card, $(($_.Path -split '\\')[-1])=$($_.CookedValue)" }""" % (pid, pid)
        for line in subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True).stdout.splitlines():
            name, _, amount = line.strip().rpartition("=")
            if name:
                result[name] = result.get(name, 0) + round(float(amount) / 1e6)
    return result


def consists_of(browser, *kinds):
    """What the real memory of these kinds of processes consists of."""
    result = {}
    for kind, pid in browser.js("""
      const info = await ChromeUtils.requestProcInfo();
      return [["main", info.pid], ...info.children.map(child => [child.type, child.pid])];"""):
        if os.name == "nt" and kind in kinds:
            try:
                result.setdefault(kind, []).append(in_ram.account(pid))
            except Exception:
                result.setdefault(kind, []).append(traceback.format_exc()[-600:])
    return result


def kinds(path, folder, *words):
    """The numbers after the first, the middle and the last time are those of the process that draws."""
    times = next((int(word) for word in words if word.isdigit()), 10)
    prefs = {name: json.loads(value) for name, value in (word.split("=") for word in words if "=" in word and not word.startswith("beside="))}
    beside = [word.split("=")[1] for word in words if word.startswith("beside=")]
    detailed = "ram" in words
    words = [word for word in words if not word.isdigit() and "=" not in word and word != "ram"]
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), lambda *all: KindServer(*all, directory=check.FILMS))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}/"
    pages = {name: f"{base}kinds.html?{name}" for name in ("text", "pictures", "styles", "canvas", "webgpu")}
    pages["3d"] = base + "3d"
    for film in sorted(os.listdir(check.FILMS)):
        if "hdr" not in film and film != "hevc-1080p.mkv":
            pages["film " + film] = f"{base}kinds.html?film={film}"
    browser = check.Program(path, folder, prefs)
    result = {"with": {**prefs, "beside": beside}, "kinds": {}}

    def show(url, name):
        browser.js("tyton.tabs.open({ url: args[0] });", url)
        browser.wait_js("tyton.tabs.active.title.startsWith('done')", seconds=60)
        said = browser.value("tyton.tabs.active.title")
        if "but" in said:
            result["kinds"].setdefault(name, {})["didn't work"] = said

    def close(left=1):
        browser.js("""
          const { tabs } = tyton;
          for (const tab of tabs.list.slice(args[0])) { await tabs.close(tab, { ask: false }); }""", left)
        time.sleep(0.5)

    def many_at_once():
        for _ in range(10):
            show(pages["styles"], "ten tabs at once")

    def used():
        browser.js(MEMORY)
        return graphics(browser)

    try:
        browser.place(False)
        browser.js("tyton.tabs.load(tyton.tabs.active, 'about:blank');")
        result["at the beginning"] = {**used(), "held": account(browser)}
        if detailed:
            result["at the beginning"]["consists of"] = consists_of(browser, "main", "gpu", "preallocated", "webIsolated")
            print(json.dumps(result["at the beginning"]["consists of"]), flush=True)
        for name in beside:
            show(pages[name], "beside")
        before = used()
        print("at the beginning", json.dumps(before), flush=True)
        ways = {name: (lambda name=name, url=url: show(url, name)) for name, url in pages.items()}
        ways["ten tabs at once"] = many_at_once
        for name, way in ways.items():
            if words and not any(word in name for word in words):
                continue
            steps = result["kinds"].setdefault(name, {})
            try:
                for turn in range(1, times + 1):
                    way()
                    close(1 + len(beside))
                    if turn in (1, times // 2, times):
                        steps[f"after {turn}"] = used()
            except (RuntimeError, TimeoutError) as error:
                steps["stopped by"] = str(error)[:300]
                close(1 + len(beside))
            after = used()
            steps["more than before"] = {what: after.get(what, 0) - before.get(what, 0) for what in after}
            if detailed:
                steps["consists of"] = consists_of(browser, "gpu")
            print(name, json.dumps(steps), flush=True)
            before = after
        close()
        for wait in (35, 90):
            time.sleep(wait)
            result[f"all closed, {wait} s later"] = used()
            print("all closed", json.dumps(result[f"all closed, {wait} s later"]), flush=True)
        result["at the end"] = {"held": account(browser)}
        if detailed:
            result["at the end"]["consists of"] = consists_of(browser, "main", "gpu", "preallocated")
    finally:
        result["closing"] = browser.quit()
        server.shutdown()
    return result


def crash_and_start(path, folder, kept, websites):
    browser = check.Program(path, folder, profile=kept)
    for url in websites[:8]:
        browser.js("tyton.tabs.open({ url: args[0] });", url)
        time.sleep(2)
    time.sleep(12)  # what is open gets written down some seconds later
    tabs = browser.value("tyton.tabs.list.length")
    browser.program.kill()
    browser.program.wait()
    browser.log.close()
    time.sleep(3)
    for name in ("lock", "MarionetteActivePort"):  # only true for the one that is gone
        if os.path.lexists(os.path.join(browser.profile, name)):
            os.remove(os.path.join(browser.profile, name))
    again = check.Program(path, folder, profile=browser.profile)
    shutil.rmtree(browser.profile, ignore_errors=True)
    try:
        return [tabs, again.value("tyton.tabs.list.length"), again.open(websites[0])]
    finally:
        again.quit()


def main():
    path, folder, *words = sys.argv[1:]
    path, folder = os.path.abspath(path), os.path.abspath(folder)
    os.makedirs(folder, exist_ok=True)
    parts = []
    for word in words:
        if word in ("starts", "browse", "leftovers", "kinds"):
            parts.append([word])
        else:
            parts[-1].append(word)
    results = {}
    for part, *options in parts:
        began = time.time()
        try:
            results[part] = globals()[part](path, folder, *options)
        except Exception:
            results[part] = {"FAILED": traceback.format_exc()[-900:]}
        results[part]["crashed, says Windows"] = crashed(path, began)
        results[part]["minutes"] = round((time.time() - began) / 60, 1)
        print(part, json.dumps(results[part], indent=1), flush=True)
        with open(os.path.join(folder, "results.json"), "w") as file:
            json.dump(results, file, indent=1)


if __name__ == "__main__":
    main()
