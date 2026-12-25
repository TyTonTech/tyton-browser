import json
import re
import time

import pytest

import driver


def windows(browser):
    return browser.value("[...Services.wm.getEnumerator('navigator:browser')].length")


def menu_labels(browser):
    browser.wait_js("document.getElementById('menu').state === 'open'")
    return browser.value("[...document.getElementById('menu').children].map(item => item.label ?? '-')")


def pick(browser, label):
    browser.js("""
      const item = [...document.getElementById('menu').children].find(({ label }) => label === args[0]);
      document.getElementById('menu').activateItem(item);
    """, label)


def test_popup_gets_a_window_of_its_own(browser):
    browser.click_in_page("#popup")
    browser.wait(lambda: windows(browser) == 2, "a second window")
    browser.wait_js("tyton.tabs.active?.title === 'Page two' && !tyton.tabs.active.loading")
    assert browser.value("document.documentElement.classList.contains('popup')")
    assert browser.value("getComputedStyle(document.getElementById('strip')).display") == "none"
    assert "opener: true" in browser.in_page("document.body.innerText")
    width, height = browser.in_page("[innerWidth, innerHeight]")
    assert (width, height) == (500, 400)
    browser.click_in_page("#close")
    browser.wait(lambda: windows(browser) == 1, "the pop-up to close")


def test_unasked_popup_is_blocked(browser, site):
    browser.js("tyton.navigate(args[0]);", site + "popup-by-itself.html")
    browser.wait_js("tyton.tabs.active.title === 'result null'")
    assert browser.value("tyton.tabs.list.length") == 1


@pytest.mark.parametrize("leave", ["Escape", "F11", "script"])
def test_fullscreen(browser, leave):
    browser.click_in_page("#full")
    browser.wait_js("document.documentElement.hasAttribute('inDOMFullscreen') && window.fullScreen")
    browser.wait(lambda: browser.in_page("[innerWidth, innerHeight]") == [1400, 900], "the page to fill the screen")
    assert browser.value("getComputedStyle(document.getElementById('toolbox')).display") == "none"
    assert "is now full screen" in browser.value("document.getElementById('notice').textContent")
    assert browser.in_page("document.fullscreenElement.id") == "box"
    if leave == "script":
        browser.in_page("document.exitFullscreen().then(() => true)")
    else:
        browser.key(leave)
    browser.wait_js("!document.documentElement.hasAttribute('inDOMFullscreen') && !window.fullScreen")
    browser.wait(lambda: browser.in_page("document.fullscreenElement === null"), "the page to leave fullscreen")
    browser.wait_js("getComputedStyle(document.getElementById('toolbox')).display !== 'none'")


def test_fullscreen_from_a_frame_of_another_website(browser, site):
    browser.js("tyton.navigate(args[0]);", site + "frames.html")
    browser.wait_loaded(site + "frames.html")
    browser.in_page("window.states = []; addEventListener('message', ({ data }) => states.push(data)); true")
    time.sleep(0.5)
    left, top = browser.in_page("(() => { const box = document.querySelector('iframe').getBoundingClientRect(); return [mozInnerScreenX + box.left, mozInnerScreenY + box.top].map(Math.round); })()")
    browser.click_at(left + 70, top + 40)
    browser.wait(lambda: browser.in_page("states.join()") == "full", "the frame to go fullscreen")
    browser.wait_js("document.documentElement.hasAttribute('inDOMFullscreen')")
    assert browser.in_page("document.querySelector('iframe').getBoundingClientRect().width") == 1400
    browser.key("Escape")
    browser.wait(lambda: browser.in_page("states.join()") == "full,small", "the frame to leave fullscreen")
    browser.wait_js("!document.documentElement.hasAttribute('inDOMFullscreen') && !window.fullScreen")


