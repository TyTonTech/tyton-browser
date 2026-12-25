"""New versions. A script stands in for the starter program, which has tests of its own."""

import os
import subprocess
import tempfile
import time

import pytest

from driver import ENGINE, Browser

pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(ENGINE, "omni.ja")), reason="needs the packed program")
OFTEN = {"tyton.upkeep.first_after": 50}


class Place:
    """TyTon as it is installed: the starter, and a folder for the version."""

    def __init__(self, folder):
        self.folder = folder
        self.engine = os.path.join(folder, "engine-0.5.0")
        subprocess.run(["cp", "-al", ENGINE, self.engine], check=True)
        self.running = []

    def add_starter(self, answer):
        """`answer` is the exit code when it looks for a new version; 10 means that one is ready."""
        path = os.path.join(self.folder, "tyton-browser")
        with open(path, "w") as file:
            file.write(f'#!/bin/sh\necho "$@" >> "{self.folder}/asked"\nexit {answer}\n')
        os.chmod(path, 0o755)

    def asked(self):
        path = os.path.join(self.folder, "asked")
        return open(path).read().splitlines() if os.path.exists(path) else []

    def start(self, *addresses):
        browser = Browser(*addresses, engine=self.engine, prefs=OFTEN, profile=os.path.join(self.folder, "profile"))
        self.running.append(browser)
        return browser


@pytest.fixture
def place():
    # On the same disk as the program, so that it needn't be copied.
    with tempfile.TemporaryDirectory(dir=os.path.dirname(ENGINE)) as folder:
        os.mkdir(os.path.join(folder, "profile"))
        place = Place(folder)
        yield place
        for browser in place.running:
            browser.close()


BUTTON = "!document.getElementById('update').hidden"


def test_a_new_version_shows_a_button(place, site):
    place.add_starter(10)
    browser = place.start(site + "index.html")
    browser.wait_js(BUTTON)
    assert place.asked() == ["--update 0.5.0"]
    # Later windows show it too, and nobody needs to look again.
    browser.js("tyton.commands['new-window']();")
    browser.wait_js("[...Services.wm.getEnumerator('navigator:browser')].length === 2 && !!tyton?.tabs?.active && " + BUTTON)
    browser.js("await ChromeUtils.importESModule('resource://tyton/modules/Upkeep.sys.mjs').Upkeep.look();")
    assert place.asked() == ["--update 0.5.0"]


def test_no_button_without_a_new_version(place, site):
    place.add_starter(0)
    browser = place.start(site + "index.html")
    browser.wait(lambda: place.asked() == ["--update 0.5.0"], "the look for a new version")
    time.sleep(0.5)
    assert not browser.value(BUTTON)


def test_the_button_starts_the_new_version_with_the_same_tabs(place, site):
    place.add_starter(10)
    browser = place.start(site + "two.html", site + "long.html")
    browser.wait_js(BUTTON)
    browser.js("tyton.tabs.show(tyton.tabs.list[1]);")
    browser.wait_loaded(site + "long.html")
    browser.in_page("(sessionStorage.setItem('kept', 'yes'), scrollTo(0, 700))")
    browser.click("#update")
    browser.program.wait(10)
    browser.close()
    assert place.asked() == ["--update 0.5.0", f"--after {browser.program.pid}"]

    browser = place.start()
    browser.wait_loaded(site + "long.html")
    assert browser.value("tyton.tabs.list.map(tab => tab.url)") == [site + "two.html", site + "long.html"]
    assert browser.in_page("sessionStorage.getItem('kept')") == "yes"
    browser.wait(lambda: browser.in_page("Math.round(scrollY)") == 700, "the place on the page")


def test_a_page_can_still_ask_to_stay(place, site):
    place.add_starter(10)
    browser = place.start(site + "stay.html")
    browser.wait_loaded(site + "stay.html")
    browser.wait_js(BUTTON)
    browser.click_in_page("#touch")
    browser.wait_js("tyton.tabs.active.title === 'touched'")
    browser.click("#update")
    browser.wait_js("!!document.querySelector('.dialog-layer')")
    browser.key("Escape")
    browser.wait_js("!document.querySelector('.dialog-layer')")
    time.sleep(0.5)
    assert browser.program.poll() is None
    assert place.asked() == ["--update 0.5.0"]
    # Closing it later is closing it, not an update.
    browser.js("window.setTimeout(() => Services.startup.quit(Ci.nsIAppStartup.eForceQuit), 0);")
    browser.program.wait(10)
    browser.close()
    assert place.asked() == ["--update 0.5.0"]
    assert not os.path.exists(os.path.join(place.folder, "profile", "session.json"))


def test_a_copy_without_the_starter_doesnt_look(place, site):
    browser = place.start(site + "index.html")
    browser.wait_loaded(site + "index.html")
    time.sleep(1)
    assert not browser.value(BUTTON)
