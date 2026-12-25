"""measure-on-pc.py <folder for results> <part> <program> [more]: where memory and time go, on Windows.

speed [rounds] <program> ...    Speedometer 3.1, taking turns; Firefox itself works too. Says for each of its
                                tests how much longer the others take than the first
tuning <program> [rounds] [name ...]  the same with one setting changed at a time
whose [rounds] <Firefox> <program>  the same, both also with the other's settings: is it them, or the building?
work [rounds] <program> ...     what the page's main thread does in Speedometer's counted steps, by kind of work, in ms
                                per turn, and how much more or less of it the others need than the first
settings <program> [name ...]   memory with one page open, with one setting changed at a time
video <program>                 memory of YouTube in 4K after 20 and 50 seconds, and what for. (After 60 seconds
                                YouTube stops its videos in a window that something controls)
drawing <program> [name ...]    what the graphics card and the processor do for YouTube in 4K, with one setting
                                changed at a time; "whole" as a name: from there on with the video on the whole screen;
                                a film's name (tools/make-films.sh): from there on with that film
start <program> [rounds] [name ...]  what happens when during a start, medians, with one setting changed at a time
startup <program>               what every process does during a start; into startup-raw.json, for profile-tree.py
profile <program> [address]     what every process does during 8 seconds of YouTube in 4K, or with another page;
                                into profile.json, for profile-summary.py
graphics <program>              what the engine uses of the graphics card, and why not the rest
idle <program>                  what is still going on when nobody does anything: processor time and how often threads
                                wake up, with an empty tab, with an article, and with five websites
Starts everything with throwaway profiles in the folder and closes it again. Needs connection.py and
check-on-pc.py beside it. Prints little and writes everything into <folder>/<part>.json.
"""

import bisect
import ctypes
import glob
import importlib
import json
import os
import re
import shutil
import statistics
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
check = importlib.import_module("check-on-pc")

PAGE = "https://en.wikipedia.org/wiki/Web_browser"
SPEEDOMETER = os.environ.get("SPEEDOMETER", "https://browserbench.org/Speedometer3.1/?startAutomatically=true")
# Firefox gets the few names of TyTon's window that the tests use.
SHIM = """
if (!window.tyton) {
  const page = window.gBrowser.selectedBrowser;
  window.tyton = { tabs: {
    active: { page, get url() { return page.currentURI.spec; }, get loading() { return page.webProgress.isLoadingDocument; } },
    load(tab, url) {
      page.fixupAndLoadURIString(url, { triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal() });
    },
  } };
}
return true;"""
SETTINGS = {
    "as it is": {},
    "as it is, again": {},
    "drawing in the main process": {"layers.gpu-process.enabled": False},
    "no Windows compositor": {"gfx.webrender.compositor": False},
    "two buffers": {"gfx.webrender.triple-buffering.enabled": False},
    "small surface pool": {"gfx.webrender.compositor.surface-pool-size": 2},
    "drawing by the processor": {"gfx.webrender.software": True},
    "no accelerated canvas": {"gfx.canvas.accelerated": False},
    "no accessibility": {"accessibility.force_disabled": 1},
    "no spare process": {"dom.ipc.processPrelaunch.enabled": False},
    "no helper for scripts": {"browser.opaqueResponseBlocking.javascriptValidator": False},
    "no ad blocker": {"tyton.shield.lists": "[]"},
}

# What could make showing a video cheaper: how its pictures get from the decoder to the screen.
DRAWING = {
    "as it is": {},
    "a layer in the video's own colors": {"gfx.webrender.dcomp-video-yuv-overlay-win": True},
    "no copies at all": {"media.wmf.zero-copy-nv12-textures-force-enabled": True},
    "no layer for the video": {"gfx.webrender.dcomp-video-hw-overlay-win": False},
    "always a layer": {"gfx.webrender.dcomp-video-hw-overlay-win-force-enabled": True},
    "Windows makes it smaller": {"gfx.webrender.dcomp-video-vp-scaling-win": False},
    "no Windows compositor": {"gfx.webrender.compositor": False},
    "60 pictures per second at most": {"layout.frame_rate": 60},
    "Windows' decoder": {"media.ffvpx-hw.enabled": False},
    "as it is, again": {},
}

