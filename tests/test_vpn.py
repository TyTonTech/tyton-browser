"""VPN tabs. The program that connects them is a stand-in here (vpn-program.py)."""

import hashlib
import json
import os
import shutil
import socket
import subprocess
import time

import pytest

from conftest import SITE
from driver import Browser

HERE = os.path.dirname(os.path.abspath(__file__))
START = "http://start.test/leaks.html"


class Vpn(Browser):
    def requests(self):
        """What went through the VPN: (website, host, port)."""
        try:
            return [tuple(line.split()) for line in open(self.vpn_log)]
        except FileNotFoundError:
            return []

    def hosts(self):
        return {host for _, host, _ in self.requests()}

    def go(self, url):
        self.js("tyton.navigate(args[0]);", url)
        self.wait_loaded(url)

    def looked_up(self):
        return set(self.js("return globalThis.lookedUp ?? window.lookedUp;"))


@pytest.fixture
def start(site, tmp_path, monkeypatch):
    """Starts a browser. `how` is what the stand-in does, `right` whether it is the expected file."""
    running = []
    name = f"vpn-program-{os.getpid()}"  # the groups of run.sh share the folder
    served = os.path.join(SITE, name)
    shutil.copy(os.path.join(HERE, "vpn-program.py"), served)

    def begin(how="", right=True, prefs=None, **options):
        log = str(tmp_path / f"vpn{len(running)}")
        for variable, value in {"VPN_LOG": log, "VPN_TO": site.split(":")[-1].strip("/"), "VPN_HOW": how}.items():
            monkeypatch.setenv(variable, value)
        sha256 = hashlib.sha256(open(served, "rb").read()).hexdigest() if right else "0" * 64
        browser = Vpn(site + "index.html", prefs={
            "tyton.vpn.program": json.dumps({"address": site + name, "sha256": sha256}),
            "tyton.vpn.stay": 0,
            "network.dns.notifyResolution": True,
            **(prefs or {}),
        }, **options)
        running.append(browser)
        browser.vpn_log = log
        browser.wait_loaded(site + "index.html")
        browser.js("""
          window.lookedUp = [];
          Services.obs.addObserver((_subject, _topic, host) => window.lookedUp.push(host), "dns-resolution-request");
        """)
        return browser

    yield begin
    for browser in running:
        browser.close()
    os.remove(served)


@pytest.fixture
def vpn(start):
    """A browser with a VPN tab on the page that tries every way out."""
    browser = start()
    browser.click("#vpn")
    browser.wait_js("tyton.tabs.active.vpn")
    browser.go(START)
    return browser


def state(browser):
    return browser.value("ChromeUtils.importESModule('resource://tyton/modules/Vpn.sys.mjs').Vpn.state")


def test_everything_of_the_tab_goes_through(vpn):
    wanted = {f"{name}.test" for name in ("start", "picture", "frame", "fetched", "socket", "beacon", "worker")}
    vpn.wait(lambda: wanted <= vpn.hosts(), "all requests")
    time.sleep(1)
    assert not [host for host in vpn.looked_up() if host.endswith(".test")]
    # One website, one way through the network, also for what others send to its page.
    assert {website for website, _, _ in vpn.requests()} == {"start.test"}


def test_other_tabs_do_not(vpn, site):
    before = len(vpn.requests())
    vpn.js("tyton.tabs.open({ url: args[0] });", site + "two.html")
    vpn.wait_loaded(site + "two.html")
    vpn.js("tyton.tabs.open({ url: args[0] });", "http://direct.test/")
    vpn.wait(lambda: "direct.test" in vpn.looked_up(), "the other tab to look it up itself")
    assert "direct.test" not in vpn.hosts()
    assert len(vpn.requests()) == before or not vpn.value("tyton.tabs.active.vpn")


@pytest.mark.parametrize("id", ["new", "named"])
def test_pages_that_it_opens_too(vpn, id):
    vpn.click_in_page("#" + id)
    vpn.wait_loaded(f"http://{id}.test/two.html")
    assert vpn.value("tyton.tabs.active.vpn && tyton.tabs.list.length === 2")
    assert f"{id}.test" in vpn.hosts() and f"{id}.test" not in vpn.looked_up()


def test_pop_up_windows_and_new_windows_too(vpn):
    vpn.in_page("void open('http://popup.test/two.html', '', 'width=300,height=300')")
    vpn.wait_js("tyton.requests && document.querySelector('.request:not([hidden]) button')")
    time.sleep(0.6)
    vpn.click(".request:not([hidden]) button")
    vpn.wait(lambda: "popup.test" in vpn.hosts(), "the pop-up")
    vpn.js("tyton.openLink('http://window.test/two.html', { where: 'window', principal: tyton.tabs.active.page.contentPrincipal });")
    vpn.wait(lambda: "window.test" in vpn.hosts(), "the new window")
    assert not {"window.test", "popup.test"} & vpn.looked_up()