def test_f11_hides_the_toolbar_until_the_mouse_is_at_the_top(browser):
    browser.key("F11")
    browser.wait_js("window.fullScreen")
    browser.xdo("mousemove", 700, 500)
    browser.wait(lambda: browser.in_page("innerHeight") == 900, "the page to fill the screen")
    browser.wait_js("document.getElementById('toolbox').getBoundingClientRect().bottom <= 1")
    browser.xdo("mousemove", 700, 0)
    browser.wait_js("document.getElementById('toolbox').getBoundingClientRect().top === 0")
    browser.key("F11")
    browser.wait_js("!window.fullScreen")


def test_leaving_the_tab_ends_fullscreen(browser):
    browser.click_in_page("#full")
    browser.wait_js("document.documentElement.hasAttribute('inDOMFullscreen')")
    browser.key("ctrl+t")
    browser.wait_js("tyton.tabs.list.length === 2 && !document.documentElement.hasAttribute('inDOMFullscreen') && !window.fullScreen")


def test_menu_of_a_page(browser):
    browser.click_at(700, 700, button=3)
    labels = menu_labels(browser)
    assert labels[:3] == ["Back", "Forward", "Reload"] and "View page source" in labels
    pick(browser, "View page source")
    browser.wait_js("tyton.tabs.active.url.startsWith('view-source:') && !tyton.tabs.active.loading")


def test_menu_of_a_link(browser):
    browser.click_in_page("#same", button=3)
    labels = menu_labels(browser)
    assert labels == ["Open link in new tab", "Open link in new window", "-", "Save link as...", "Copy link address", "Copy link text"]
    pick(browser, "Open link in new tab")
    browser.wait_js("tyton.tabs.list.length === 2 && tyton.tabs.list[1].title === 'Page two'")
    assert browser.value("tyton.tabs.active === tyton.tabs.list[0]")


def test_menu_of_an_image(browser):
    browser.click_in_page("#image", button=3)
    assert menu_labels(browser) == ["Open image in new tab", "Save image as...", "Copy image", "Copy image address"]
    pick(browser, "Copy image address")
    browser.click_in_page("#text")
    browser.key("ctrl+a", "ctrl+v")
    browser.wait(lambda: browser.in_page("text.value").endswith("/icon.png"), "the pasted address")


def test_menu_of_a_text_field(browser):
    browser.click_in_page("#text")
    browser.key("ctrl+a")
    browser.click_in_page("#text", button=3)
    labels = menu_labels(browser)
    assert [label for label in labels if label != "-"] == ["Undo", "Redo", "Cut", "Copy", "Paste", "Select all"]
    pick(browser, "Cut")
    browser.wait(lambda: browser.in_page("text.value") == "", "the text to be cut")


def test_menu_of_selected_text(browser):
    browser.in_page("getSelection().selectAllChildren(words); true")
    browser.click_in_page("#words", button=3)
    labels = menu_labels(browser)
    assert labels[0] == "Copy" and labels[1].startswith('Search Google for "Some words to find')
    pick(browser, labels[1])
    browser.wait_js("tyton.tabs.list.length === 2 && tyton.tabs.active.url.startsWith('https://www.google.com/search?q=Some%20words')")


def test_a_small_window_that_a_page_fills_itself(browser, site):
    """As music players do. It stays on top, so it shows no more than whose it is."""
    browser.in_page("""document.getElementById('alert').setAttribute('onclick', `
      documentPictureInPicture.requestWindow({ width: 320, height: 200 }).then(small => {
        small.document.body.append(document.getElementById('words'));
        small.addEventListener('pagehide', () => { document.title = 'closed'; });
      });`); true""")
    browser.click_in_page("#alert")
    browser.wait_js("window.browsingContext.isDocumentPiP && tyton.tabs.active?.page")
    browser.wait(lambda: browser.in_page("document.getElementById('words')?.localName") == "p", "the moved words")
    assert browser.value("[window.innerWidth, window.innerHeight]") == [320, 200]
    assert browser.value("document.title") == site.split("/")[2] + " - TyTon Browser"
    browser.shot("/tmp/small-window.png")
    browser.js("window.close();")
    browser.wait_js("tyton.tabs.active.title === 'closed'")