# What could make web apps faster.
SPEEDS = {
    "as it is": {},
    "optimised after 800 turns": {"javascript.options.ion.threshold": 800},
    "compiled after 50 turns": {"javascript.options.baselinejit.threshold": 50},
    "compiled beside the page": {"javascript.options.baselinejit.offthread_compilation_strategy": 3},
    "more room for new objects": {"javascript.options.mem.nursery.min_kb": 8192},
    "styles on the page's thread": {"layout.css.stylo-threads": 1},
    "tidied up after five minutes": {"javascript.options.compact_on_user_inactive_delay": 300000},
    "on the fast cores": {},  # see on_fast_cores
    "as it is, again": {},
}

# What a start waits for.
STARTS = {
    "as it is": {},
    "fonts beside the rest": {"gfx.font-list-omt.enabled": True},
    "fonts in turn": {"gfx.font-list-omt.enabled": False},
    # Only to see what it costs that the graphics card's driver can't reach its files.
    "no sandbox for drawing": {"security.sandbox.gpu.level": 0},
    "both": {"gfx.font-list-omt.enabled": True, "security.sandbox.gpu.level": 0},
}

# The beginnings of names of settings for the engine, as opposed to those for the program around it.
FOR_THE_ENGINE = ("accessibility.", "apz.", "browser.cache.", "browser.contentblocking.", "browser.opaqueResponseBlocking",
                  "browser.sessionhistory.", "browser.tabs.remote.", "content.", "dom.", "editor.", "fission.", "general.smoothScroll",
                  "gfx.", "gl.", "image.", "javascript.", "layers.", "layout.", "media.", "memory.", "mousewheel.", "network.",
                  "nglayout.", "page_load.", "privacy.", "security.", "svg.", "threads.", "timer.", "ui.", "webgl.", "widget.")


class Program(check.Program):
    def wait_ready(self):
        self.wait(lambda: self.js("return !!(window?.tyton?.tabs?.active || window?.gBrowser?.selectedBrowser);"), "the window", 30)
        self.is_tyton = self.js("return !window.gBrowser;")
        self.js(SHIM)


def numbers():
    """Private memory in use and memory on the graphics card of every process on the PC, in MB."""
    if os.name != "nt":
        own, card = {}, {}
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                text = open(f"/proc/{pid}/smaps_rollup").read()
                own[int(pid)] = sum(int(one) for one in re.findall(r"Private_\w+:\s+(\d+)", text)) / 1000
            except OSError:
                pass
        return own, card
    command = """Get-CimInstance Win32_PerfRawData_PerfProc_Process | ForEach-Object { "m $($_.IDProcess) $($_.WorkingSetPrivate)" };
      (Get-Counter '\\GPU Process Memory(*)\\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples | ForEach-Object {
        if ($_.InstanceName -match '^pid_(\\d+)_') { "g $($Matches[1]) $($_.CookedValue)" } }"""
    lines = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True).stdout.splitlines()
    own, card = {}, {}
    for line in lines:
        what, pid, amount = line.split()
        table = own if what == "m" else card
        table[int(pid)] = table.get(int(pid), 0) + float(amount) / 1e6
    return own, card


def processes(browser):
    """[kind, website, own MB, card MB, processor seconds] for each of the browser's processes."""
    own, card = numbers()
    found = browser.js("""
      const info = await ChromeUtils.requestProcInfo();
      const utility = child => (child.utilityActors ?? []).map(actor => actor.actorName).join("+");
      return [[info.pid, "main", "", info.cpuTime]].concat(info.children.map(child =>
        [child.pid, child.type + (utility(child) && ":" + utility(child)), child.origin || "", child.cpuTime]));""")
    rows = [[kind, site.replace("https://", "")[:40], round(own.get(pid, 0), 1), round(card.get(pid, 0), 1), round(cpu / 1e9, 1)]
            for pid, kind, site, cpu in found]
    return sorted(rows, key=lambda row: -row[2])


def short(rows):
    return ", ".join(f"{kind}{' ' + site if site else ''} {own:.0f}" + (f"/{card:.0f}" if card else "") for kind, site, own, card, _ in rows)


def sums(rows):
    return f"{sum(row[2] for row in rows):.0f} MB, card {sum(row[3] for row in rows):.0f} MB"


