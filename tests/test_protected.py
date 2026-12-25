"""Protected video needs a part of Google's, which comes when a website first asks for it."""

import os

import pytest

from driver import Browser

ASK = """navigator.requestMediaKeySystemAccess('com.widevine.alpha', [{
  initDataTypes: ['cenc'],
  videoCapabilities: [{ contentType: 'video/mp4; codecs="avc1.42E01E"', robustness: 'SW_SECURE_CRYPTO' }],
}]).then(access => access.keySystem, String)"""


@pytest.fixture
def start(site):
    def start(profile):
        prefs = {
            "media.eme.enabled": True,  # only Windows has it on from the start
            "media.gmp-manager.updateEnabled": True,
            # Mozilla's list of parts is signed, so the test's copy comes the other way: from Google's address
            "media.gmp-manager.url.override": f"{site}no-list",
            "media.gmp-widevinecdm.force-chromium-update": True,
            "media.gmp-manager.chromium-update-url": f"{site}gmp/part_4.10.1.0/widevine.zip?id=%GUID%",
            "media.gmp-gmpopenh264.enabled": False,
        }
        browser = Browser(site + "index.html", profile=str(profile), prefs=prefs)
        browser.wait_loaded()
        return browser
    return start


def test_it_comes_when_a_website_asks_and_stays(start, asked, tmp_path):
    with start(tmp_path) as browser:
        assert not [address for address in asked if "gmp" in address]
        assert browser.in_page(ASK) == "com.widevine.alpha"
        assert [address for address in asked if "widevine.zip" in address]
    asked.clear()
    with start(tmp_path) as browser:
        assert browser.in_page(ASK) == "com.widevine.alpha"
        assert not [address for address in asked if "widevine.zip" in address]


def test_mozilla_is_asked_for_the_engines_version(start, tmp_path):
    """Its server has nothing for TyTon's own version number."""
    with start(tmp_path) as browser:
        browser.js('Services.prefs.clearUserPref("media.gmp-manager.url.override");')
        url = browser.js("""
          const { GMPInstallManager } = ChromeUtils.importESModule("resource://gre/modules/GMPInstallManager.sys.mjs");
          return new GMPInstallManager()._getURL();""")
        assert f"/GMP/{browser.value('Services.appinfo.platformVersion')}/" in url


def test_only_the_newest_is_kept(start, tmp_path):
    os.makedirs(tmp_path / "gmp-widevinecdm" / "4.9.0.0")
    with start(tmp_path) as browser:
        assert browser.in_page(ASK) == "com.widevine.alpha"
        browser.wait(lambda: os.listdir(tmp_path / "gmp-widevinecdm") == ["4.10.1.0"], "the old one to go")