@pytest.fixture
def wrote(browser):
    """Writes a word into a larger text field and opens the menu on it."""
    browser.in_page("document.body.prepend(Object.assign(document.createElement('textarea'), { id: 'area', cols: 40 }))")

    def write(word):
        browser.click_in_page("#area")
        browser.key("ctrl+a")
        browser.type(word + " ")
        time.sleep(1)
        return look()

    def look():
        x, y = browser.in_page("(() => { const { left, top } = area.getBoundingClientRect(); return [mozInnerScreenX + left + 15, mozInnerScreenY + top + 12].map(Math.round); })()")
        browser.click_at(x, y, button=3)
        return menu_labels(browser)

    write.look = look
    yield write
    browser.js("Cc['@mozilla.org/spellchecker/personaldictionary;1'].getService(Ci.mozIPersonalDictionary).endSession();")


@pytest.mark.parametrize("field", [
    "<input id=field>", "<input id=field readonly>", "<input id=field type=password>", "<input id=field type=number>",
    "<input id=field type=date>", "<textarea id=field readonly></textarea>", "<p id=field contenteditable>Words</p>",
    "<iframe id=field srcdoc='<body>Words'></iframe>",
])
def test_every_kind_of_field_has_a_menu(browser, field):
    browser.in_page("document.body.insertAdjacentHTML('afterbegin', %s)" % json.dumps(field))
    if "iframe" in field:
        browser.wait(lambda: browser.in_page("field.contentDocument.body?.textContent") == "Words", "the frame")
        browser.in_page("field.contentDocument.designMode = 'on'")
    browser.click_in_page("#field", button=3)
    assert "Select all" in menu_labels(browser)
    browser.key("Escape")


def test_correcting_a_misspelled_word(browser, wrote):
    labels = wrote("mispelled")
    browser.shot("/tmp/spelling.png")
    assert labels[0] == "misspelled" and labels[labels.index("-") - 1] == "Add to dictionary"
    pick(browser, "misspelled")
    browser.wait(lambda: browser.in_page("area.value") == "misspelled ", "the corrected word")
    assert wrote.look()[0] == "Undo"


def test_teaching_a_word(browser, wrote):
    wrote("tytonish")
    pick(browser, "Add to dictionary")
    time.sleep(1)
    assert wrote.look()[0] == "Undo"


HEADING = "document.querySelector('.dialog .from').textContent"
ASKS = "document.querySelector('.dialog-layer:not([hidden])')?.contains(document.activeElement)"


def test_alert_confirm_and_prompt(browser):
    browser.click_in_page("#alert")
    browser.wait_js(ASKS)
    browser.shot("/tmp/alert.png")
    assert browser.value("document.querySelector('.dialog .from').textContent").endswith(" says")
    assert browser.value("document.querySelector('.dialog .text').textContent") == "hello from the page"
    browser.key("Return")
    browser.wait_js("tyton.tabs.active.title === 'after alert' && !document.querySelector('.dialog-layer')")
    browser.click_in_page("#confirm")
    browser.wait_js(ASKS)
    browser.key("Escape")
    browser.wait_js("tyton.tabs.active.title === 'answer false'")
    browser.click_in_page("#confirm")
    browser.wait_js(ASKS)
    browser.click(".dialog button.default")
    browser.wait_js("tyton.tabs.active.title === 'answer true'")
    browser.click_in_page("#prompt")
    browser.wait_js(ASKS)
    browser.type("Ann")
    browser.shot("/tmp/prompt.png")
    browser.key("Return")
    browser.wait_js("tyton.tabs.active.title === 'text Ann'")


def test_a_paste_button_on_a_page(browser):
    """The engine asks before a page gets what was copied elsewhere, with a small menu at the mouse."""
    browser.js("""Cc["@mozilla.org/widget/clipboardhelper;1"].getService(Ci.nsIClipboardHelper).copyString("from elsewhere");""")
    browser.in_page("""document.getElementById('alert').setAttribute('onclick',
        "navigator.clipboard.readText().then(text => { document.title = text; }, error => { document.title = error.name; })"); true""")
    browser.click_in_page("#alert")
    item = browser.wait_js("""(() => {
      const item = document.querySelector('#clipboardReadPasteMenuPopup menuitem');
      const box = item?.parentElement.state === 'open' && !item.disabled && item.getBoundingClientRect();
      return box && [item.screenX + box.width / 2, item.screenY + box.height / 2].map(Math.round);
    })()""")
    browser.shot("/tmp/paste.png")
    browser.click_at(*item)
    browser.wait_js("tyton.tabs.active.title === 'from elsewhere'")


