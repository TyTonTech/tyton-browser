"""Tabs that nobody looks at give their memory back, and come back as they were."""

import pytest

from driver import Browser

SLEEP = 'const { Sleep } = ChromeUtils.importESModule("resource://tyton/modules/Sleep.sys.mjs");'
ASLEEP = "tyton.tabs.list.map(tab => tab.asleep)"


@pytest.fixture
def unused(browser, site):
    """The first tab shows a long page and hasn't been looked at for two hours. The second is empty."""
    browser.js("tyton.navigate(args[0]);", site + "long.html")
    browser.wait_loaded(site + "long.html")
    yield browser
    browser.js("Services.perms.removeAll();")


def leave(browser):
    browser.key("ctrl+t")
    browser.wait_js("tyton.tabs.list.length === 2")
    browser.js("tyton.tabs.list[0].lastShown -= 2 * 3600_000;")


def look(browser):
    browser.js(SLEEP + "await Sleep.look();")
    return browser.value(ASLEEP)


def test_an_unused_tab_sleeps(unused, site):
    leave(unused)
    assert look(unused) == [True, False]
    unused.click(".tab:nth-child(1)")
    unused.wait_loaded(site + "long.html")


def test_a_tab_used_a_minute_ago_stays(unused):
    leave(unused)
    unused.js("tyton.tabs.list[0].lastShown = Date.now() - 60_000;")
    assert look(unused) == [False, False]


def test_the_shown_tab_stays(unused):
    unused.js("tyton.tabs.active.lastShown -= 2 * 3600_000;")
    assert look(unused) == [False]


def test_it_comes_back_where_it_was(unused, site):
    unused.in_page("(() => { scrollTo(0, 1500); sessionStorage.setItem('step', 'three'); })()")
    leave(unused)
    assert look(unused) == [True, False]
    unused.click(".tab:nth-child(1)")
    unused.wait_loaded(site + "long.html")
    unused.wait(lambda: unused.in_page("Math.round(scrollY)") == 1500, "the old place")
    assert unused.in_page("sessionStorage.getItem('step')") == "three"


def test_typed_text_keeps_it_awake(unused):
    unused.click_in_page("#text")
    unused.type("a letter")
    leave(unused)
    assert look(unused) == [False, False]


def test_a_ticked_box_keeps_it_awake(unused):
    unused.in_page("document.getElementById('text').type = 'checkbox'")
    unused.click_in_page("#text")
    leave(unused)
    assert look(unused) == [False, False]


def test_what_a_page_does_with_its_own_fields_costs_nothing(unused):
    """Some websites change hundreds of fields at once. TyTon's helper has no part in that."""
    unused.in_page("""(() => {
      const field = document.getElementById("text");
      field.dispatchEvent(new InputEvent("input", { bubbles: true }));
      field.type = "checkbox";
      field.click();
    })()""")
    assert unused.in_page("content.windowGlobalChild.getExistingActor('Sleep') === null", as_engine=True)


def test_a_field_that_the_page_removes_leaves_the_memory(unused):
    unused.click_in_page("#text")
    unused.type("a letter")
    unused.click_in_page("p")
    unused.in_page("""(() => {
      const field = document.getElementById("text");
      window.old = new WeakRef(field);
      field.remove();
    })()""")
    unused.click_in_page("p")  # the engine holds on to what had the last click
    unused.in_page("(Cu.forceGC(), Cu.forceCC(), Cu.forceGC(), Cu.forceCC(), Cu.forceGC(), true)", as_engine=True)
    assert unused.in_page("window.old.deref() === undefined")


def test_an_open_question_keeps_it_awake(unused):
    unused.in_page("setTimeout(() => alert('Still there?')); true")
    unused.wait_js("document.querySelector('.dialog-layer')")
    leave(unused)
    assert look(unused) == [False, False]


def test_an_open_print_preview_keeps_it_awake(unused):
    unused.key("ctrl+p")
    unused.wait_js("document.querySelector('.printSettingsBrowser')?.contentDocument?.querySelector('#print-button:not([disabled])')", seconds=15)
    leave(unused)
    assert look(unused) == [False, False]


def test_a_typed_search_doesnt(unused):
    unused.in_page("document.getElementById('text').name = 'search_query'")
    unused.click_in_page("#text")
    unused.type("a letter")
    leave(unused)
    assert look(unused) == [True, False]


def test_a_playing_video_keeps_it_awake(unused):
    unused.in_page("""(async () => {
      const canvas = document.createElement("canvas");
      const context = canvas.getContext("2d");
      setInterval(() => context.fillRect(Math.random() * 200, 0, 9, 9), 50);
      const video = document.body.appendChild(document.createElement("video"));
      video.muted = true;
      video.srcObject = canvas.captureStream(20);
      await video.play();
    })()""")
    leave(unused)
    assert look(unused) == [False, False]


def test_allowed_notifications_keep_it_awake(unused):
    unused.js("""Services.perms.addFromPrincipal(tyton.tabs.active.page.contentPrincipal, "desktop-notification",
                                                 Services.perms.ALLOW_ACTION);""")
    leave(unused)
    assert look(unused) == [False, False]


def test_a_call_keeps_it_awake(unused):
    unused.in_page("""(async () => {
      const [one, other] = window.call = [new RTCPeerConnection(), new RTCPeerConnection()];
      one.onicecandidate = event => event.candidate && other.addIceCandidate(event.candidate);
      other.onicecandidate = event => event.candidate && one.addIceCandidate(event.candidate);
      one.createDataChannel("words");
      await one.setLocalDescription();
      await other.setRemoteDescription(one.localDescription);
      await other.setLocalDescription();
      await one.setRemoteDescription(other.localDescription);
    })()""")
    leave(unused)
    assert look(unused) == [False, False]


def test_little_memory_puts_the_longest_unused_to_sleep_at_once(unused, site):
    unused.js("tyton.tabs.open({ url: args[0], background: true });", site + "two.html")
    unused.wait_js("tyton.tabs.list[1].title === 'Page two' && !tyton.tabs.list[1].loading")
    unused.js("tyton.tabs.list[1].lastShown = Date.now() - 1000;")
    unused.key("ctrl+t")
    unused.wait_js("tyton.tabs.list.length === 3")
    unused.js(SLEEP + "await Sleep.unloadTabAsync();")
    assert unused.value(ASLEEP) == [False, True, False]
    unused.js(SLEEP + "await Sleep.unloadTabAsync();")
    assert unused.value(ASLEEP) == [True, True, False]


def test_it_happens_by_itself(site):
    with Browser(site + "long.html", prefs={"tyton.sleep.after": 0, "tyton.sleep.look_every": 1}) as browser:
        browser.wait_loaded(site + "long.html")
        browser.key("ctrl+t")
        browser.wait_js("tyton.tabs.list[0].asleep", seconds=10)
