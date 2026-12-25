"""record-profile.py <program> <engine source> <folder> [part ...]: records which of the engine's code runs how often,
so that a build can make just that code fast (PGO). The code has to be the same as in that build, and so have its parts:
Mozilla's own recording doesn't fit where TyTon was built differently.

The program has to be from build-tyton.ps1 -Variant record. Parts, all of them if none is given:
  corpus     the pages that Mozilla records its own builds with, from the engine's source, and JetStream
  drawing    3D (record-webgl.html), and MotionMark from the engine's source: canvas, SVG and moving parts of pages
  websites   what check-on-pc.py does: the ad blocker's lists, YouTube, Twitch, articles; and films as from a media server
  window     tabs, scrolling, searching a page and the address bar
  starts     starting and closing
Only when asked for:
  together   websites once more, but the main process draws: if the process for the graphics card doesn't write anything
Writes merged.profdata and en-US.log into the folder, for TYTON_PROFILE, and keeps what each part recorded: parts that
are done again replace only their own. The parts run side by side, each with a program and a folder of its own. A normal
program goes through the same parts, to try them, but records nothing.

The second recording: a program from build-tyton.ps1 -Variant again, which was tuned with the first recording and counts
once more. Each place that a function was copied to has counts of its own then. Put the first recording's merged.profdata
into the new folder as first.profdata before: it belongs into the new merged.profdata too.
"""

import ast
import hashlib
import http.server
import importlib
import json
import multiprocessing
import os
import random
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
check = importlib.import_module("check-on-pc")

# Where the pages expect to be, and what tells the page that runs them that they are done. From build/pgo/profileserver.py.
PORT, SPEEDOMETER_PORT, JETSTREAM_PORT = 8888, 8000, 8001
FOLDERS = {"/webkit/PerformanceTests/": "third_party/webkit/PerformanceTests", "/talos/": "testing/talos/talos"}
DONE = "globalThis.opener && globalThis.opener.postMessage({pgoBenchmarkDone: true}, '*');"
WITH_MESSAGE = {
    "/webkit/PerformanceTests/Speedometer/resources/main.js": "didFinishLastIteration: function () {",
    "/webkit/PerformanceTests/webaudio/webaudio-bench.js": "window.postMessage(_data, '*');",
    "/resources/main.mjs": "didFinishLastIteration(metrics) {",
}
# What else is changed in a page: Mozilla's list of pages ends the browser, and MotionMark takes five minutes.
CHANGED = {
    "/index.html": ("Quitter.quit();", "document.title = 'recorded';"),
    "/webkit/PerformanceTests/MotionMark/resources/runner/animometer.js": ('"test-interval": 30', '"test-interval": 10'),
}
PREFS = {
    "dom.disable_open_during_load": False,  # the pages open each other
    "dom.max_script_run_time": 0,
    "dom.timeout.enable_budget_timer_throttling": False,
    # A process that isn't let end by itself doesn't write what it recorded.
    "toolkit.shutdown.fastShutdownStage": 0,
    "dom.ipc.tabs.shutdownTimeoutSecs": 0,
}
ARTICLES = [
    "https://en.wikipedia.org/wiki/Web_browser", "https://en.wikipedia.org/wiki/New_York_City",
    "https://github.com/mozilla-firefox/firefox", "https://developer.mozilla.org/en-US/docs/Web/HTML",
]


class Program(check.Program):
    patience = 240  # writing down what was recorded takes a while
    kinds = {}  # what each process was for that lived until the end

    def quit(self, keep=None):
        self.kinds.update(self.js("""
          const info = await ChromeUtils.requestProcInfo();
          return [[info.pid, "main"], ...info.children.map(child => [child.pid, child.type])];"""))
        result = super().quit(keep)
        print("  closed:", json.dumps(result), flush=True)
        return result