def test_question_waits_in_its_own_tab(browser):
    browser.click_in_page("#alert")
    browser.wait_js(ASKS)
    browser.key("ctrl+t")
    browser.wait_js("tyton.tabs.list.length === 2 && document.querySelector('.dialog-layer').hidden")
    assert browser.value("document.activeElement.id") == "address"
    assert browser.value("document.querySelector('.tab').classList.contains('asking')")
    browser.key("ctrl+1")
    browser.wait_js(ASKS)
    # Closing the tab answers the question.
    browser.js("tyton.tabs.close(tyton.tabs.active);")
    browser.wait_js("tyton.tabs.list.length === 1 && !document.querySelector('.dialog-layer')")


def test_choosing_from_a_list(browser):
    browser.click_in_page("#choice")
    time.sleep(0.5)
    browser.shot("/tmp/choice.png")
    browser.key("Down", "Down", "Return")
    browser.wait(lambda: browser.in_page("choice.value") == "three", "the third choice")


SUGGESTIONS = "document.getElementById('autocomplete')?.state === 'open'"


def test_suggestions_of_a_website(browser):
    browser.in_page("form.innerHTML = '<input id=color list=colors><datalist id=colors><option>Red<option>Green</datalist>'; true")
    browser.click_in_page("#color")
    browser.type("gr")
    browser.wait_js(SUGGESTIONS)
    browser.key("Down", "Return")
    browser.wait(lambda: browser.in_page("color.value") == "Green", "the suggestion in the field")


def test_suggestions_from_what_was_typed_before(browser, site):
    browser.click_in_page("#needed")
    browser.type("Springfield")
    browser.key("Return")
    browser.wait_loaded(site + "two.html?q=Springfield")
    browser.key("alt+Left")
    browser.wait_loaded(site + "index.html")
    browser.in_page("needed.value = ''; true")
    browser.click_in_page("#needed")
    browser.type("Spr")
    browser.wait_js(SUGGESTIONS)
    browser.key("Down", "Return")
    browser.wait(lambda: browser.in_page("needed.value") == "Springfield", "the suggestion in the field")


def test_form_says_what_is_missing(browser):
    browser.click_in_page("#send")
    browser.wait_js("document.getElementById('form-hint').state === 'open'")
    assert browser.value("document.getElementById('form-hint-text').textContent") == "Please fill out this field."
    browser.shot("/tmp/hint.png")
    browser.type("x")
    browser.wait_js("document.getElementById('form-hint').state === 'closed'")
    browser.click_in_page("#send")
    browser.wait_js("tyton.tabs.active.url.endsWith('two.html?q=x')")


def test_tooltip_and_link_address(browser):
    browser.xdo("mousemove", *browser.center_in_page("#image"))
    browser.wait_js("document.getElementById('page-tooltip').state === 'open' || document.getElementById('engine-tooltip').state === 'open'")
    browser.xdo("mousemove", *browser.center_in_page("#same"))
    browser.wait_js("!document.getElementById('status').hidden && document.getElementById('status').textContent.endsWith('/two.html')")
    browser.xdo("mousemove", 700, 700)
    browser.wait_js("document.getElementById('status').hidden")