def prepared(program, folder):
    """A profile after a first start: the ad blocker's lists are there, first-time work is done."""
    target = os.path.join(folder, "prepared-" + str(abs(hash(program)) % 10**6))
    browser = Program(program, folder)
    try:
        browser.place(True)
        if browser.is_tyton:
            check.lists(browser)
        browser.open(PAGE)
        time.sleep(5)
    finally:
        browser.quit(keep=target)
    return target


def on_fast_cores(browser):
    """Asks Windows to keep all of the browser's processes on the processor's fastest cores, if it has several kinds."""
    kernel32, size = ctypes.WinDLL("kernel32"), ctypes.c_ulong()
    kernel32.GetSystemCpuSetInformation(None, 0, ctypes.byref(size), None, 0)
    data = ctypes.create_string_buffer(size.value)
    kernel32.GetSystemCpuSetInformation(data, size, ctypes.byref(size), None, 0)
    cores = [struct.unpack_from("<IIIHBBBBB", data.raw, at) for at in range(0, size.value, 32)]  # SYSTEM_CPU_SET_INFORMATION
    fast = [core[2] for core in cores if core[8] == max(core[8] for core in cores)]
    kernel32.OpenProcess.restype, done = ctypes.c_void_p, 0
    for pid in browser.js("return await ChromeUtils.requestProcInfo().then(info => [info.pid, ...info.children.map(one => one.pid)]);"):
        process = ctypes.c_void_p(kernel32.OpenProcess(0x2000, False, pid))  # PROCESS_SET_LIMITED_INFORMATION
        done += bool(kernel32.SetProcessDefaultCpuSets(process, (ctypes.c_ulong * len(fast))(*fast), len(fast)))
        kernel32.CloseHandle(process)
    print(f"{done} processes on {len(fast)} of {len(cores)} cores", flush=True)


def race(folder, rounds, kinds):
    """Speedometer with each of {name: (program, settings)} in turn, the ad blocker's lists being there from the start."""
    profiles = {program: prepared(program, folder) for program in {program for program, _ in kinds.values()}}
    result = {name: [] for name in kinds}
    for _ in range(rounds):
        for name, (program, prefs) in kinds.items():
            browser = Program(program, folder, prefs, profiles[program])
            try:
                browser.place(True, small=True)
                browser.open(SPEEDOMETER)
                if name == "on the fast cores":
                    on_fast_cores(browser)
                score = browser.wait(lambda: browser.in_page("""(() => {
                    const text = id => document.getElementById(id)?.textContent.trim() ?? "";
                    return /\\d/.test(text("result-number")) && !window.benchmarkClient?._isRunning
                      ? text("result-number") + " " + text("confidence-number") : null; })()"""), "Speedometer", 400)
                tests = json.loads(browser.in_page("""JSON.stringify(Object.fromEntries(Object.values(window.benchmarkClient._metrics)
                    .filter(one => !one.parent && !one.name.startsWith("Iteration")).map(one => [one.name, one.mean])))"""))
                result[name].append({"score": score, "tests": tests})
                slowed = browser.js("return Services.appinfo.accessibilityEnabled;")  # by some other program on the PC
                print(name, browser.js("return Services.appinfo.version;"), score, "with accessibility" * slowed, flush=True)
            finally:
                browser.quit()
    means = [{test: statistics.mean(one["tests"].get(test, 0) for one in runs) for test in tests} for runs in result.values()]
    for test in tests:
        print(f"{test[:44]:44}", *(f"{one[test]:8.2f}" for one in means),
              *(f"{100 * (one[test] / means[0][test] - 1):+6.1f}%" for one in means[1:]), flush=True)
    return result


def rounds_and(words, usual=2):
    return (int(words[0]), words[1:]) if words and words[0].isdigit() else (usual, words)


def speed(folder, *programs):
    rounds, programs = rounds_and(programs)
    return race(folder, rounds, {program: (program, None) for program in programs})


def tuning(folder, program, *names):
    rounds, names = rounds_and(names)
    return race(folder, rounds, {name: (program, SPEEDS[name]) for name in names or SPEEDS})


