"""vpn-on-pc.py <engine folder with the VPN window> <tyton-vpn.exe> <test folder>

VPN tabs on Windows with the real Tor network, beside the installed browser and with a profile of its own. The window
shows for a minute or two. Prints what it found; addresses are never printed, only whether they differ.
"""
import hashlib
import http.server
import json
import os
import subprocess
import sys
import threading
import time

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), where) for where in ("", "../tests")]
from connection import Connection

engine, program, folder = map(os.path.abspath, sys.argv[1:])
os.makedirs(folder)  # a folder that is there already isn't ours
profile = os.path.join(folder, "profile")
os.makedirs(profile)
data = open(program, "rb").read()


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
PREFS = {
    "marionette.port": 0,
    "remote.prefs.recommended": False,
    "media.volume_scale": "0.0",
    "network.dns.notifyResolution": True,
    "devtools.jsonview.enabled": False,  # the check's answer is read as text
    "tyton.vpn.stay": 2,
    "tyton.vpn.program": json.dumps({"address": f"http://127.0.0.1:{server.server_port}/", "sha256": hashlib.sha256(data).hexdigest()}),
}
with open(os.path.join(profile, "user.js"), "w") as file:
    file.writelines(f"user_pref({json.dumps(name)}, {json.dumps(value)});\n" for name, value in PREFS.items())


def count():
    listed = subprocess.run(["tasklist", "/fo", "csv", "/nh"], capture_output=True, text=True).stdout
    return [line for line in listed.splitlines() if "tyton-vpn" in line.lower()]


class Browser(Connection):
    def log_text(self):
        return ""


browser = Browser()
results = {"program, MB": round(len(data) / 1e6, 1)}
browser.program = subprocess.Popen(
    [os.path.join(engine, "tyton.exe"), "--profile", profile, "--marionette", "--no-remote", "about:blank"],
    env={**os.environ, "MOZ_REMOTE_ALLOW_SYSTEM_ACCESS": "1"},
    # As from the desktop, so without input and output. A log here once hid that the VPN didn't work without one.
    creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
VPN = "ChromeUtils.importESModule('resource://tyton/modules/Vpn.sys.mjs').Vpn"
CHECK = "https://check.torproject.org/api/ip"


def go(url, seconds=90):
    before = time.time()
    browser.js("tyton.navigate(args[0]);", url)
    time.sleep(0.3)
    browser.wait(lambda: not browser.value("tyton.tabs.active.loading"), url, seconds)
    return round(time.time() - before, 1)


def answer():
    go(CHECK)
    return json.loads(browser.in_page("document.body.textContent"))


try:
    active = os.path.join(profile, "MarionetteActivePort")
    browser.wait(lambda: os.path.exists(active) and open(active).read().strip(), "the test connection", 60)
    browser.connect(int(open(active).read()))
    browser.js("""window.lookedUp = [];
      Services.obs.addObserver((_subject, _topic, host) => window.lookedUp.push(host), "dns-resolution-request");""")

    def connect():
        before = time.time()
        browser.js("await tyton.tabs.setVpn(tyton.tabs.active, true);")
        browser.wait(lambda: browser.value(VPN + ".state") in ("on", "failed"), "the connection", 200)
        assert browser.value(VPN + ".state") == "on", "The VPN didn't connect"
        return round(time.time() - before, 1)

    results["first connection, s"] = connect()
    hidden = answer()
    results["goes through Tor"] = hidden["IsTor"]
    pages = {}
    for url in ("https://example.com/", "https://en.wikipedia.org/wiki/Main_Page", "https://www.youtube.com/", "http://neverssl.com/"):
        try:
            pages[url] = go(url)
        except TimeoutError:
            pages[url] = "over 90"
    results["pages, s"] = pages
    results["memory of the program"] = count()
    names = ("example.com", "wikipedia.org", "wikimedia.org", "youtube.com", "ytimg.com", "neverssl.com", "torproject.org", "ggpht.com", "gstatic.com")
    results["names looked up past the VPN"] = [host for host in browser.js("return window.lookedUp;") if host.endswith(names)]
    browser.js("tyton.tabs.open();")
    plain = answer()
    results["a normal tab goes through Tor"] = plain["IsTor"]
    results["the addresses differ"] = plain["IP"] != hidden["IP"]
    # The connection breaks: nothing may load.
    browser.js("tyton.tabs.show(tyton.tabs.list[0]);")
    subprocess.run(["taskkill", "/f", "/im", f"tyton-vpn-{hashlib.sha256(data).hexdigest()[:12]}.exe"], capture_output=True)
    browser.wait(lambda: browser.value(VPN + ".state") == "failed", "it to notice", 10)
    browser.js("tyton.tabs.active.page.browsingContext.loadURI(Services.io.newURI('https://example.org/'), { triggeringPrincipal: Services.scriptSecurityManager.getSystemPrincipal() });")
    # A page such as YouTube's stays on show for a moment until the error page takes its place.
    browser.wait(lambda: "example.org" in browser.value("tyton.tabs.active.page.documentURI.spec"), "the error page", 15)
    results["after it broke"] = {
        "address of the page": browser.value("tyton.tabs.active.page.documentURI.spec.slice(0, 60)"),
        "looked up": "example.org" in browser.js("return window.lookedUp;"),
    }
    results["second connection, s"] = (lambda before: (browser.js("tyton.tabs.reload(tyton.tabs.active);"), browser.wait(
        lambda: browser.value(VPN + ".state") == "on", "the connection again", 120), round(time.time() - before, 1))[2])(time.time())
    browser.js("await tyton.tabs.close(tyton.tabs.list[0], { ask: false });")
    time.sleep(5)
    results["still runs after the last VPN tab"] = count()
    browser.js("tyton.tabs.open();")
    connect()
    browser.js("window.setTimeout(() => Services.startup.quit(Ci.nsIAppStartup.eForceQuit), 0);")
    browser.program.wait(20)
    time.sleep(2)
    results["still runs after the browser"] = count()
finally:
    if browser.program.poll() is None:
        subprocess.run(["taskkill", "/f", "/t", "/pid", str(browser.program.pid)], capture_output=True)
    print(json.dumps(results, indent=1))