def test_sending_a_form_again_asks_first(browser):
    browser.in_page("""(() => {
      document.body.innerHTML = '<form method="post"><input name="a" value="1"></form>';
      setTimeout(() => document.forms[0].submit());
    })()""")
    browser.wait_js("tyton.tabs.active.title.startsWith('received ')")
    first = browser.value("tyton.tabs.active.title")
    browser.key("F5")
    browser.wait_js(ASKS)
    if driver.OWN_BUILD:  # otherwise Firefox's own file asks
        assert browser.value(HEADING) == "Send the form again?"
    browser.key("Escape")
    browser.wait_js("!document.querySelector('.dialog-layer')")
    assert browser.value("tyton.tabs.active.title") == first
    browser.key("F5")
    browser.wait_js(ASKS)
    browser.key("Return")
    browser.wait_js("tyton.tabs.active.title.startsWith('received ') && tyton.tabs.active.title !== args[0]", first)


def test_websites_see_firefox(browser):
    # Websites switch features on by this name, so it has to be exactly Firefox's.
    assert re.fullmatch(r"Mozilla/5\.0 \([^)]*; rv:(\d+\.0)\) Gecko/20100101 Firefox/\1", browser.in_page("navigator.userAgent"))


def test_pointer_lock_notice(browser):
    browser.click_in_page("#lock")
    browser.wait_js("document.getElementById('notice').matches(':popover-open')")
    assert "hides your mouse pointer" in browser.value("document.getElementById('notice').textContent")
    browser.key("Escape")
    browser.wait(lambda: browser.in_page("document.pointerLockElement === null"), "the pointer to come back")
    browser.wait_js("!document.getElementById('notice').matches(':popover-open')")


def test_page_that_asks_to_stay(browser, site):
    browser.js("tyton.tabs.open({ url: args[0] });", site + "stay.html")
    browser.wait_loaded(site + "stay.html")
    browser.click_in_page("#touch")
    browser.wait_js("tyton.tabs.active.title === 'touched'")
    browser.key("ctrl+w")
    browser.wait_js(ASKS)
    if driver.OWN_BUILD:
        assert browser.value(HEADING) == "Leave this page?"
    browser.key("Escape")
    browser.wait_js("!document.querySelector('.dialog-layer')")
    assert browser.value("tyton.tabs.list.length") == 2
    browser.key("ctrl+w")
    browser.wait_js(ASKS)
    browser.key("Return")
    browser.wait_js("tyton.tabs.list.length === 1")


def test_find(browser):
    browser.key("ctrl+f")
    browser.wait_js("tyton.findbar && !tyton.findbar.hidden")
    browser.type("walrus")
    browser.wait_js("tyton.findbar._foundMatches?.value?.includes('2') || tyton.findbar._foundMatches?.textContent?.includes('2')")
    browser.shot("/tmp/find.png")
    browser.key("Return", "Escape")
    browser.wait_js("tyton.findbar.hidden")
    assert browser.in_page("String(getSelection())") == "walrus"


def test_zoom_is_remembered_for_the_website(browser, site):
    browser.key("ctrl+plus", "ctrl+plus")
    browser.wait_js("Math.abs(tyton.tabs.active.page.browsingContext.fullZoom - 1.2) < 0.001")
    browser.key("ctrl+t")
    browser.type(site.removeprefix("http://") + "two.html")
    browser.key("Return")
    browser.wait_loaded(site + "two.html")
    assert browser.value("tyton.tabs.active.page.browsingContext.fullZoom") == pytest.approx(1.2)
    browser.key("ctrl+0")
    browser.wait_js("tyton.tabs.active.page.browsingContext.fullZoom === 1")


def test_zoom_with_the_mouse_wheel(browser):
    place = browser.center_in_page("#words")
    browser.click_at(*place, button=4, keys="ctrl")
    browser.wait_js("Math.abs(tyton.tabs.active.page.browsingContext.fullZoom - 1.1) < 0.001")
    browser.click_at(*place, button=5, keys="ctrl")
    browser.wait_js("tyton.tabs.active.page.browsingContext.fullZoom === 1")


def test_page_source_and_error_page(browser):
    browser.js("tyton.navigate('http://127.0.0.1:1/');")
    browser.wait_js("!tyton.tabs.active.loading")
    time.sleep(0.5)
    browser.shot("/tmp/error.png")
    assert browser.value("tyton.tabs.active.url") == "http://127.0.0.1:1/"


def test_no_errors(browser):
    assert browser.problems() == []