def defaults(program, folder):
    """All settings as the program comes: {name: value}"""
    browser = Program(program, folder)
    try:
        return browser.js("""
          const all = Services.prefs.getDefaultBranch("");
          const read = { [all.PREF_STRING]: "getStringPref", [all.PREF_BOOL]: "getBoolPref", [all.PREF_INT]: "getIntPref" };
          return Object.fromEntries(all.getChildList("").flatMap(name => {
            try {
              return [[name, all[read[all.getPrefType(name)]](name)]];
            } catch (error) {
              return []; // only the test's own profile has it
            }
          }));""")
    finally:
        browser.quit()


def whose(folder, *programs):
    rounds, (one, other) = rounds_and(programs)
    ones, others = defaults(one, folder), defaults(other, folder)
    differing = {name: (ones.get(name), others.get(name)) for name in sorted({*ones, *others}) if ones.get(name) != others.get(name)}
    engine = {name: values for name, values in differing.items() if name.startswith(FOR_THE_ENGINE)}
    print(f"{len(differing)} settings differ, {len(engine)} of them for the engine:", json.dumps(engine), flush=True)
    theirs = lambda index: {name: values[index] for name, values in engine.items() if values[index] is not None}
    return {"differing": differing, **race(folder, rounds, {
        "the first": (one, None), "the first with the second's settings": (one, theirs(1)),
        "the second": (other, None), "the second with the first's settings": (other, theirs(0)),
        "the second without the ad blocker": (other, {"tyton.shield.lists": "[]"})})}


def counted_steps(thread):
    """What Speedometer counts: {name of a step: [[from, to] of each time that it did it]}"""
    markers, at, steps = thread["markers"]["data"], thread["markers"]["schema"], {}
    for marker in markers:
        data = marker[at["data"]] if len(marker) > at["data"] else None
        if data and data.get("type") == "UserTiming" and data.get("entryType") == "measure":
            name = thread["stringTable"][data["name"]] if isinstance(data["name"], int) else data["name"]
            if name.endswith(("-sync", "-async")):
                steps.setdefault(name, []).append([marker[at["startTime"]], marker[at["endTime"]]])
    return steps


def kinds_of_work(profile):
    """ms that the page's main thread needs for each kind of work in one turn of Speedometer's counted steps. Only there,
    because two recordings hardly ever hold the same number of turns, nor the same work between the steps."""
    kinds, OWN, steps, page = profile["meta"]["categories"], "the browser's own scripts", {}, None
    for process in map(lambda one: json.loads(one) if isinstance(one, str) else one, profile["processes"]):
        for thread in process["threads"]:
            found = counted_steps(thread) if thread["name"] == "GeckoMain" else {}
            if len(found) > len(steps):
                steps, page = found, thread
    stacks, frames, samples = page["stackTable"], page["frameTable"], page["samples"]
    prefix, frame = stacks["schema"]["prefix"], stacks["schema"]["frame"]
    category, detail = frames["schema"]["category"], frames["schema"]["subcategory"]
    stack_at, time_at = samples["schema"]["stack"], samples["schema"]["time"]
    strings, known = page["stringTable"], {None: (0, 0)}

    def kind(stack):
        """What the innermost frame that says so is for; the browser's own scripts with all they call count as one."""
        way = []
        while stack not in known:
            way.append(stack)
            stack = stacks["data"][stack][prefix]
        for one in reversed(way):
            row, above = frames["data"][stacks["data"][one][frame]], known[stacks["data"][one][prefix]]
            if above == OWN or re.search(r"(resource|chrome|moz-src)://", strings[row[0]]):
                known[one] = OWN
            elif len(row) > category and row[category] is not None:
                known[one] = (row[category], row[detail] if len(row) > detail and row[detail] is not None else 0)
            else:
                known[one] = above
        return known[way[0]] if way else known[stack]

    took, times = {}, [sample[time_at] for sample in samples["data"]]
    for spans in steps.values():
        for begin, end in spans:
            before = begin
            for index in range(bisect.bisect_left(times, begin), bisect.bisect_right(times, end)):
                one = kind(samples["data"][index][stack_at])
                took[one] = took.get(one, 0) + min(times[index] - before, 5) / len(spans)  # longer: the recording had a gap
                before = times[index]
    name = lambda one: one if isinstance(one, str) else f"{kinds[one[0]]['name']}: {kinds[one[0]]['subcategories'][one[1]]}"
    return {name(one): round(amount, 2) for one, amount in sorted(took.items(), key=lambda pair: -pair[1])}


