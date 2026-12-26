import json
import os
import time

import pytest

from driver import Browser


def request_text(browser):
    return browser.wait_js("[...document.getElementById('requests').children].find(row => !row.hidden)?.querySelector('.text').textContent")


def answer(browser, label):
    browser.wait_js("tyton.requests.ready")  # a question takes no answer in its first moment
    browser.js("""
      const row = [...document.getElementById('requests').children].find(row => !row.hidden);
      [...row.querySelectorAll('button')].find(button => button.textContent === args[0]).click();
    """, label)


def test_blocked_popup_can_be_opened(browser, site):
    browser.js("tyton.navigate(args[0]);", site + "popup-by-itself.html")
    assert request_text(browser) == "This page tried to open a pop-up window."
    answer(browser, "Open")
    browser.wait_js("tyton.tabs.list.length === 2 && tyton.tabs.active.title === 'Page two'")
    assert browser.value("document.getElementById('requests').children.length") == 0


def test_request_is_forgotten_when_the_page_changes(browser, site):
    browser.js("tyton.navigate(args[0]);", site + "popup-by-itself.html")
    request_text(browser)
    browser.js("tyton.navigate(args[0]);", site + "two.html")
    browser.wait_loaded(site + "two.html")
    browser.wait_js("document.getElementById('requests').children.length === 0")


@pytest.mark.parametrize("label, permission", [("Allow", "granted"), ("Block", "denied")])
def test_notifications(browser, site, label, permission):
    browser.in_page("onclick = async () => { document.title = await Notification.requestPermission() }; true")
    browser.click_at(700, 700)
    assert request_text(browser) == "127.0.0.1 wants to show notifications."
    browser.shot("/tmp/request.png")
    answer(browser, label)
    browser.wait_js("tyton.tabs.active.title === args[0]", permission)
    browser.js("Services.perms.removeAll();")


def test_a_click_on_a_notification_brings_up_its_tab(browser):
    # The engine's own small windows stand in for the system's notifications, which there are none of here.
    browser.js("""
      Services.prefs.setBoolPref("alerts.useSystemBackend", false);
      Services.perms.addFromPrincipal(tyton.tabs.active.page.contentPrincipal, "desktop-notification", Services.perms.ALLOW_ACTION);
    """)
    browser.in_page("hello = new Notification('Hello'); true")
    browser.key("ctrl+t")
    browser.wait_js("tyton.tabs.active === tyton.tabs.list[1]")
    place = browser.wait_js("""(() => {
      const alert = Services.wm.getMostRecentWindow('alert:alert');
      const text = alert?.document.getElementById('alertTitleLabel');
      const box = text?.getBoundingClientRect();
      const place = box?.width && [alert.mozInnerScreenX + box.left + 5, alert.mozInnerScreenY + box.top + 5].map(Math.round);
      return place?.[0] > 700 && place; // it goes to the right corner by itself
    })()""")
    time.sleep(0.5)
    browser.click_at(*place)
    browser.wait_js("tyton.tabs.active === tyton.tabs.list[0]")
    browser.js("""
      Services.prefs.clearUserPref("alerts.useSystemBackend");
      Services.perms.removeAll();
    """)


@pytest.fixture
def busy(browser):
    """A page that keeps computing for so many seconds, and an impatient user."""
    def start(seconds):
        browser.js("Services.prefs.setIntPref('dom.max_script_run_time', 1);")
        browser.in_page("""document.documentElement.setAttribute('onclick', `
          if (document.title === 'Page one') {
            document.title = 'busy';
            const end = Date.now() + 1000 * ${%s};
            while (Date.now() < end) {}
          }`); true""" % seconds)
        browser.click_at(700, 700)
        time.sleep(0.3)
        browser.click_at(700, 700)
        assert request_text(browser) == "This page isn't responding because one of its scripts is still running."
    yield start
    browser.js("Services.prefs.clearUserPref('dom.max_script_run_time');")


def test_a_script_that_never_ends_can_be_stopped(browser, busy):
    busy(3600)
    browser.shot("/tmp/busy.png")
    answer(browser, "Stop the script")
    browser.wait_js("tyton.tabs.active.title === 'busy'")
    assert browser.in_page("document.body.localName") == "body"
    assert browser.value("document.getElementById('requests').children.length") == 0


def test_the_question_about_a_busy_page_goes_away_when_it_is_done(browser, busy):
    busy(4)
    browser.wait_js("document.getElementById('requests').children.length === 0")
    assert browser.in_page("document.title") == "busy"


