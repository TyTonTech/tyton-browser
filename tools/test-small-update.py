"""test-small-update.py <debug build of the starter> <finished engine folder> <folder from make-small-update.py> <test folder> [key]

A small update on Windows, from a stand-in for GitHub on this computer to the running browser, beside the installed
one: with a folder and a profile of its own, and a key of its own unless it gets the one of the releases. The window shows for about 20 seconds. Then the way back.
"""
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

starter, engine, made, folder, *release_key = map(os.path.abspath, sys.argv[1:])
PROJECT = "/TyTonTech/tyton-browser/releases"
NAME = "tyton-small-update.bin"


def version_of(engine):
    with open(os.path.join(engine, "application.ini")) as file:
        return re.search(r"^Version=(\S+)", file.read(), re.M)[1]


old, new = version_of(engine), version_of(os.path.join(made, "engine"))
app = os.path.join(folder, "app")
os.makedirs(app)  # a folder that is there already isn't ours
own = shutil.copy(starter, os.path.join(app, "tyton-browser.exe"))
shutil.copytree(engine, os.path.join(app, "engine-" + old))
key, package = release_key[0] if release_key else os.path.join(folder, "key"), os.path.join(folder, NAME)
if not release_key:
    subprocess.run([own, "--make-key", key], check=True)
    os.environ["TYTON_TEST_KEY"] = open(key + ".pub").read()
subprocess.run([own, "--pack-small", os.path.join(made, "small"), key, package], check=True)
data = open(package, "rb").read()
asked = []


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        name = self.path.rsplit("/", 1)[1]
        asked.append(name)
        file = lambda name, data: {"name": name, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                                   "browser_download_url": f"https://github.com{PROJECT}/download/v{new}/{name}"}
        answer = data if name == NAME else json.dumps({"tag_name": "v" + new, "assets": [
            file(NAME, data), file("tyton-engine.tar.zst", b"not wanted")]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)

    def log_message(self, *_):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
threading.Thread(target=server.serve_forever, daemon=True).start()
os.environ["TYTON_TEST_SERVER"] = f"http://127.0.0.1:{server.server_port}"
failed = []


def check(what, fine):
    print("ok    " if fine else "FAILED", what)
    failed.extend([] if fine else [what])


def versions():
    return sorted(name for name in os.listdir(app) if name.startswith("engine-"))


def wait(condition, seconds):
    end = time.time() + seconds
    while time.time() < end and not condition():
        time.sleep(0.2)
    return condition()


def running():
    """The browser's processes from the test's folder, and no others: number and version."""
    find = ("Get-CimInstance Win32_Process -Filter \"Name='tyton.exe'\" | Where-Object { $_.ExecutablePath -like '"
            + app.replace("'", "''") + "\\*' } | ForEach-Object { \"$($_.ProcessId) $($_.ParentProcessId) $($_.ExecutablePath)\" }")
    lines = subprocess.run(["powershell", "-NoProfile", "-Command", find], capture_output=True, text=True).stdout.splitlines()
    return [(int(line.split()[0]), os.path.basename(os.path.dirname(line.split(None, 2)[2]))) for line in lines if line.strip()]


def start():
    subprocess.run([own, "--no-remote", "--profile", os.path.join(folder, "profile"), "about:blank"], check=True)


def stop():
    for process, _ in running():
        subprocess.run(["taskkill", "/F", "/PID", str(process)], capture_output=True)
    wait(lambda: not running(), 10)


os.mkdir(os.path.join(folder, "profile"))
trial = os.path.join(app, "engine-" + new, "on-trial")
began = time.time()
code = subprocess.run([own, "--update", old]).returncode
check(f"{len(data) // 1024} KB instead of the whole version, ready after {time.time() - began:.1f} s", code == 10)
check("nothing else was asked for: " + ", ".join(asked), asked == ["latest", NAME])
check("both versions are there", versions() == ["engine-" + old, "engine-" + new])
check("the engine takes its place on the disk once", os.path.samefile(*(os.path.join(app, one, "xul.dll") for one in versions())))
same = all(open(os.path.join(app, "engine-" + new, name), "rb").read() == open(os.path.join(made, "engine", name), "rb").read()
           for name in os.listdir(os.path.join(made, "engine")))
check("every file is the one of the whole version", same)
try:
    start()
    check("the new version runs", wait(lambda: any(version == "engine-" + new for _, version in running()), 15))
    check("its window works, so the trial ends", wait(lambda: not os.path.exists(trial), 40))
    check("the old version is gone, though they share the engine's files", wait(lambda: versions() == ["engine-" + new], 20))
    stop()

    # As if it had never worked.
    shutil.copytree(engine, os.path.join(app, "engine-" + old))
    with open(trial, "w") as file:
        file.write("2")
    start()
    check("after two starts that came to nothing, the old version runs",
          wait(lambda: any(version == "engine-" + old for _, version in running()), 15))
finally:
    stop()
check("and the new one isn't fetched again", subprocess.run([own, "--update", old]).returncode == 0 and asked[-1] == "latest")
check("only the old one is left", versions() == ["engine-" + old])
print("FAILED: " + "; ".join(failed) if failed else "All fine.")
sys.exit(bool(failed))