def test_reloading_past_the_cache_does_not_go_past_the_vpn(vpn):
    before = len(vpn.requests())
    vpn.key("ctrl+shift+r")
    vpn.wait(lambda: len(vpn.requests()) > before, "the page to load again")
    time.sleep(0.5)
    assert "start.test" not in vpn.looked_up()


def test_calls_are_refused(vpn, site):
    call = """(async () => {
      const call = new RTCPeerConnection();
      call.createDataChannel("");
      try { await call.setLocalDescription(); return "allowed"; } catch (error) { return error.name; }
    })()"""
    assert vpn.in_page(call) != "allowed"
    vpn.js("tyton.tabs.open({ url: args[0] });", site + "two.html")
    vpn.wait_loaded(site + "two.html")
    assert vpn.in_page(call) == "allowed"


def test_connections_that_know_no_proxy_are_refused(vpn):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.settimeout(3)
        port = listener.getsockname()[1]
        # Secure pages only, so from the window, with the container of the tab.
        vpn.js("""
          const uri = Services.io.newURI(args[0]);
          const principal = Services.scriptSecurityManager.createContentPrincipal(uri, { userContextId: 77 });
          const { NetUtil } = ChromeUtils.importESModule("resource://gre/modules/NetUtil.sys.mjs");
          const channel = NetUtil.newChannel({ uri, loadingPrincipal: principal, securityFlags: Ci.nsILoadInfo.SEC_ALLOW_CROSS_ORIGIN_SEC_CONTEXT_IS_NULL,
            contentPolicyType: Ci.nsIContentPolicy.TYPE_WEB_TRANSPORT });
          window.ended = null;
          NetUtil.asyncFetch(channel, (_stream, status) => { window.ended = status; });
        """, f"https://udp.test:{port}/")
        vpn.wait_js("window.ended")
        with pytest.raises(TimeoutError):
            listener.recv(100)
    assert "udp.test" not in vpn.hosts() | vpn.looked_up()


def test_saved_files_too_also_the_second_time(vpn, tmp_path):
    target = str(tmp_path / "saved.png")
    vpn.js("""
      const { DownloadPaths } = ChromeUtils.importESModule("resource://gre/modules/DownloadPaths.sys.mjs");
      const file = new (Components.Constructor("@mozilla.org/file/local;1", "nsIFile", "initWithPath"))(args[1]);
      const { contentPrincipal, cookieJarSettings } = tyton.tabs.active.page;
      void window.saveURL; // loads the engine's own script
      window.internalSave(args[0], null, null, null, null, null, false, null, { file, uri: Services.io.newURI(args[0]) },
        null, cookieJarSettings, document, true, null, false, contentPrincipal);
    """, "http://saved.test/icon.png", target)
    vpn.wait(lambda: os.path.exists(target) and os.path.getsize(target), "the file")
    vpn.wait(lambda: "saved.test" in vpn.hosts(), "it to come through the VPN")
    count = len([1 for _, host, _ in vpn.requests() if host == "saved.test"])
    vpn.js("""
      const { Downloads } = ChromeUtils.importESModule("resource://gre/modules/Downloads.sys.mjs");
      const { Vpn } = ChromeUtils.importESModule("resource://tyton/modules/Vpn.sys.mjs");
      const again = await Downloads.createDownload({ source: args[0], target: args[1] + ".again" });
      Vpn.prepareAgain(again);
      await again.start();
    """, "http://saved.test/icon.png", target)
    assert len([1 for _, host, _ in vpn.requests() if host == "saved.test"]) > count
    assert "saved.test" not in vpn.looked_up()


def test_nothing_loads_when_the_connection_breaks(vpn, asked):
    vpn.wait(lambda: "worker.test" in vpn.hosts(), "the page to be done")
    vpn.js("""
      const { Subprocess } = ChromeUtils.importESModule("resource://gre/modules/Subprocess.sys.mjs");
      const pkill = await Subprocess.call({ command: "/usr/bin/pkill", arguments: ["-9", "-f", args[0]] });
      await pkill.wait();
    """, vpn.profile + "/vpn/")
    vpn.wait(lambda: state(vpn) == "failed", "it to notice")
    asked.clear()
    before = len(vpn.requests())
    vpn.in_page("void fetch('http://late.test/config.json').catch(() => {}); void (location = 'http://later.test/two.html')")
    time.sleep(2)
    assert not asked and len(vpn.requests()) == before
    assert not {"late.test", "later.test"} & vpn.looked_up()
    # And back again.
    vpn.click(".request:not([hidden]) button")
    vpn.wait(lambda: state(vpn) == "on" and len(vpn.requests()) > before, "the connection again")