def work(folder, *programs):
    rounds, programs = rounds_and(programs)
    profiles, result = {program: prepared(program, folder) for program in programs}, {program: [] for program in programs}
    for _ in range(rounds):
        for number, program in enumerate(programs):
            path = os.path.join(folder, f"work-raw-{number}.json")
            browser = Program(program, folder, None, profiles[program])
            try:
                browser.place(True, small=True)
                browser.js("""await Services.profiler.StartProfiler(1 << 24, 1, ["js", "cpu"], ["GeckoMain"]);""")
                browser.open(SPEEDOMETER)
                browser.wait(lambda: browser.in_page("!!window.benchmarkClient?._metrics && !window.benchmarkClient._isRunning"), "Speedometer", 400)
                browser.js("""await IOUtils.writeJSON(args[0], await Services.profiler.getProfileDataAsync());
                              await Services.profiler.StopProfiler();""", path)
                with open(path, encoding="utf-8") as file:
                    result[program].append(kinds_of_work(json.load(file)))
                print(program, round(sum(result[program][-1].values()), 1), "ms", flush=True)
            finally:
                browser.quit()
    means = [{kind: statistics.mean(one.get(kind, 0) for one in runs) for kind in {kind for one in runs for kind in one}} for runs in result.values()]
    for kind in sorted(means[0], key=lambda one: -means[0][one]):
        if max(one.get(kind, 0) for one in means) >= 1:
            print(f"{kind[:44]:44}", *(f"{one.get(kind, 0):8.1f}" for one in means),
                  *(f"{one.get(kind, 0) - means[0][kind]:+8.1f}" for one in means[1:]), flush=True)
    return result


def settings(folder, program, *names):
    profile = prepared(program, folder)
    result = {}
    for name in names or SETTINGS:
        browser = Program(program, folder, SETTINGS[name], profile)
        try:
            browser.place(True)
            browser.open(PAGE)
            time.sleep(12)
            result[name] = rows = processes(browser)
            print(f"{name}: {sums(rows)}: {short(rows)}", flush=True)
            if name == "as it is":
                result["accessibility"] = browser.js("return Services.appinfo.accessibilityEnabled;")
                print("accessibility is", "on" if result["accessibility"] else "off", flush=True)
        except Exception as error:
            print(f"{name}: failed: {str(error)[:300]}", flush=True)
        finally:
            browser.quit()
    return result


def video(folder, program):
    browser = Program(program, folder, None, prepared(program, folder))
    result = {}
    try:
        browser.place(True)
        browser.open(check.YOUTUBE)
        browser.wait(lambda: (browser.video() or {}).get("time", 0) > 1, "the video to play", 40)
        browser.in_page("document.querySelector('#movie_player').setPlaybackQualityRange('hd2160', 'hd2160')")
        began = time.time()
        for after in (20, 50):
            time.sleep(max(0, began + after - time.time()))
            rows = processes(browser)
            buffered = browser.in_page("""(() => { const { buffered, currentTime } = document.querySelector("video");
              return [...Array(buffered.length).keys()].map(one => [Math.round(buffered.start(one) - currentTime), Math.round(buffered.end(one) - currentTime)]); })()""")
            result[after] = {"processes": rows, "buffered": buffered, "video": browser.video()}
            print(f"after {after} s: {sums(rows)}: {short(rows)}; buffered {buffered}", flush=True)
        result["account"] = check.held(browser, 1)
        print(json.dumps(result["account"]), flush=True)
    finally:
        browser.quit()
    return result


def engines(seconds):
    """[process, part of the graphics card, percent of its time], and the ids of Windows' own drawing."""
    command = """$sets = @(Get-Counter '\\GPU Engine(*)\\Utilization Percentage' -SampleInterval 1 -MaxSamples %d -ErrorAction SilentlyContinue)
      foreach ($sample in $sets.CounterSamples) { if ($sample.CookedValue -gt 0 -and $sample.InstanceName -match '^pid_(\\d+)_.*engtype_(.*)$') {
        "$($Matches[1]) $($sample.CookedValue / $sets.Count) $($Matches[2])" } }
      "dwm " + ((Get-Process dwm).Id -join ' ')""" % seconds
    lines = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True).stdout.splitlines()
    *samples, windows = [line.split(None, 2) for line in lines if line.strip()] or [["dwm"]]
    return [(int(pid), part.strip(), float(share)) for pid, share, part in samples], [int(pid) for pid in " ".join(windows[1:]).split()]


