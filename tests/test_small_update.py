"""A small update from beginning to end: made with tools/make-small-update.py from the packed program, offered by a
stand-in for GitHub, fetched by the real starter, and shown by the engine. Needs `cargo build` in launcher/."""

import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

import pytest

from driver import ENGINE, HERE, Browser

ROOT = os.path.dirname(HERE)
STARTER = os.path.join(ROOT, "launcher", "target", "debug", "tyton-browser")
PROJECT = "/TyTonTech/tyton-browser/releases"
SMALL, WHOLE = "tyton-small-update.bin", "tyton-engine.tar.zst"
OFTEN = {"tyton.upkeep.first_after": 50}
BUTTON = "!document.getElementById('update').hidden"

pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(ENGINE, "omni.ja")) or not os.path.exists(STARTER),
                                reason="needs the packed program and the starter")


class GitHub:
    """Has one release."""

    def __init__(self):
        self.files = {}
        self.version = "0.0.1"
        self.asked = []
        page = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                name = self.path.rsplit("/", 1)[1]
                page.asked.append(name)
                answer = page.release() if name == "latest" else page.files[name]
                self.send_response(200)
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            def log_message(self, *_):
                pass

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.address = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def release(self):
        assets = [{"name": name, "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                   "browser_download_url": f"https://github.com{PROJECT}/download/v{self.version}/{name}"}
                  for name, data in self.files.items()]
        return json.dumps({"tag_name": f"v{self.version}", "assets": assets}).encode()


class Broken(Browser):
    """One whose window doesn't get far enough to be asked anything."""

    def _connect(self, _):
        self.wait(lambda: "Toolbar.sys.mjs" in self.log_text(), "the error", 20)
        window = ["xdotool", "search", "--onlyvisible", "--class", "."]
        self.wait(lambda: subprocess.run(window, env=self.env, capture_output=True).stdout, "the empty window", 10)


class Place:
    def __init__(self, folder):
        self.folder = folder
        self.github = GitHub()
        self.source = self.path("source")
        subprocess.run(["git", "clone", "-q", ROOT, self.source], check=True)
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.com")
        self.built_from = self.git("rev-parse", "HEAD").strip()
        os.mkdir(self.path("profile"))
        os.mkdir(self.path("app"))
        shutil.copy(STARTER, self.path("app/tyton-browser"))
        subprocess.run(["cp", "-a", ENGINE, self.path("app/engine-0.5.1")], check=True)
        self.starter("--make-key", self.path("key"))
        os.environ["TYTON_TEST_KEY"] = open(self.path("key.pub")).read()
        os.environ["TYTON_TEST_SERVER"] = self.github.address

    def path(self, name):
        return os.path.join(self.folder, name)

    def git(self, *arguments):
        return subprocess.run(["git", *arguments], cwd=self.source, check=True, capture_output=True, text=True).stdout

    def starter(self, *arguments):
        return subprocess.run([self.path("app/tyton-browser"), *arguments]).returncode

    def publish(self, version, change):
        """Commits a change to the window's files and makes a release of it."""
        change(os.path.join(self.source, "tyton", "window"))
        self.git("add", "-A")
        self.git("commit", "-q", "-m", version)
        made = self.path(f"made-{version}")
        subprocess.run([sys.executable, os.path.join(self.source, "tools", "make-small-update.py"),
                        ENGINE, self.built_from, version, made], check=True)
        assert self.starter("--pack-small", made + "/small", self.path("key"), made + "/" + SMALL) == 0
        with open(made + "/" + SMALL, "rb") as file:
            # Asking for the whole one would show in `asked`; nobody has to be able to use it.
            self.github.files = {SMALL: file.read(), WHOLE: b"the whole version"}
        self.github.version = version
        self.github.asked.clear()

    def versions(self):
        return sorted(name for name in os.listdir(self.path("app")) if name.startswith("engine-"))

    def start(self, version, *addresses, kind=Browser):
        return kind(*addresses, engine=self.path(f"app/engine-{version}"), prefs=OFTEN, profile=self.path("profile"))


@pytest.fixture
def place():
    with tempfile.TemporaryDirectory(dir=os.path.dirname(ENGINE)) as folder:
        place = Place(folder)
        yield place
        place.github.server.shutdown()


def edit(name, old, new):
    def change(window):
        path = os.path.join(window, name)
        with open(path) as file:
            text = file.read()
        assert old in text
        with open(path, "w") as file:
            file.write(text.replace(old, new, 1))
    return change


def add_module(window):
    with open(os.path.join(window, "modules", "Added.sys.mjs"), "w") as file:
        file.write("export const added = 'a file that the engine was built without';\n")
    edit("modules/Upkeep.sys.mjs", "export const Upkeep = {",
         "import { added } from 'resource://tyton/modules/Added.sys.mjs';\nexport const Upkeep = {\n  added,")(window)


READ = "ChromeUtils.importESModule('resource://tyton/modules/Upkeep.sys.mjs').Upkeep.added"


def test_the_window_changes_and_the_engine_stays(place, site):
    place.publish("0.5.2", add_module)
    with place.start("0.5.1", site + "index.html") as browser:
        browser.wait_js(BUTTON)
        assert browser.value(READ + " ?? null") is None
    assert place.github.asked == ["latest", SMALL]
    assert place.versions() == ["engine-0.5.1", "engine-0.5.2"]
    library = "libxul.so"
    assert os.path.samefile(*(place.path(f"app/{version}/{library}") for version in place.versions()))
    with open(place.path("app/engine-0.5.2/omni.ja"), "rb") as made, open(place.path("made-0.5.2/engine/omni.ja"), "rb") as meant:
        assert made.read() == meant.read()

    # With the same profile, in which the engine keeps the scripts of the version before, ready to run.
    trial = place.path("app/engine-0.5.2/on-trial")
    assert os.path.exists(trial)
    with place.start("0.5.2", site + "index.html") as browser:
        browser.wait_loaded(site + "index.html")
        assert browser.value(READ) == "a file that the engine was built without"
        browser.wait(lambda: not os.path.exists(trial), "the end of the trial")
        browser.wait(lambda: place.versions() == ["engine-0.5.2"], "tidying up")
        assert not browser.value(BUTTON)

        # The next one is made from this one.
        place.publish("0.5.3", edit("modules/Added.sys.mjs", "a file", "still a file"))
        browser.js("await ChromeUtils.importESModule('resource://tyton/modules/Upkeep.sys.mjs').Upkeep.look();")
        browser.wait_js(BUTTON)
    assert place.github.asked == ["latest", SMALL]
    with place.start("0.5.3", site + "index.html") as browser:
        browser.wait_loaded(site + "index.html")
        assert browser.value(READ).startswith("still")


def test_an_update_that_breaks_the_window_goes_away_by_itself(place, site):
    place.publish("0.5.2", edit("modules/Toolbar.sys.mjs", "export class Toolbar {", "export class Toolbar { nonsense nonsense"))
    with place.start("0.5.1", site + "index.html") as browser:
        browser.wait_js(BUTTON)
    chosen = []
    for _ in range(3):
        # The starter says which version it is by starting it; this one only says its name.
        chosen.append(started(place))
        if chosen[-1] == "engine-0.5.2":
            with place.start("0.5.2", site + "index.html", kind=Broken) as browser:
                time.sleep(1)
                browser.key("alt+F4")  # all that the user can do with it
                browser.program.wait(10)
            assert os.path.exists(place.path("app/engine-0.5.2/on-trial"))
    assert chosen == ["engine-0.5.2", "engine-0.5.2", "engine-0.5.1"]

    with place.start("0.5.1", site + "index.html") as browser:
        browser.wait_loaded(site + "index.html")
        browser.wait(lambda: place.versions() == ["engine-0.5.1"], "tidying up")
        assert not browser.value(BUTTON)
        assert SMALL not in place.github.asked[2:], "it isn't fetched again"

        # What repairs it comes in as usual.
        place.publish("0.5.3", edit("modules/Toolbar.sys.mjs", " nonsense nonsense", ""))
        browser.js("await ChromeUtils.importESModule('resource://tyton/modules/Upkeep.sys.mjs').Upkeep.look();")
        browser.wait_js(BUTTON)
    assert started(place) == "engine-0.5.3"


def started(place):
    """Which version the starter starts: the programs are scripts for that moment."""
    said = place.path("said")
    if os.path.exists(said):
        os.remove(said)
    programs = [place.path(f"app/{version}/tyton") for version in place.versions()]
    for program in programs:
        os.rename(program, program + ".kept")
        with open(program, "w") as file:
            file.write(f'#!/bin/sh\necho "$(basename "$(dirname "$0")")" > "{said}.new"; mv "{said}.new" "{said}"\n')
        os.chmod(program, 0o755)
    place.starter()
    for _ in range(100):
        if os.path.exists(said):
            break
        time.sleep(0.05)
    for program in programs:
        if os.path.exists(program):
            os.replace(program + ".kept", program)
    with open(said) as file:
        return file.read().strip()