@pytest.mark.parametrize("options", [{"how": "broken"}, {"right": False}, {"how": "slow", "prefs": {"tyton.vpn.patience": 1}}])
def test_nothing_loads_without_a_connection(start, options, asked):
    browser = start(**options)
    browser.click("#vpn")
    browser.wait_js("tyton.tabs.active.vpn")
    browser.js("tyton.navigate('http://start.test/two.html');")
    browser.wait(lambda: state(browser) == "failed", "it to give up")
    time.sleep(1)
    assert not browser.requests() and "start.test/two.html" not in asked
    assert "start.test" not in browser.looked_up()
    assert browser.value("document.getElementById('vpn').className") == "on failed"
    if options.get("right") is False:
        assert not [name for name in os.listdir(browser.profile + "/vpn") if "tyton-vpn" in name]


def test_waits_while_connecting(start):
    browser = start(how="slow")
    browser.click("#vpn")
    browser.wait_js("document.getElementById('vpn-progress').textContent === '40%'")
    browser.js("tyton.navigate('http://start.test/two.html');")
    time.sleep(1)
    assert browser.value("tyton.tabs.active.loading")
    assert not browser.requests() and "start.test" not in browser.looked_up()


def test_switching_keeps_the_page_and_parts_the_cookies(start, site):
    browser = start()
    browser.in_page("document.cookie = 'who=me'")
    browser.click("#vpn")
    browser.wait(lambda: browser.value("tyton.tabs.active.vpn && !tyton.tabs.active.loading"), "the page again")
    assert browser.value("tyton.tabs.active.url") == site + "index.html"
    assert browser.in_page("document.cookie") == ""
    browser.click("#vpn")
    browser.wait(lambda: browser.value("!tyton.tabs.active.vpn && !tyton.tabs.active.loading"), "the page without")
    assert browser.in_page("document.cookie") == "who=me"
    browser.wait(lambda: state(browser) == "off", "the program to end")


def test_sleeping_reopened_and_restored_tabs_stay_in_the_vpn(vpn, site):
    vpn.js("tyton.tabs.open({ url: args[0] });", site + "two.html")
    vpn.wait_loaded(site + "two.html")
    vpn.js("const [tab] = tyton.tabs.list; await tyton.tabs.sleep(tab); tyton.tabs.show(tab);")
    vpn.wait(lambda: vpn.value("tyton.tabs.active.vpn && !tyton.tabs.active.loading"), "the tab to wake up")
    assert vpn.value("tyton.tabs.active.page.browsingContext.originAttributes.userContextId") == 77
    vpn.js("await tyton.tabs.close(tyton.tabs.active); tyton.tabs.reopen();")
    vpn.wait(lambda: vpn.value("tyton.tabs.active.url") == START and not vpn.value("tyton.tabs.active.loading"), "the tab again")
    assert vpn.value("tyton.tabs.active.page.browsingContext.originAttributes.userContextId") == 77
    assert "start.test" not in vpn.looked_up()
    saved = vpn.js("""
      const { Session } = ChromeUtils.importESModule("resource://tyton/modules/Session.sys.mjs");
      await Session.keep();
      return (await IOUtils.readJSON(PathUtils.join(PathUtils.profileDir, "session.json"))).windows[0].tabs.map(tab => tab.vpn);
    """)
    assert sorted(saved) == [False, True]


def test_a_window_whose_first_tab_is_a_vpn_tab(start):
    """As after an update: nothing is connected yet when that tab comes back."""
    browser = start()
    browser.js("""
      const { App } = ChromeUtils.importESModule("resource://tyton/modules/App.sys.mjs");
      App.openWindow({ tabs: [{ url: args[0], vpn: true }, { url: args[0] }], active: 0 });
    """, START)
    browser.wait(lambda: browser.value("[...Services.wm.getEnumerator('navigator:browser')].length") == 2, "the window")
    browser.wait(lambda: browser.value("tyton?.tabs.list.map(tab => tab.vpn)") == [True, False], "both tabs")
    browser.wait(lambda: browser.value("tyton.tabs.active.url") == START and not browser.value("tyton.tabs.active.loading"), "the page")
    assert browser.value("document.querySelector('#vpn').classList.contains('on')")
    browser.wait(lambda: "start.test" in browser.hosts(), "the request through the VPN")


def test_the_program_ends_with_the_browser(vpn):
    def alive():
        return subprocess.run(["pgrep", "-f", f"{vpn.profile}/vpn/"], capture_output=True).returncode == 0
    assert alive()
    vpn.program.kill()
    for _ in range(50):
        if not alive():
            break
        time.sleep(0.1)
    assert not alive()
