"""How TyTon starts, and what other programs can ask of it."""

import json
import os
import re

import pytest

import driver
from conftest import Handler, Server
from driver import Browser

WINDOWS = "[...Services.wm.getEnumerator('navigator:browser')].length"
ADDRESSES = "tyton.tabs.list.map(tab => tab.url)"

# Parts that serve Mozilla or Firefox, not the person at the window.
UNWANTED = re.compile(
    "Telemetry|AddonManager|XPI|amManager|Extension|EnterprisePolicies|RemoteSettings|remote-settings"
    "|PurgeTracker|URLDecoration|Fingerprinting|EssentialDomains|UnknownSchemes|RemotePermission"
    "|CrashMonitor|UpdateTimer|ProfileAge|ClientEnvironment|DevToolsStartup|DefaultCLH|FormHistoryStartup"
)


# The mixed engine (tools/mix.py) has files of a few lines in place of some of them.
STAND_INS = os.path.join(driver.ENGINE, "stand-ins.json")
STAND_INS = json.load(open(STAND_INS)) if os.path.exists(STAND_INS) else []


def unwanted(names):
    return [name for name in names if UNWANTED.search(name) and name not in STAND_INS]


@pytest.fixture(scope="module")
def browser(site):
    with Browser(site + "index.html", alone=False) as browser:
        browser.wait_loaded()
        yield browser


@pytest.fixture(autouse=True)
def start_page(browser, site):
    browser.reset(site + "index.html")


def modules_in_pages(browser):
    """The script files loaded in each website process."""
    return json.loads(browser.js("""
      const found = [];
      const listener = ({ data }) => found.push(data);
      Services.ppmm.addMessageListener("tyton-test:modules", listener);
      Services.ppmm.loadProcessScript("data:application/javascript," + encodeURIComponent(`
        sendAsyncMessage("tyton-test:modules", [Services.appinfo.remoteType, Cu.loadedESModules]);
      `), false);
      await new Promise(resolve => window.setTimeout(resolve, 500));
      Services.ppmm.removeMessageListener("tyton-test:modules", listener);
      return JSON.stringify(found.filter(([type]) => type));
    """))


@pytest.mark.skipif(not driver.OWN_BUILD, reason="Firefox's own files start these")
def test_nothing_starts_that_only_firefox_needs(browser):
    assert unwanted(browser.value("Cu.loadedESModules")) == []


@pytest.mark.skipif(not driver.OWN_BUILD, reason="Firefox's own files start these")
def test_the_window_loads_only_the_elements_it_shows(browser):
    rare = ["dialog", "wizard", "tree", "tabs", "radio", "popupnotification", "notification-message",
            "richlistbox", "autocomplete-richlistbox-popup", "autocomplete-richlistitem"]
    assert browser.value("args[0].filter(name => window.customElements.get(name))", rare) == []


@pytest.mark.skipif(not driver.OWN_BUILD, reason="Firefox's own files start these")
def test_websites_dont_pay_for_what_only_firefox_needs(browser):
    processes = modules_in_pages(browser)
    assert any(kind.startswith("web") for kind, _ in processes)
    for kind, names in processes:
        assert unwanted(names) == [], kind


def test_a_link_from_another_program_opens_in_the_running_window(browser, site):
    browser.start_again(site + "two.html")
    browser.wait_loaded(site + "two.html")
    assert browser.value(ADDRESSES) == [site + "index.html", site + "two.html"]
    assert browser.value(WINDOWS) == 1


def test_windows_hands_links_over_its_own_way(browser, site):
    # The engine wants -osint as the very first argument, before the ones these tests need.
    browser.js("""
      const { CommandLine } = ChromeUtils.importESModule("resource://tyton/modules/CommandLine.sys.mjs");
      const line = Cu.createCommandLine(["-osint", "-url", args[0]], null, Ci.nsICommandLine.STATE_REMOTE_EXPLICIT);
      new CommandLine().handle(line.QueryInterface(Ci.nsICommandLine));
    """, site + "two.html")
    browser.wait_loaded(site + "two.html")
    assert browser.value(ADDRESSES) == [site + "index.html", site + "two.html"]


def test_other_programs_cant_open_the_browsers_own_pages(browser, site):
    browser.start_again("chrome://global/content/config.xhtml", site + "two.html")
    browser.wait_loaded(site + "two.html")
    assert browser.value(ADDRESSES) == [site + "index.html", site + "two.html"]


def test_a_file_from_the_folder_view(browser, tmp_path):
    (tmp_path / "a page.html").write_text("<title>From a file</title>")
    browser.start_again("a page.html", folder=tmp_path)
    browser.wait_js("tyton.tabs.active.title === 'From a file'")
    assert browser.value("tyton.tabs.active.url") == "file://" + str(tmp_path).replace(" ", "%20") + "/a%20page.html"


def test_starting_it_again_opens_a_new_window(browser):
    browser.start_again()
    browser.wait_js(WINDOWS + " === 2")


def test_a_link_when_every_window_is_smaller_brings_one_up(browser, site):
    browser.js("window.minimize()")
    browser.wait_js("window.windowState === window.STATE_MINIMIZED")
    browser.start_again(site + "two.html")
    browser.wait_js("window.windowState !== window.STATE_MINIMIZED")


def test_bookmarks_come_over_from_the_first_tyton(site, tmp_path, monkeypatch):
    old = tmp_path / "PersonalBrowser" / "bookmarks.json"
    old.parent.mkdir()
    old.write_text(json.dumps({"show_bar": True, "bookmarks": [{"title": "Mine", "url": site + "two.html", "icon": ""}]}))
    before = old.read_text()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    with Browser(site + "index.html") as browser:
        browser.wait_js("[...document.querySelectorAll('.bookmark .title')].map(title => title.textContent).join() === 'Mine'")
        # From then on, each program has its own.
        browser.js("tyton.commands['bookmark']();")
        browser.wait(lambda: "index.html" in open(os.path.join(browser.profile, "bookmarks.json")).read(), "the new file")
    assert old.read_text() == before


def test_the_first_website_is_connected_to_while_the_window_opens(site):
    Server.connected.clear()
    with Browser(site + "index.html") as browser:
        browser.wait_loaded()
        first, _port = Server.connected[0]
        # Before the engine even begins with what is in the window.
        assert first * 1000 < browser.value("performance.timeOrigin")


def test_the_first_website_is_asked_before_the_window_shows_itself(site):
    with Browser(site + "index.html") as browser:
        browser.wait_loaded()
        asked = browser.in_page("performance.timing.requestStart")
        assert asked <= browser.value("performance.timing.loadEventStart")


def test_a_first_website_that_needs_no_request_does_not_hold_the_window_back(site, tmp_path):
    with Browser(site + "kept", profile=str(tmp_path)) as browser:
        browser.wait_loaded()
    asked = len(Handler.asked)
    with Browser(site + "kept", profile=str(tmp_path)) as browser:
        browser.wait_js("document.readyState === 'complete'")
        browser.wait_loaded()
        assert "127.0.0.1/kept" not in Handler.asked[asked:]