def test_download(browser, site):
    folder = "/tmp/tyton-test-downloads"
    browser.js("""
      Services.prefs.setIntPref("browser.download.folderList", 2);
      Services.prefs.setStringPref("browser.download.dir", args[0]);
      await IOUtils.remove(args[0], { recursive: true, ignoreAbsent: true });
    """, folder)
    browser.in_page("""(() => {
      const link = document.createElement('a');
      link.href = URL.createObjectURL(new Blob(['x'.repeat(2000)], { type: 'application/zip' }));
      link.download = 'something.zip';
      link.id = 'download';
      link.textContent = 'download';
      document.body.prepend(link);
    })()""")
    browser.click_in_page("#download")
    browser.wait_js("document.querySelector('.download.done')")
    assert os.path.getsize(os.path.join(folder, "something.zip")) == 2000
    assert browser.value("!document.getElementById('downloads').hidden")
    browser.click("#downloads")
    browser.wait_js("document.getElementById('download-panel').matches(':popover-open')")
    time.sleep(0.2)
    browser.shot("/tmp/downloads.png")
    assert browser.value("document.querySelector('.download .title').textContent") == "something.zip"
    assert browser.value("document.querySelector('.download .state').textContent") == "2.0 KB from " + site.split("/")[2]
    browser.click(".download .remove")
    browser.wait_js("!document.querySelector('.download')")
    browser.key("Escape")


def test_saving_a_password(browser, site):
    browser.js("tyton.navigate(args[0]);", site + "login.html")
    browser.wait_loaded(site + "login.html")
    browser.click_in_page("#user")
    browser.type("ann")
    browser.key("Tab")
    browser.type("secret1")
    browser.key("Return")
    browser.wait_loaded(site + "two.html?done")
    text = request_text(browser)
    assert text == "Save the password for 127.0.0.1:%s? User name: ann" % site.split(":")[-1].strip("/")
    answer(browser, "Save")
    browser.wait(lambda: browser.value("Services.logins.getAllLogins().then(list => list.length)") == 1, "the password to be saved")
    # It is filled in the next time.
    browser.js("tyton.navigate(args[0]);", site + "login.html")
    browser.wait_loaded(site + "login.html")
    browser.wait(lambda: browser.in_page("user.value + ' ' + pass.value") == "ann secret1", "the password to be filled in")
    browser.js("await Services.logins.removeAllUserFacingLoginsAsync();")


def test_a_website_that_wants_a_name_and_a_password_first(browser, site):
    """As many devices at home do, such as printers and cameras."""
    question = "document.querySelector('.dialog-layer:not([hidden])')"
    ready = question + "?.contains(document.activeElement)"
    browser.js("tyton.navigate(args[0]);", site + "members")
    browser.wait_js(ready)
    time.sleep(0.3)
    browser.shot("/tmp/sign-in.png")
    assert browser.value(question + ".querySelector('.from').textContent") == "Sign in to " + site.strip("/")
    browser.type("ann")
    browser.key("Tab")
    browser.type("wrong")
    browser.key("Return")
    # It asks again after a wrong password.
    browser.wait_js(question + "?.querySelector('[name=pass]').value === '' && " + ready)
    browser.type("ann")
    browser.key("Tab")
    browser.type("secret1")
    browser.key("Return")
    browser.wait_js("tyton.tabs.active.title === 'members'")
    assert request_text(browser).startswith("Save the password for 127.0.0.1:")
    answer(browser, "Save")
    browser.wait(lambda: browser.value("Services.logins.getAllLogins().then(list => list.length)") == 1, "the password to be saved")
    # The next time both are filled in.
    browser.js("Services.obs.notifyObservers(null, 'net:clear-active-logins');")
    browser.key("F5")
    browser.wait_js(question + "?.querySelector('[name=pass]').value === 'secret1'")
    browser.key("Escape")
    browser.wait_js("tyton.tabs.active.title === 'strangers'")
    browser.js("await Services.logins.removeAllUserFacingLoginsAsync();")


def test_mouse_side_buttons(browser, site):
    browser.click_in_page("#same")
    browser.wait_loaded(site + "two.html")
    browser.click_at(700, 500, button=8)
    browser.wait_loaded(site + "index.html")
    browser.click_at(700, 500, button=9)
    browser.wait_loaded(site + "two.html")