class Pages(http.server.SimpleHTTPRequestHandler):
    """Mozilla's pages, where they expect to be."""

    protocol_version = "HTTP/1.1"
    source = images = root = ""

    def translate_path(self, path):
        path = urllib.parse.unquote(urllib.parse.urlsplit(path).path)
        for start, folder in [*FOLDERS.items(), ("/images/", self.images)]:
            if path.startswith(start):
                return os.path.join(self.source, folder, *path[len(start):].split("/"))
        return os.path.join(self.source, self.root, *path.split("/"))

    def do_GET(self):
        path = urllib.parse.urlsplit(self.path)
        if path.path == "/pgo-item":
            item = urllib.parse.parse_qs(path.query)
            print(f"  {item['outcome'][0]:8} {int(item['ms'][0]) / 1000:6.1f} s  {item['url'][0]}", flush=True)
            self.answer("", "text/plain")
        elif path.path == "/record-webgl.html":
            with open(os.path.join(HERE, "record-webgl.html"), encoding="utf-8") as file:
                self.answer(file.read(), "text/html")
        elif path.path == "/JetStreamDriver.js":
            self.answer(self.changed("", "") + f"globalThis.addEventListener('JetStreamDone', () => {{ {DONE} }});", "text/javascript")
        elif path.path in WITH_MESSAGE:
            anchor = WITH_MESSAGE[path.path]
            self.answer(self.changed(anchor, anchor + DONE), "text/javascript")
        elif path.path in CHANGED and self.root == "build/pgo":
            self.answer(self.changed(*CHANGED[path.path]), self.guess_type(path.path))
        else:
            super().do_GET()

    def changed(self, old, new):
        with open(self.translate_path(self.path), encoding="utf-8") as file:
            text = file.read()
        if old not in text:
            print(f"NOT FOUND in {self.path}: {old} (see build/pgo/profileserver.py)", flush=True)
        return text.replace(old, new, 1)

    def answer(self, text, kind):
        data = text.encode()
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


def serve(port, **values):
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), type("Served", (Pages,), values))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def pictures(source, folder):
    """The pictures that image_decoding.html wants, and their list."""
    with open(os.path.join(source, "build", "pgo", "profileserver.py"), encoding="utf-8") as file:
        wanted = next(ast.literal_eval(line.value) for line in ast.parse(file.read()).body
                      if isinstance(line, ast.Assign) and line.targets[0].id == "IMAGES")
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    for path in sum(wanted.values(), []):
        shutil.copyfile(os.path.join(source, *path.split("/")), os.path.join(folder, os.path.basename(path)))
    with open(os.path.join(folder, "list.json"), "w") as file:
        json.dump({kind: [os.path.basename(path) for path in paths] for kind, paths in wanted.items()}, file)
    return folder


def jetstream(source):
    """The benchmark that Mozilla's own recording has too, but its source doesn't. Fetched once (194 MB). Gives its folder."""
    with open(os.path.join(source, "taskcluster", "kinds", "fetch", "benchmarks.yml"), encoding="utf-8") as file:
        entry = file.read().split("pgo-extended-corpus:", 1)[1]
    url, digest = (re.search(rf"{name}: (\S+)", entry)[1] for name in ("url", "sha256"))
    target = os.path.join(HERE, "downloads", "jetstream-" + digest[:12])
    if not os.path.exists(target):
        os.makedirs(os.path.dirname(target), exist_ok=True)
        archive = target + ".tar.gz"
        with urllib.request.urlopen(url) as answer, open(archive, "wb") as file:
            shutil.copyfileobj(answer, file)
        with open(archive, "rb") as file:
            found = hashlib.file_digest(file, "sha256").hexdigest()
        if found != digest:
            raise RuntimeError(f"{url} isn't what Mozilla's list says: {found}")
        with tarfile.open(archive) as file:
            file.extractall(target + ".new", filter="data")
        [inner] = os.listdir(target + ".new")
        os.rename(os.path.join(target + ".new", inner), target)
        os.rmdir(target + ".new")
        os.remove(archive)
    return target


