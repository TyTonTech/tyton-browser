"""The built-in ad blocker, with lists of its own (site/lists)."""

import json
import os
import shutil
import tempfile
import time

import pytest

import driver
from driver import Browser
from test_pages import menu_labels, pick

pytestmark = pytest.mark.skipif(not driver.HAS_SHIELD, reason="only TyTon's own engine has the blocker")


def lists(site, *names):
    """Settings that make TyTon use lists of the tests, by their file names."""
    known = {
        "ublock-filters": {"trusted": True},
        "easylist": {"trusted": False},
        "harmful": {"harmful": True},
    }
    return {"tyton.shield.lists": json.dumps([
        {"name": name, "addresses": [f"{site}lists/{name}.txt"], **known.get(name, {"trusted": False})} for name in names
    ])}


@pytest.fixture(scope="module")
def news(site):
    return site.replace("127.0.0.1", "news.localhost") + "news.html"


@pytest.fixture(scope="module")
def shielded(site):
    """A browser that has fetched its lists."""
    with Browser(site + "index.html", prefs=lists(site, "ublock-filters", "easylist", "harmful")) as browser:
        browser.wait_js("tyton.shield.isOn", seconds=15)
        yield browser


@pytest.fixture
def page(shielded, news):
    """The news page, freshly loaded."""
    shielded.js("tyton.navigate(args[0]);", "about:blank")
    shielded.wait_loaded("")
    shielded.js("tyton.navigate(args[0]);", news)
    shielded.wait_loaded(news)
    return shielded


def shown(browser, id):
    return browser.in_page(f"document.getElementById({json.dumps(id)})?.getClientRects().length > 0")


def test_scripts_of_ads_stay_out(page, asked):
    page.in_page("before = true")
    page.key("F5")
    page.wait(lambda: page.in_page("!window.before && document.readyState === 'complete' && window.arrived?.length + window.failed.length") == 6, "all scripts")
    assert page.in_page("failed.sort().join()") == "ad,banner,other"
    assert page.in_page("arrived.sort().join()") == "app,needed,player"
    assert not [address for address in asked if "ads.localhost/ad.js" in address or "banner" in address or "player" in address]


def test_a_right_click_shows_what_the_website_may_do(page):
    page.js("""
      const { contentPrincipal } = tyton.tabs.active.page;
      Services.perms.addFromPrincipal(contentPrincipal, "camera", Services.perms.ALLOW_ACTION);
      Services.perms.addFromPrincipal(contentPrincipal, "desktop-notification", Services.perms.DENY_ACTION);
    """)
    page.click("#shield", button=3)
    assert menu_labels(page) == ["What news.localhost may do", "-", "Use your camera: allowed", "Show notifications: blocked",
                                 "-", "Forget these answers"]
    pick(page, "Show notifications: blocked")
    assert page.in_page("Notification.permission") == "granted"
    page.click("#shield", button=3)
    menu_labels(page)
    pick(page, "Forget these answers")
    assert page.in_page("Notification.permission") == "default"
    page.click("#shield", button=3)
    assert menu_labels(page) == ["news.localhost hasn't asked for anything yet"]
    page.key("Escape")


def test_a_notification_leads_to_what_its_website_may_do(page):
    # The engine's own small windows stand in for the system's notifications, which there are none of here.
    page.js("""
      Services.prefs.setBoolPref("alerts.useSystemBackend", false);
      Services.perms.addFromPrincipal(tyton.tabs.active.page.contentPrincipal, "desktop-notification", Services.perms.ALLOW_ACTION);
    """)
    page.in_page("hello = new Notification('Hello'); true")
    page.wait_js("!!Services.wm.getMostRecentWindow('alert:alert')?.gIsActive")
    page.js("Services.wm.getMostRecentWindow('alert:alert').document.getElementById('openSettingsMenuItem').doCommand();")
    assert "Show notifications: allowed" in menu_labels(page)
    pick(page, "Forget these answers")
    page.js("Services.prefs.clearUserPref('alerts.useSystemBackend');")


def test_a_stand_in_runs_in_place_of_a_script(page):
    assert "player.js" not in page.in_page("ran.join()")
    assert "needed.js" in page.in_page("ran.join()")


def test_stand_ins_for_pictures_and_data(page):
    port = page.in_page("location.port")
    picture = f"""new Promise(resolve => {{ const image = new Image(); image.onload = () => resolve(image.naturalWidth);
        image.onerror = () => resolve('failed'); image.src = 'http://ads.localhost:{port}/pixel.gif'; }})"""
    assert page.in_page(picture) == 1
    assert page.in_page(f"fetch('http://ads.localhost:{port}/config.json').then(answer => answer.text(), String)").strip() == ""


def test_blocked_requests_of_a_script_fail(page):
    port = page.in_page("location.port")
    assert "NetworkError" in page.in_page(f"fetch('http://ads.localhost:{port}/other.json').then(() => 'came', String)")
    assert page.in_page(f"new Promise(resolve => {{ const socket = new WebSocket('ws://ads.localhost:{port}/live'); socket.onerror = () => resolve('failed'); socket.onopen = () => resolve('open'); }})") == "failed"