def drawing(folder, program, *names):
    profile, server, result, whole, film = prepared(program, folder), check.film_server(), {}, False, None
    for name in names or DRAWING:
        if name == "whole":
            whole = True
            continue
        if name.endswith(".mp4"):
            film = name
            continue
        browser = Program(program, folder, {**DRAWING[name], "full-screen-api.allow-trusted-requests-only": False}, profile)
        name = ", ".join(filter(None, [name, film, whole and "whole screen"]))
        try:
            browser.place(True)
            browser.open(server + film if film else check.YOUTUBE)
            if film:
                browser.in_page("void Object.assign(document.querySelector('video'), { loop: true }).play()")
            browser.wait(lambda: (browser.video() or {}).get("time", 0) > 1, "the video to play", 40)
            if not film:
                browser.in_page("document.querySelector('#movie_player').setPlaybackQualityRange('hd2160', 'hd2160')")
            if whole:
                browser.in_page(f"document.querySelector('{'video' if film else '#movie_player'}').requestFullscreen()")
            time.sleep(12)
            before, began, first = {tuple(row[:2]): row[4] for row in processes(browser)}, time.time(), browser.video()
            samples, windows = engines(10)
            rows, took, last = processes(browser), time.time() - began, browser.video()
            ours = browser.js("return (await ChromeUtils.requestProcInfo().then(info => [info.pid, ...info.children.map(one => one.pid)]));")
            shares = {}
            for pid, part, share in samples:
                who = "" if pid in ours else "Windows " if pid in windows else None
                if who is not None:
                    shares[who + part] = shares.get(who + part, 0) + share
            work = {" ".join(row[:2]).strip(): round(100 * (row[4] - before.get(tuple(row[:2]), 0)) / took / os.cpu_count(), 2) for row in rows}
            result[name] = {"card": {part: round(share, 2) for part, share in sorted(shares.items())}, "processor": work, "memory": rows,
                            "video": last, "pictures per second": round((last["frames"] - first["frames"]) / took, 1)}
            size = browser.in_page("[...document.querySelectorAll('video')].map(one => Math.round(one.clientWidth) + ' x ' + Math.round(one.clientHeight))[0]")
            print(f"{name}: {result[name]['card']}; processor {sum(work.values()):.2f} %: {work}; {sums(rows)}; shown {size}; {last}", flush=True)
        except Exception as error:
            print(f"{name}: failed: {str(error)[:300]}", flush=True)
        finally:
            browser.quit()
    return result


def profile(folder, program, address=check.YOUTUBE):
    browser = Program(program, folder, None, prepared(program, folder))
    path = os.path.join(folder, "profile-raw.json")
    try:
        browser.place(True)
        browser.open(address)
        if "youtube.com" in address:
            browser.wait(lambda: (browser.video() or {}).get("time", 0) > 1, "the video to play", 40)
            browser.in_page("document.querySelector('#movie_player').setPlaybackQualityRange('hd2160', 'hd2160')")
        time.sleep(15)
        browser.js("""await Services.profiler.StartProfiler(1 << 24, 1, ["js", "cpu", "nostacksampling"], ["*"]);""")
        time.sleep(8)
        browser.js("""await IOUtils.writeJSON(args[0], await Services.profiler.getProfileDataAsync());
                      await Services.profiler.StopProfiler();""", path)
        result = {"video": browser.video(), "bytes": os.path.getsize(path), "processes": processes(browser)}
        print(json.dumps(result["video"]), result["bytes"], "bytes:", path, flush=True)
    finally:
        browser.quit()
    return result


def graphics(folder, program):
    browser = Program(program, folder)
    try:
        browser.place(True)
        browser.open(check.YOUTUBE)
        time.sleep(15)
        result = browser.js("""
          const info = Cc["@mozilla.org/gfx/info;1"].getService(Ci.nsIGfxInfo);
          return { driver: info.adapterDriverVersion, card: info.adapterDescription, info: info.getInfo(),
                   drawnBy: window.windowUtils.layerManagerType,
                   features: info.getFeatureLog().features.map(one =>
                     [one.name, one.status, ...one.log.map(step => `${step.type}: ${step.status} ${step.message ?? ""}`)]) };""")
        print(json.dumps(result), flush=True)
    finally:
        browser.quit()
    return result