def corpus(program, source, folder):
    images = pictures(source, os.path.join(folder, "images"))
    servers = [serve(PORT, source=source, images=images, root="build/pgo"),
               serve(SPEEDOMETER_PORT, source=source, root="third_party/webkit/PerformanceTests/Speedometer3")]
    try:
        servers.append(serve(JETSTREAM_PORT, source=jetstream(source)))
    except Exception as error:
        print(f"  without JetStream: {error}", flush=True)
    browser = Program(program, folder, PREFS)
    try:
        browser.place(False)
        check.lists(browser)  # the ad blocker looks at these pages like at any others
        browser.open(f"http://localhost:{PORT}/index.html?extendedCorpus={str(len(servers) == 3).lower()}")
        browser.wait(lambda: browser.js("return tyton.tabs.list.some(tab => tab.title === 'recorded');"), "all pages", 1800)
    finally:
        browser.quit()
        for server in servers:
            server.shutdown()


def drawing(program, source, folder):
    server = serve(PORT, source=source, root="build/pgo")
    browser = Program(program, folder, PREFS)
    try:
        browser.place(False)
        browser.open(f"http://localhost:{PORT}/record-webgl.html")
        browser.wait(lambda: browser.value("tyton.tabs.active.title") != "WebGL", "the 3D scenes", 120)
        print("  3D:", browser.value("tyton.tabs.active.title"), flush=True)
        browser.open(f"http://localhost:{PORT}/webkit/PerformanceTests/MotionMark/index.html")
        browser.in_page("document.querySelector('#intro button').click()")
        browser.wait(lambda: browser.in_page("!!document.querySelector('#results.selected')"), "MotionMark", 300)
        print("  MotionMark:", browser.in_page("document.querySelector('#results .score').textContent"), flush=True)
    finally:
        browser.quit()
        server.shutdown()


def websites(program, source, folder, prefs=PREFS):
    browser = Program(program, folder, prefs)
    try:
        browser.place(False)
        for part in ("lists", "requests", "youtube", "twitch", "protected", "pages", "films"):
            began = time.time()
            try:
                getattr(check, part)(browser)
                print(f"  {part}: {time.time() - began:.0f} s", flush=True)
            except Exception as error:
                print(f"  {part} FAILED: {str(error)[:300]}", flush=True)
    finally:
        browser.quit()


def together(program, source, folder):
    websites(program, source, folder, {**PREFS, "layers.gpu-process.enabled": False})


def scroll(browser, times):
    for _ in range(times):
        browser.js("windowUtils.sendWheelEvent(700, 500, 0, args[0], 0, 0, 0, 0, Math.sign(args[0]), 0);", random.choice([120, 120, 120, -120]))
        time.sleep(0.05)


def window(program, source, folder):
    browser = Program(program, folder, PREFS)
    try:
        browser.place(False)
        for url in ARTICLES:
            browser.js("tyton.tabs.open({ url: args[0] });", url)
            time.sleep(4)
            scroll(browser, 40)
        for _ in range(30):
            browser.js("tyton.tabs.showNext(1);")
            time.sleep(0.3)
        for text in ("wiki", "new york weather", "git", "https://en.wiki"):
            for end in range(1, len(text) + 1):
                browser.js("""
                  const field = document.getElementById("address");
                  field.focus();
                  field.value = args[0];
                  field.dispatchEvent(new InputEvent("input", { bubbles: true }));""", text[:end])
                time.sleep(0.05)
        for _ in range(len(ARTICLES)):
            browser.js("await tyton.tabs.close(tyton.tabs.active);")
            time.sleep(0.5)
        for _ in range(len(ARTICLES)):
            browser.js("tyton.tabs.reopen();")
            time.sleep(2)
    finally:
        browser.quit()