def test_tracking_parts_leave_an_address(page, news):
    page.click_in_page("#tracked")
    page.wait_js("tyton.tabs.active.title === 'Page two'")
    assert page.value("tyton.tabs.active.url") == news.replace("news.html", "two.html?id=7")


def test_rules_of_a_site_hide_and_restyle(page):
    assert not shown(page, "site")
    assert page.in_page("getComputedStyle(document.getElementById('style')).width") == "77px"
    assert shown(page, "content")
    assert page.in_page("document.querySelector('h1').getClientRects().length") == 1


def test_rules_for_all_sites_hide(page):
    for id in ("general", "ad-id", "attribute"):
        assert not shown(page, id), id
    assert shown(page, "spared")


def test_what_comes_later_is_hidden_before_it_is_painted(page):
    seen = page.in_page("""(async () => {
        const room = document.getElementById('room');
        room.innerHTML = '<section><div class="new ad-box">ad</div><p class="late-ad"><span>ad</span><b>text</b></p></section>';
        const first = [...room.querySelectorAll('.ad-box, .late-ad > span, .late-ad > b')].map(node => node.getClientRects().length);
        const plain = document.getElementById('content');
        plain.className = 'content ad-box';
        const second = plain.getClientRects().length;
        plain.className = 'content';
        const third = plain.getClientRects().length;
        const root = room.appendChild(document.createElement('div')).attachShadow({ mode: 'open' });
        root.innerHTML = '<p class="ad-box">ad</p><p>text</p>';
        return [...first, second, third, ...[...root.children].map(node => node.getClientRects().length)];
    })()""")
    assert seen == [0, 0, 1, 0, 1, 0, 1]


def test_scripts_of_a_rule_run_before_the_page(page):
    assert page.in_page("[atStart.adsOff, atStart.inFrame]") == [True, True]
    assert page.in_page("adsOff") is True
    assert page.in_page("typeof safeSelf") == "undefined"  # their helpers stay out of the page's sight


def test_lists_that_are_not_trusted_get_no_powerful_scripts(page):
    assert "untrusted" not in page.in_page("document.cookie")


def test_frames_without_an_address_belong_to_the_page(page):
    assert page.in_page("(() => { const frame = document.getElementById('same'); return [...frame.contentDocument.querySelectorAll('p')].map(p => p.getClientRects().length); })()") == [0, 1]
    assert page.in_page("document.getElementById('same').contentWindow.inFrame") is True


def test_nothing_is_left_of_blocked_frames_and_pictures(page):
    page.wait(lambda: not shown(page, "ad-frame") and not shown(page, "ad-image"), "the empty boxes to go")
    assert shown(page, "image")


def test_rules_that_look_at_text(page):
    page.wait(lambda: not shown(page, "post-ad") and not shown(page, "card-ad"), "the ads to go")
    assert shown(page, "post") and shown(page, "card")


def test_rules_that_change_an_element(page):
    page.wait(lambda: page.in_page("document.getElementById('locked').className") == "box", "the class to go")
    assert page.in_page("document.getElementById('gate')") is None
    assert page.in_page("document.getElementById('link').hasAttribute('href')") is False


def test_rules_that_look_at_text_see_what_comes_later(page):
    page.in_page("""document.getElementById('room').innerHTML =
        '<div class="later" id="later-ad"><i class="tag">Promo</i></div><div class="later" id="later"><i class="tag">News</i></div>'; true""")
    page.wait(lambda: not shown(page, "later-ad"), "the ad to go")
    assert shown(page, "later")


def test_the_number_of_blocked_requests(page):
    page.wait_js("tyton.tabs.active.blocked >= 6")
    page.js("tyton.navigate('about:blank');")
    page.wait_js("tyton.tabs.active.blocked === 0")


def test_the_blocker_tidies_up_when_memory_is_short_and_goes_on(page, news):
    page.js("tyton.navigate('about:blank');")
    page.wait_js("tyton.tabs.active.blocked === 0")
    assert page.js("""
      Services.obs.notifyObservers(null, "memory-pressure", "heap-minimize");
      return [...Services.obs.enumerateObservers("memory-pressure")].some(one => one instanceof Ci.nsITytonShield);
    """)
    page.js("tyton.navigate(args[0]);", news)
    page.wait_js("tyton.tabs.active.blocked >= 6")


def test_switched_off_for_a_website(page, news, site):
    page.js("await tyton.shield.setOn(tyton.tabs.active, false);")
    page.wait_loaded(news)
    page.wait(lambda: page.in_page("window.arrived?.length") == 6, "all scripts, ads too")
    assert page.in_page("failed.length") == 0
    assert shown(page, "site") and shown(page, "general") and shown(page, "post-ad")
    assert page.in_page("atStart.adsOff") is None
    # Other websites keep it.
    page.js("tyton.navigate(args[0]);", news.replace("news.localhost", "paper.localhost"))
    page.wait_js("tyton.tabs.active.url.includes('paper') && !tyton.tabs.active.loading")
    assert page.in_page("failed.includes('ad')")
    page.js("tyton.navigate(args[0]);", news)
    page.wait_loaded(news)
    assert not page.value("tyton.shield.isOnFor(tyton.tabs.active)")
    page.js("await tyton.shield.setOn(tyton.tabs.active, true);")
    page.wait_loaded(news)
    page.wait(lambda: "ad" in (page.in_page("window.failed") or []), "the ads to be blocked again")


