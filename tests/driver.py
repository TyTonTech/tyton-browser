"""Starts TyTon's window on the engine and drives it like a user would.

Real mouse and keyboard input goes through xdotool; questions about the window's state go
through the engine's own test connection (Marionette).
"""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time

from connection import Connection

HERE = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.environ.get("TYTON_ENGINE", os.path.join(HERE, "..", "firefox-linux"))
APP = os.environ.get("TYTON_APP", os.path.join(HERE, "..", "tyton", "window"))
# Whether everything around the engine is TyTon's, or Firefox's own files are there too.
OWN_BUILD = os.path.samefile(ENGINE, APP)
# Whether the engine is compiled from TyTon's own source, with the ad blocker in it.
HAS_SHIELD = OWN_BUILD and not os.path.exists(os.path.join(ENGINE, "stand-ins.json"))
PROGRAM = "tyton" if os.path.exists(os.path.join(ENGINE, "tyton")) else "firefox"
SIZE = (1400, 900)

PREFS = {
    "marionette.port": 0,
    "remote.prefs.recommended": False,  # keeps TyTon's own settings, such as blocked pop-ups
    "browser.dom.window.dump.enabled": True,
    "devtools.console.stdout.chrome": True,
    # No outside servers in tests.
    "services.settings.server": "data:,#remote-settings-dummy/v1",
    "media.gmp-manager.updateEnabled": False,
    # The engine ignores clicks in the first tenth of a second of a page; tests are that fast.
    "dom.input_events.security.minNumTicks": 0,
    "dom.input_events.security.minTimeElapsedInMS": 0,
    # To run all tests under other conditions, such as a fast screen: TYTON_PREFS='{"layout.frame_rate": 540}'
    **json.loads(os.environ.get("TYTON_PREFS", "{}")),
}