def starts(program, source, folder):
    kept = os.path.join(folder, "started")
    shutil.rmtree(kept, ignore_errors=True)
    browser = Program(program, folder, PREFS)
    try:
        check.lists(browser)
        browser.open(ARTICLES[0])
    finally:
        browser.quit(keep=kept)
    log = os.path.join(folder, "en-US.log")
    if os.path.exists(log):
        os.remove(log)
    for _ in range(8):
        # Which of its own files the program reads, and in which order: that is how they get packed.
        os.environ["MOZ_JAR_LOG_FILE"] = log
        try:
            browser = Program(program, folder, PREFS, kept)
        finally:
            del os.environ["MOZ_JAR_LOG_FILE"]
        try:
            browser.open(ARTICLES[0])
            time.sleep(1)
        finally:
            browser.quit()


def merge(tool, target, sources):
    # Hundreds of names are too many for one command in Windows.
    names = target + ".names"
    with open(names, "w", encoding="utf-8") as file:
        file.writelines(source + "\n" for source in sources)
    # Without the small jump functions for pointers to virtual functions (??_9...): when the
    # recording says that one always goes to the same place, clang 22 makes a wrong call of it
    # ("cannot guarantee tail call due to mismatched varargs") and the build stops.
    leave_out = r"--no-function=(^|;)\?\?_9"
    subprocess.run([tool, "merge", leave_out, "-o", target, "-input-files=" + names], check=True)
    os.remove(names)
    print(f"{target}: {os.path.getsize(target) / 1e6:.0f} MB from {len(sources)} files", flush=True)


def record(part, program, source, folder, tool):
    """One part, in a folder of its own. What it recorded goes into <folder>/<part>.profdata."""
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    own = os.path.join(folder, part)
    shutil.rmtree(own, ignore_errors=True)
    raw = os.path.join(own, "raw")
    os.makedirs(raw)
    os.environ["LLVM_PROFILE_FILE"] = os.path.join(raw, "%p_%m.profraw")
    print(part, flush=True)
    began = time.time()
    try:
        globals()[part](program, source, own)
    except Exception as error:
        print(f"{part} FAILED: {str(error)[:1000]}", flush=True)
    time.sleep(5)
    written = [os.path.join(raw, name) for name in os.listdir(raw) if os.path.getsize(os.path.join(raw, name))]
    processes = {int(re.match(r"\d+", os.path.basename(path))[0]) for path in written}
    print(f"{part}: {time.time() - began:.0f} s, {len(processes)} processes wrote {sum(map(os.path.getsize, written)) / 1e6:.0f} MB.",
          "Of those that lived until the end, these did not:",
          ", ".join(kind for pid, kind in Program.kinds.items() if pid not in processes) or "none", flush=True)
    if written:
        merge(tool, os.path.join(folder, part + ".profdata"), written)
        shutil.rmtree(raw)
    if os.path.exists(os.path.join(own, "en-US.log")):
        shutil.copyfile(os.path.join(own, "en-US.log"), os.path.join(folder, "en-US.log"))


def main():
    program, source, folder, *parts = sys.argv[1:]
    program, source, folder = map(os.path.abspath, (program, source, folder))
    os.makedirs(folder, exist_ok=True)
    tool = os.environ.get("LLVM_PROFDATA") or shutil.which("llvm-profdata") or os.path.expanduser("~/.mozbuild/clang/bin/llvm-profdata.exe")
    parts = parts or ["corpus", "drawing", "websites", "window", "starts"]
    one_port = [part for part in parts if part in ("corpus", "drawing")]  # these take turns

    def run(line):
        for part in line:
            process = multiprocessing.Process(target=record, args=(part, program, source, folder, tool))
            process.start()
            process.join()

    lines = [threading.Thread(target=run, args=(line,)) for line in [one_port, *([part] for part in parts if part not in one_port)]]
    for line in lines:
        line.start()
    for line in lines:
        line.join()
    recorded = [os.path.join(folder, name) for name in sorted(os.listdir(folder)) if name.endswith(".profdata") and name != "merged.profdata"]
    if recorded:
        merge(tool, os.path.join(folder, "merged.profdata"), recorded)


if __name__ == "__main__":
    main()