@pytest.fixture
def harmful(shielded, site):
    """In front of a harmful website, on the way from another page."""
    shielded.js("tyton.navigate(args[0]);", site + "two.html")
    shielded.wait_loaded(site + "two.html")
    address = site.replace("127.0.0.1", "harmful.localhost") + "index.html"
    shielded.js("tyton.navigate(args[0]);", address)
    shielded.wait_loaded(address)
    shielded.wait_js("document.getElementById('stopped').checkVisibility()")
    return shielded


def test_harmful_websites_stay_closed(harmful, asked):
    asked.clear()
    harmful.key("F5")
    time.sleep(0.5)
    harmful.wait_js("!tyton.tabs.active.loading")
    warning = harmful.value("document.getElementById('stopped')?.checkVisibility() && document.getElementById('stopped').textContent")
    assert "harmful.localhost" in (warning or "no warning")
    assert "warning" in harmful.value("tyton.tabs.active.title").lower()
    assert asked == []


def test_back_from_a_harmful_website(harmful, site):
    harmful.click("#leave-stopped")
    harmful.wait_loaded(site + "two.html")
    assert not harmful.value("document.getElementById('stopped').checkVisibility()")


def test_a_harmful_website_opens_if_the_user_insists(harmful, asked):
    harmful.js("""
      document.getElementById("stopped").hidden = true;
      tyton.toolbar.showPage(tyton.tabs.active); // as if the warning came up under the mouse just before a click
      document.getElementById("open-stopped").click();
    """)
    time.sleep(0.6)
    assert harmful.value("tyton.tabs.active.stopped")
    harmful.click("#open-stopped")
    harmful.wait_js("tyton.tabs.active.title === 'Page one'")
    assert not harmful.value("document.getElementById('stopped').checkVisibility()")
    assert [address for address in asked if address.startswith("harmful.localhost/")]
    until = "Services.perms.all.find(({ principal }) => principal.host === 'harmful.localhost').expireType"
    assert harmful.value(until + " === Services.perms.EXPIRE_SESSION")
    harmful.js("await tyton.shield.setOn(tyton.tabs.active, true);")
    harmful.wait_js("document.getElementById('stopped').checkVisibility()")


def test_lists_from_last_time_work_from_the_first_page_on(site, news, asked):
    profile = tempfile.mkdtemp(prefix="tyton-test-")
    try:
        prefs = lists(site, "ublock-filters", "easylist")
        with Browser(site + "index.html", profile=profile, prefs=prefs) as browser:
            browser.wait_js("tyton.shield.isOn", seconds=15)
        asked.clear()
        with Browser(news, profile=profile, prefs=prefs) as browser:
            browser.wait_loaded(news)
            assert browser.in_page("failed.includes('ad')")
            assert not shown(browser, "general")
            assert browser.in_page("atStart.adsOff") is True
            browser.js("await tyton.shield.renew();")
        assert not [address for address in asked if "lists/" in address], "the lists aren't old yet"
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def test_old_lists_are_renewed(site, asked):
    profile = tempfile.mkdtemp(prefix="tyton-test-")
    folder = os.path.join(profile, "shield", "trusted")
    os.makedirs(folder)
    file = os.path.join(folder, "ublock-filters.txt")
    with open(file, "w") as out:
        out.write("! Expires: 5 days\n||old.example^\n")
    left_over = os.path.join(folder, "gone.txt")
    with open(left_over, "w") as out:
        out.write("||gone.example^\n")
    try:
        for days, renewed in ((4, False), (6, True)):
            asked.clear()
            before = time.time() - days * 24 * 3600
            os.utime(file, (before, before))
            with Browser(site + "index.html", profile=profile, prefs=lists(site, "ublock-filters")) as browser:
                browser.wait_js("tyton.shield.isOn", seconds=15)
                browser.js("await tyton.shield.renew();")
                assert ("127.0.0.1/lists/ublock-filters.txt" in asked) == renewed, days
            assert not os.path.exists(left_over)
        assert "ads.localhost" in open(file).read()
    finally:
        shutil.rmtree(profile, ignore_errors=True)


def test_a_broken_download_changes_nothing(site):
    prefs = {"tyton.shield.lists": json.dumps([
        {"name": "ublock-filters", "trusted": True,
         "addresses": [site + "lists/missing.txt", site + "index.html", site + "lists/ublock-filters.txt"]},
        {"name": "broken", "trusted": False, "addresses": [site + "index.html"]},
    ])}
    with Browser(site + "index.html", prefs=prefs) as browser:
        browser.wait_js("tyton.shield.isOn", seconds=15)
        assert os.listdir(os.path.join(browser.profile, "shield", "trusted")) == ["ublock-filters.txt"]
        assert not os.path.exists(os.path.join(browser.profile, "shield", "other", "broken.txt"))