def test_bookmarks(site):
    old = {"show_bar": True, "bookmarks": [{"title": "Old one", "url": "https://example.com/", "icon": ""}]}

    def copy_old_file(profile):
        with open(os.path.join(profile, "bookmarks.json"), "w") as file:
            json.dump(old, file)

    names = "[...document.querySelectorAll('.bookmark .title')].map(title => title.textContent)"
    with Browser(site + "index.html", before_start=copy_old_file) as browser:
        browser.wait_loaded(site + "index.html")
        browser.wait_js("document.querySelectorAll('.bookmark').length === 1")
        browser.wait_js("tyton.tabs.active.icon")
        browser.click("#star")
        browser.wait_js("document.getElementById('star').classList.contains('on')")
        assert browser.value(names) == ["Old one", "Page one"]
        # Rename
        browser.click(".bookmark:nth-child(2)", button=3)
        browser.wait_js("document.getElementById('menu').state === 'open'")
        browser.js("document.getElementById('menu').activateItem([...document.getElementById('menu').children].find(({ label }) => label === 'Rename'));")
        browser.wait_js("document.querySelector('.bookmark input') === document.activeElement")
        browser.type("Mine")
        browser.key("Return")
        browser.wait(lambda: browser.value(names) == ["Old one", "Mine"], "the new name")
        # Drag to the front
        x, y = browser.center(".bookmark:nth-child(2)")
        browser.xdo("mousemove", x, y, "mousedown", 1)
        for step in range(1, 9):
            browser.xdo("mousemove", x - step * 12, y)
            time.sleep(0.02)
        browser.xdo("mouseup", 1)
        browser.wait(lambda: browser.value(names) == ["Mine", "Old one"], "the new order")
        browser.shot("/tmp/bookmarks.png")
        # Middle-click opens a background tab
        browser.click(".bookmark:nth-child(1)", button=2)
        browser.wait_js("tyton.tabs.list.length === 2")
        browser.key("ctrl+shift+b")
        browser.wait_js("document.getElementById('bookmarks').hidden")
        time.sleep(0.3)
        with open(os.path.join(browser.profile, "bookmarks.json")) as file:
            saved = json.load(file)
        assert saved["show_bar"] is False
        assert [item["title"] for item in saved["bookmarks"]] == ["Mine", "Old one"]
        assert saved["bookmarks"][0]["icon"].startswith("data:image/png")
        assert browser.problems() == []


def test_bookmarks_get_the_icon_of_their_own_page(site):
    """two.html has no icon of its own, and /moved leads to index.html, which has one."""
    wrong = "data:image/png;base64,AAAA"
    kept = {"show_bar": True, "bookmarks": [
        {"title": "Two", "url": site + "two.html", "icon": ""},
        {"title": "Moved", "url": site + "moved", "icon": wrong},
        {"title": "Goes on", "url": site + "goes-on.html", "icon": wrong},
        {"title": "Nothing", "url": site + "nothing", "icon": ""},
    ]}

    def copy_file(profile):
        with open(os.path.join(profile, "bookmarks.json"), "w") as file:
            json.dump(kept, file)

    icons = "[...document.querySelectorAll('.bookmark .icon img')].map(image => image.getAttribute('src'))"
    with Browser(site + "index.html", before_start=copy_file) as browser:
        browser.wait_loaded(site + "index.html")
        browser.wait_js("tyton.tabs.active.icon && document.querySelectorAll('.bookmark').length === 4")
        icon = browser.value("tyton.tabs.active.icon")
        # Going from a page to a bookmark doesn't give the bookmark that page's icon
        browser.click(".bookmark:nth-child(1)")
        browser.wait_loaded(site + "two.html")
        time.sleep(0.5)
        assert browser.value(icons) == [None, wrong, wrong, None]
        # ... also if it brings no page, and the old one stays
        browser.js("tyton.tabs.load(tyton.tabs.active, args[0]);", site + "index.html")
        browser.wait_loaded(site + "index.html")
        browser.wait_js("tyton.tabs.active.icon")
        browser.click(".bookmark:nth-child(4)")
        time.sleep(0.7)
        assert browser.value(icons) == [None, wrong, wrong, None]
        # A bookmark that leads to another address gets the icon of the page that comes
        browser.click(".bookmark:nth-child(2)")
        browser.wait(lambda: browser.value(icons) == [None, icon, wrong, None], "the icon after a redirect")
        browser.click(".bookmark:nth-child(3)")
        browser.wait(lambda: browser.value(icons) == [None, icon, icon, None], "the icon after a page that goes on")
        # Only the page it leads to, not where the user goes from there
        browser.click(".bookmark:nth-child(1)")
        browser.wait_loaded(site + "two.html")
        time.sleep(0.5)
        browser.click_in_page("#back")
        browser.wait_loaded(site + "index.html")
        browser.wait_js("tyton.tabs.active.icon")
        # A bookmark made while the next page is on its way doesn't get the last page's icon
        browser.js("tyton.tabs.load(tyton.tabs.active, args[0]); tyton.toggleBookmark();", site + "two.html?new")
        browser.wait_loaded(site + "two.html?new")
        time.sleep(0.5)
        assert browser.value(icons) == [None, icon, icon, None, None]
        assert browser.problems() == []


def test_closing_the_last_tab_ends_the_program(site):
    with Browser(site + "index.html") as browser:
        browser.wait_loaded(site + "index.html")
        browser.key("ctrl+w")
        assert browser.program.wait(10) == 0


def test_no_errors(browser):
    assert browser.problems() == []