class Browser(Connection):
    def __init__(self, *args, profile=None, prefs=None, before_start=None, alone=True, engine=ENGINE):
        self.own_profile = profile is None
        self.profile = profile or tempfile.mkdtemp(prefix="tyton-test-")
        with open(os.path.join(self.profile, "user.js"), "w") as file:
            for name, value in {**PREFS, **(prefs or {})}.items():
                file.write(f"user_pref({json.dumps(name)}, {json.dumps(value)});\n")
        if before_start:
            before_start(self.profile)
        self.processes = []
        read, write = os.pipe()
        self._start(["Xvfb", "-r", "-displayfd", str(write), "-screen", "0", "%dx%dx24" % SIZE], pass_fds=[write])
        os.close(write)
        self.display = ":" + os.fdopen(read).readline().strip()
        self.env = {
            **os.environ,
            "DISPLAY": self.display,
            "LD_LIBRARY_PATH": engine,
            "MOZ_DISABLE_CONTENT_SANDBOX": "1",
            "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1",
            "NO_AT_BRIDGE": "1",
        }
        for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
            self.env.pop(name, None)
        self._start(["openbox"], env=self.env)
        self.log_path = os.path.join(self.profile, "log.txt")
        self.log = open(self.log_path, "w")
        active = os.path.join(self.profile, "MarionetteActivePort")
        if os.path.exists(active):
            os.remove(active)
        self.started = time.time()
        if not alone:
            # A second start reaches the running browser over this (on Windows: over a window message).
            bus = self._start(["dbus-daemon", "--session", "--nofork", "--nopidfile", "--print-address"], stdout=subprocess.PIPE)
            self.env["DBUS_SESSION_BUS_ADDRESS"] = bus.stdout.readline().decode().strip()
        # TyTon's own program knows by itself what belongs to it.
        app = [] if PROGRAM == "tyton" else ["-app", os.path.join(APP, "application.ini")]
        self.command_line = [os.path.join(engine, PROGRAM), *app, "--profile", self.profile]
        options = ["--marionette", "--no-remote"] if alone else ["--marionette"]
        self.program = self._start([*self.command_line, *options, *args],
                                   env=self.env, stdout=self.log, stderr=self.log)
        try:
            self._connect(active)
        except Exception:
            print(self.log_text()[-3000:])
            self.close()
            raise

    def _start(self, command, **options):
        options.setdefault("stdout", subprocess.DEVNULL)
        options.setdefault("stderr", subprocess.DEVNULL)
        process = subprocess.Popen(command, **options)
        self.processes.append(process)
        return process

    def start_again(self, *args, folder=None):
        """What happens when another program starts TyTon with these arguments while it runs."""
        subprocess.run([*self.command_line, *args], env=self.env, cwd=folder, check=True, timeout=15,
                       stdout=self.log, stderr=self.log)

    # ---- Test connection ----

    def _connect(self, active):
        self.wait(lambda: os.path.exists(active) and open(active).read().strip(), "the test connection", 40)
        self.connect(int(open(active).read()))

    # ---- Mouse and keyboard ----

    def xdo(self, *args):
        subprocess.run(["xdotool", *map(str, args)], env=self.env, check=True, stdout=subprocess.DEVNULL)

    def center(self, selector):
        """Where an element of the window is on the screen."""
        return self.value(
            """(() => { const element = document.querySelector(args[0]);
                 const box = window.windowUtils.getElementBoundingScreenRect ? element.getBoundingClientRect() : null;
                 return [window.mozInnerScreenX + box.left + box.width / 2, window.mozInnerScreenY + box.top + box.height / 2].map(Math.round); })()""",
            selector)

    def center_in_page(self, selector):
        return self.in_page(
            "(() => { const box = document.querySelector(%s).getBoundingClientRect();"
            " return [mozInnerScreenX + box.left + box.width / 2, mozInnerScreenY + box.top + box.height / 2].map(Math.round); })()"
            % json.dumps(selector))

    def click_at(self, x, y, button=1, keys=None):
        self.xdo("mousemove", x, y)
        time.sleep(0.05)
        if keys:
            self.xdo("keydown", keys, "click", button, "keyup", keys)
        else:
            self.xdo("click", button)
        time.sleep(0.1)

    def click(self, selector, **options):
        self.click_at(*self.center(selector), **options)

    def click_in_page(self, selector, **options):
        self.click_at(*self.center_in_page(selector), **options)

    def key(self, *keys):
        for key in keys:
            self.xdo("key", "--clearmodifiers", key)
            time.sleep(0.05)

    def type(self, text):
        self.xdo("type", "--delay", "15", text)

    def save_as(self, path):
        """Fills in the system's window for saving a file."""
        search = ["xdotool", "search", "--onlyvisible", "--name", "^Save"]
        self.wait(lambda: subprocess.run(search, env=self.env, capture_output=True).stdout, "the window to save files")
        time.sleep(0.5)
        self.key("ctrl+a")
        self.type(str(path))
        time.sleep(0.5)
        self.key("Return")
        self.wait(lambda: os.path.exists(path), "the file")

    def shot(self, path):
        subprocess.run(["import", "-window", "root", path], env=self.env, check=True)

    def reset(self, url):
        """Back to one window with one tab that shows this address."""
        self.key("Escape")
        self.js("""
          const [first, ...others] = Services.wm.getEnumerator("navigator:browser");
          for (const other of others) {
            other.close();
          }
          first.fullScreen = false;
          first.focus();
          const { tabs } = first.tyton;
          const tab = tabs.open({ url: args[0] });
          for (const other of [...tabs.list]) {
            if (other !== tab) { await tabs.close(other, { ask: false }); }
          }
          tabs.closed = [];
        """, url)
        self.wait_js("[...Services.wm.getEnumerator('navigator:browser')].length === 1")
        self.wait_loaded(url)
        self.wait(lambda: self.in_page("document.hasFocus()"), "the page to have the keyboard")

    # ---- Looking around ----

    def log_text(self):
        with open(self.log_path, errors="replace") as file:
            return file.read()

    def problems(self):
        """Errors that TyTon's own files caused."""
        lines = self.log_text().splitlines()
        return [line for line in lines if "://tyton" in line and "error" in line.lower()]

    def memory(self):
        """Private and proportional memory of all of the browser's processes, in MB."""
        total = {}
        for name in os.listdir("/proc"):
            if not name.isdigit():
                continue
            try:
                with open(f"/proc/{name}/environ", "rb") as file:
                    if f"DISPLAY={self.display}".encode() not in file.read().split(b"\0"):
                        continue
                with open(f"/proc/{name}/cmdline") as file:
                    command = file.read().split("\0")
                if PROGRAM not in command[0]:
                    continue
                with open(f"/proc/{name}/smaps_rollup") as file:
                    pss = next(int(line.split()[1]) for line in file if line.startswith("Pss:"))
                kind = command[-2] if len(command) > 2 and "-contentproc" in command else "window"
                total[f"{name} {kind}"] = round(pss / 1024, 1)
            except (FileNotFoundError, ProcessLookupError, PermissionError, StopIteration):
                continue
        return total

    # ---- Ending ----

    def close(self):
        try:
            self.js("window.setTimeout(() => Services.startup.quit(Ci.nsIAppStartup.eForceQuit), 0);")
            self.program.wait(15)
        except Exception:
            pass
        for process in reversed(self.processes):
            if process.poll() is None:
                process.send_signal(signal.SIGTERM)
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
        self.log.close()
        if self.own_profile:
            shutil.rmtree(self.profile, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