def wake_ups():
    """{thread: how often it began to run since its start}, for all threads on the PC."""
    if os.name != "nt":
        found = {}
        for path in glob.glob("/proc/[0-9]*/task/*/status"):
            try:
                with open(path) as file:
                    found[int(path.split("/")[4])] = sum(int(line.split()[1]) for line in file if "ctxt_switches" in line)
            except OSError:
                pass
        return found
    ntdll, size = ctypes.WinDLL("ntdll"), ctypes.c_ulong(1 << 22)
    while True:
        data = ctypes.create_string_buffer(size.value)
        status = ntdll.NtQuerySystemInformation(5, data, size, ctypes.byref(size)) & 0xFFFFFFFF  # SystemProcessInformation
        if status != 0xC0000004:  # too small
            break
        size.value += 1 << 20
    found, at = {}, 0
    while True:
        step, threads = struct.unpack_from("<II", data.raw, at)
        for number in range(threads):  # SYSTEM_THREAD_INFORMATION, 80 bytes each
            thread, = struct.unpack_from("<Q", data.raw, at + 256 + 80 * number + 48)
            found[thread], = struct.unpack_from("<I", data.raw, at + 256 + 80 * number + 64)
        if not step:
            return found
        at += step


def quiet(browser, seconds):
    """What all processes do during that time: [kind, website, processor ms per second, wake-ups per second, busiest threads]."""
    def look():
        found = browser.js("""
          const info = await ChromeUtils.requestProcInfo();
          return [["main", "", info]].concat(info.children.map(child => [child.type, child.origin || "", child])).map(([kind, site, one]) =>
            [one.pid, kind, site, one.cpuTime, one.threads.map(thread => [thread.tid, thread.name, thread.cpuTime])]);""")
        return found, wake_ups(), time.time()
    (before, woken, began), _ = look(), time.sleep(seconds)
    after, woken_later, ended = look()
    took, rows = ended - began, []
    for pid, kind, site, used, threads in after:
        old = next((one for one in before if one[0] == pid), None)
        if not old:
            rows.append([kind + " (new)", site, round(used / 1e6 / took, 2), 0, []])
            continue
        ran = {thread: spent for thread, _, spent in old[4]}
        lines = [[name, round((spent - ran.get(thread, 0)) / 1e6 / took, 2), round((woken_later.get(thread, 0) - woken.get(thread, 0)) / took, 1)]
                 for thread, name, spent in threads]
        rows.append([kind, site.replace("https://", "")[:40], round((used - old[3]) / 1e6 / took, 2), round(sum(line[2] for line in lines), 1),
                     [line for line in sorted(lines, key=lambda line: (-line[1], -line[2])) if line[1] >= 0.05 or line[2] >= 1][:12]])
    return sorted(rows, key=lambda row: -row[2])


FIVE = ["https://www.cnn.com/", "https://weather.com/", "https://www.theverge.com/", "https://www.youtube.com/", PAGE]


def idle(folder, program):
    # Not while TyTon does its daily jobs: on the first day it fetches thousands of certificates.
    later = {"tyton.upkeep.first_after": 60 * 60 * 1000}
    browser, result = Program(program, folder, later, prepared(program, folder)), {}
    try:
        browser.place(True)
        for name, addresses in (("empty tab", []), ("an article", [PAGE]), ("five websites", FIVE)):
            for number, address in enumerate(addresses):
                if number:
                    browser.js("window.tyton.tabs.open({ url: args[0] });", address)
                    time.sleep(8)
                else:
                    browser.open(address)
            time.sleep(60)  # what a page still loads, and TyTon's own tidying up
            rows = result[name] = quiet(browser, 60)
            print(f"{name}: {sum(row[2] for row in rows):.1f} ms of processor time and {sum(row[3] for row in rows):.0f} wake-ups a second", flush=True)
            for kind, site, used, woken, threads in rows:
                print(f"   {kind} {site}: {used} ms, {woken} wake-ups. " + ", ".join(f"{thread} {spent}/{often}" for thread, spent, often in threads), flush=True)
    finally:
        browser.quit()
    return result


