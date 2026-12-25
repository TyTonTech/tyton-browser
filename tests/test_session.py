"""The open tabs come back when TyTon didn't end the normal way."""

import time

import pytest

from driver import Browser

QUICK = {"tyton.session.save_after": 200}


@pytest.fixture
def start(tmp_path):
    """Starts a browser with the same profile each time."""
    running = []

    def begin(*addresses, prefs=QUICK):
        browser = Browser(*addresses, profile=str(tmp_path), prefs=prefs)
        running.append(browser)
        return browser

    yield begin
    for browser in running:
        browser.close()


def crash(browser):
    time.sleep(0.5)  # what happened just before is lost
    browser.program.kill()
    browser.program.wait()
    browser.close()


def visit(browser, url):
    browser.js("tyton.navigate(args[0]);", url)
    browser.wait_loaded(url)


def tabs(browser):
    return browser.value("tyton.tabs.list.map(tab => tab.url)")


def test_after_a_crash_the_tabs_are_back(start, site):
    browser = start(site + "index.html")
    browser.wait_loaded(site + "index.html")
    visit(browser, site + "two.html")
    browser.js("tyton.tabs.open({ url: args[0] }); tyton.tabs.open();", site + "long.html")
    browser.js("tyton.tabs.show(tyton.tabs.list[1]);")
    browser.wait_loaded(site + "long.html")
    crash(browser)

    browser = start()
    browser.wait_loaded(site + "long.html")
    assert tabs(browser) == [site + "two.html", site + "long.html", ""]
    assert browser.value("tyton.tabs.list.indexOf(tyton.tabs.active)") == 1
    # The others wait until they are needed, and still know the way back.
    assert browser.value("tyton.tabs.list[0].asleep && tyton.tabs.list[0].title") == "Page two"
    browser.js("tyton.tabs.show(tyton.tabs.list[0]);")
    browser.wait_loaded(site + "two.html")
    browser.js("tyton.back();")
    browser.wait_loaded(site + "index.html")


def test_after_closing_it_the_next_start_is_fresh(start, site):
    browser = start(site + "index.html", site + "two.html")
    browser.wait_loaded(site + "index.html")
    time.sleep(0.5)
    browser.js("window.setTimeout(() => Services.startup.quit(Ci.nsIAppStartup.eAttemptQuit), 0);")
    browser.program.wait(10)
    browser.close()
    assert tabs(start(site + "long.html")) == [site + "long.html"]


def test_closing_the_last_window_counts_as_closing_it(start, site):
    browser = start(site + "index.html")
    browser.wait_loaded(site + "index.html")
    time.sleep(0.5)
    browser.js("window.setTimeout(() => window.close(), 0);")
    browser.program.wait(10)
    browser.close()
    assert tabs(start(site + "long.html")) == [site + "long.html"]


def test_when_windows_shuts_down_the_tabs_are_back_too(start, site):
    browser = start(site + "index.html")
    browser.wait_loaded(site + "index.html")
    # What the engine says then.
    browser.js("Services.obs.notifyObservers(null, 'quit-application-granted', 'syncShutdown');")
    crash(browser)
    assert tabs(start()) == [site + "index.html"]


def test_a_link_that_starts_it_after_a_crash_opens_beside_them(start, site):
    browser = start(site + "index.html")
    browser.wait_loaded(site + "index.html")
    crash(browser)
    browser = start(site + "two.html")
    browser.wait_loaded(site + "two.html")
    assert tabs(browser) == [site + "index.html", site + "two.html"]
    assert browser.value("tyton.tabs.list[0].asleep")


def test_every_window_comes_back(start, site):
    browser = start(site + "index.html")
    browser.wait_loaded(site + "index.html")
    browser.js("window.tyton.commands['new-window']();")
    browser.wait_js("[...Services.wm.getEnumerator('navigator:browser')].length === 2 && !!tyton?.tabs?.active")
    visit(browser, site + "two.html")
    crash(browser)
    browser = start()
    windows = "[...Services.wm.getEnumerator('navigator:browser')].flatMap(one => one.tyton?.tabs?.list.map(tab => tab.url) ?? []).sort().join(' ')"
    browser.wait_js(windows + " === args[0]", f"{site}index.html {site}two.html")


def test_websites_still_know_the_user(start, site):
    """Many logins only last until the browser ends."""
    browser = start(site + "index.html")
    browser.wait_loaded(site + "index.html")
    browser.in_page("document.cookie = 'login=yes'")
    visit(browser, site + "two.html")
    crash(browser)
    browser = start()
    browser.wait_loaded(site + "two.html")
    assert browser.in_page("document.cookie") == "login=yes"


def test_pages_that_crash_it_each_time_are_not_loaded_again(start, site):
    browser = start(site + "index.html")
    browser.wait_loaded(site + "index.html")
    crash(browser)
    for _ in range(2):
        browser = start(prefs={})
        browser.program.kill()  # before it could save anything
        browser.program.wait()
        browser.close()
    browser = start()
    assert tabs(browser) == [site + "index.html", ""]
    assert browser.value("tyton.tabs.list[0].asleep && tyton.tabs.active === tyton.tabs.list[1]")
