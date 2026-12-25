"""What TyTon looks after by itself while it runs."""

import json
import os
import time

import pytest

import driver
from driver import Browser
from test_shield import lists

UPKEEP = "const { Upkeep } = ChromeUtils.importESModule('resource://tyton/modules/Upkeep.sys.mjs');"
CHANGES = "/v1/buckets/monitor/collections/changes/changeset"


@pytest.fixture
def browser(site, monkeypatch):
    monkeypatch.setenv("MOZ_REMOTE_SETTINGS_DEVTOOLS", "1")  # Mozilla's lists from the test server
    prefs = {
        **lists(site, "ublock-filters", "easylist"),
        "services.settings.server": f"{site}v1",
        "tyton.upkeep.first_after": 60 * 60 * 1000,
    }
    with Browser(site + "index.html", prefs=prefs) as browser:
        browser.wait_loaded()
        yield browser


def polls(asked):
    """How often it asked what is new in all of the lists. (It asks about single ones too.)"""
    return len([address for address in asked if CHANGES in address and "collection=" not in address])


def test_it_starts_by_itself(site, asked, monkeypatch):
    monkeypatch.setenv("MOZ_REMOTE_SETTINGS_DEVTOOLS", "1")
    with Browser(site + "index.html", prefs={"services.settings.server": f"{site}v1", "tyton.upkeep.first_after": 300}) as browser:
        browser.wait(lambda: polls(asked) == 1, "the first look at withdrawn certificates")


def test_withdrawn_certificates_once_a_day(browser, asked):
    browser.js(UPKEEP + "await Upkeep.look();")
    assert polls(asked) == 1
    browser.js(UPKEEP + "await Upkeep.look();")
    assert polls(asked) == 1
    browser.js(UPKEEP + "Services.prefs.setIntPref('tyton.upkeep.last', Date.now() / 1000 - 25 * 3600); await Upkeep.look();")
    assert polls(asked) == 2


@pytest.mark.skipif(not driver.HAS_SHIELD, reason="only TyTon's own engine has the blocker")
def test_old_lists_of_the_ad_blocker(browser, asked):
    browser.wait_js("tyton.shield.isOn", seconds=15)
    old, new = [os.path.join(browser.profile, "shield", *path) for path in (("trusted", "ublock-filters.txt"), ("other", "easylist.txt"))]
    os.utime(old, (0, time.time() - 6 * 24 * 3600))
    asked.clear()
    browser.js(UPKEEP + "await Upkeep.look();")
    assert [address.split("/")[-1] for address in asked if "/lists/" in address] == ["ublock-filters.txt"]
    assert time.time() - os.path.getmtime(old) < 60


def test_what_was_typed_long_ago_is_forgotten(browser):
    values = """(await ChromeUtils.importESModule("resource://gre/modules/FormHistory.sys.mjs").FormHistory
                 .search(["value"], { fieldname: "town" })).map(entry => entry.value).sort().join()"""
    browser.js("""
      const { FormHistory } = ChromeUtils.importESModule("resource://gre/modules/FormHistory.sys.mjs");
      const day = 24 * 3600 * 1e6, now = Date.now() * 1000;
      for (const [value, days] of [["Rome", 300], ["Oslo", 3]]) {
        await FormHistory.update({ op: "add", fieldname: "town", value, firstUsed: now - days * day, lastUsed: now - days * day });
      }""")
    assert browser.js(f"return {values};") == "Oslo,Rome"
    browser.js(UPKEEP + "await Upkeep.look();")
    browser.wait(lambda: browser.js(f"return {values};") == "Oslo", "the old entry to go")