def births(browser):
    """When each process began, in ms after the main one. {kind of process: ms}"""
    if os.name != "nt":
        return {}
    found = browser.js("""return (await ChromeUtils.requestProcInfo().then(info => [[info.pid, "main"], ...info.children.map(one => [one.pid, one.type])]));""")
    if browser.program.pid not in [pid for pid, _ in found]:
        found.append([browser.program.pid, "the engine's own starter"])
    kernel32, moments = ctypes.WinDLL("kernel32"), {}
    kernel32.OpenProcess.restype = ctypes.c_void_p
    for pid, kind in found:
        process, at = ctypes.c_void_p(kernel32.OpenProcess(0x1000, False, pid)), [ctypes.c_uint64() for _ in range(4)]
        if kernel32.GetProcessTimes(process, *map(ctypes.byref, at)):
            moments[kind] = min(at[0].value, moments.get(kind, 1 << 63))
        kernel32.CloseHandle(process)
    return {f"process: {kind}": round((at - moments["main"]) / 10000) for kind, at in moments.items() if kind != "main"}


def start(folder, program, *names):
    rounds, names = rounds_and(names, 5)
    profile, starts, result = prepared(program, folder), {name: [] for name in names or ["as it is"]}, {}
    for _ in range(rounds):
        for name, times in starts.items():
            browser = Program(program, folder, STARTS[name], profile)
            try:
                time.sleep(3)
                times.append(browser.js("""
                  const info = Services.startup.getStartupInfo();
                  return Object.fromEntries(Object.entries(info).filter(([name, at]) => name !== "process" && at instanceof Date)
                    .map(([name, at]) => [name, at - info.process]).concat([["paint", window.performance.getEntriesByType("paint")[0]
                      ? Math.round(window.performance.timeOrigin + window.performance.getEntriesByType("paint")[0].startTime - info.process) : -1]]));"""))
                times[-1].update(births(browser))
            finally:
                browser.quit()
    for name, times in starts.items():
        moments = {moment for one in times for moment in one}
        medians = {moment: statistics.median(one[moment] for one in times if moment in one) for moment in moments}
        result[name] = dict(sorted(medians.items(), key=lambda one: one[1]))
        print(f"{name}: {json.dumps(result[name])}", flush=True)
    return result


def startup(folder, program):
    path, extra = os.path.join(folder, "startup-raw.json"), {
        "MOZ_PROFILER_STARTUP": "1", "MOZ_PROFILER_STARTUP_ENTRIES": str(1 << 24), "MOZ_PROFILER_STARTUP_INTERVAL": "1",
        "MOZ_PROFILER_STARTUP_FEATURES": "js,cpu,stackwalk,mainthreadio", "MOZ_PROFILER_STARTUP_FILTERS": "*"}
    profile = prepared(program, folder)
    os.environ.update(extra)
    try:
        browser = Program(program, folder, None, profile)
    finally:
        for name in extra:
            os.environ.pop(name, None)
    try:
        time.sleep(3)
        # Now and not at the end, when the process for the graphics card doesn't tell its part.
        browser.js("""await IOUtils.writeJSON(args[0], await Services.profiler.getProfileDataAsync());
                      await Services.profiler.StopProfiler();""", path)
        result = browser.js("""
          const info = Services.startup.getStartupInfo();
          return Object.fromEntries(Object.entries(info).filter(([, at]) => at instanceof Date).map(([name, at]) => [name, at - info.process]));""")
    finally:
        browser.quit()
    print(json.dumps(result), os.path.getsize(path), "bytes:", path, flush=True)
    return result


def main():
    folder, part, *others = sys.argv[1:]
    if os.name == "nt":
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000003)  # the screen stays on, or nothing gets drawn
    folder = os.path.abspath(folder)
    os.makedirs(folder, exist_ok=True)
    others = [os.path.abspath(one) if os.path.exists(one) else one for one in others]
    result = globals()[part](folder, *others)
    with open(os.path.join(folder, part + ".json"), "w", encoding="utf-8") as file:
        json.dump(result, file, indent=1)


if __name__ == "__main__":
    main()
