"""What keeps a page from passing for another website, and from getting a click that was meant for something else."""

import json
import socket

import pytest

from test_extras import answer, request_text

ADDRESS = "document.getElementById('address').value"
FAR = "https://www.bank.com." + ("a" * 60 + ".") * 3 + "evil.example/sign-in"


def go(browser, url):
    browser.js("tyton.navigate(args[0]);", url)
    browser.wait_js("!tyton.tabs.active.loading")


# ---- Whose page is it? ----

def test_the_address_stays_when_a_typed_one_brings_no_page(browser, site):
    go(browser, site + "nothing")
    browser.wait_js(ADDRESS + " === args[0]", site + "index.html")


def test_the_address_stays_when_a_website_never_answers(browser, site):
    with socket.create_server(("127.0.0.1", 0)) as silent:
        browser.js("tyton.navigate(args[0]);", f"http://127.0.0.1:{silent.getsockname()[1]}/")
        assert browser.value("tyton.tabs.active.loading")
        browser.js("tyton.commands.stop();")
        browser.wait_js("!tyton.tabs.active.loading")
    browser.wait_js(ADDRESS + " === args[0]", site + "index.html")


def test_a_user_name_in_an_address_is_not_shown(browser, site):
    """https://bank.com@evil.com goes to evil.com."""
    browser.in_page(f"location.href = '{site.replace('//', '//www.bank.com@')}two.html'; true")
    # The engine warns of such an address first.
    browser.wait_js("document.querySelector('.dialog-layer:not([hidden]) .dialog button.default')?.click() ?? tyton.tabs.active.title === 'Page two'")
    browser.wait_js("tyton.tabs.active.title === 'Page two'")
    assert browser.value(ADDRESS) == site + "two.html"


def test_an_empty_page_that_a_website_filled_has_an_address(browser):
    browser.in_page("onclick = () => { open('').document.body.textContent = 'Sign in'; }; true")
    browser.click_at(700, 700)
    browser.wait_js("tyton.tabs.list.length === 2")
    browser.wait_js(ADDRESS + " === 'about:blank'")
    browser.key("ctrl+t")
    browser.wait_js("tyton.tabs.list.length === 3")
    assert browser.value(ADDRESS) == ""


@pytest.mark.parametrize("url, dim", [
    ("https://accounts.bank.com.evil.example.co.uk:8443/sign-in?x", ["https://accounts.bank.com.evil.", ":8443/sign-in?x"]),
    ("http://10.99.99.99:1/", ["http://", ":1/"]),
    ("about:support", []),
])
def test_the_address_brings_out_whose_website_it_is(browser, url, dim):
    browser.js("tyton.navigate(args[0]);", url)
    browser.wait_js("""(() => {
      const { selectionController } = document.getElementById("address").editor;
      const dim = selectionController.getSelection(selectionController.SELECTION_URLSECONDARY);
      const parts = Array.from({ length: dim.rangeCount }, (_, index) => dim.getRangeAt(index).toString());
      return JSON.stringify(parts) === args[0];
    })()""", json.dumps(dim, separators=(",", ":")))
    if dim:
        browser.shot("/tmp/address.png")
    browser.js("tyton.commands.stop();")


def test_a_long_address_can_not_hide_whose_website_it_is(browser):
    go(browser, FAR)
    browser.wait_js("""(() => {
      const field = document.getElementById("address");
      const text = field.editor.rootElement.firstChild;
      const range = document.createRange();
      const end = field.value.indexOf("/sign-in");
      range.setStart(text, end - "evil.example".length);
      range.setEnd(text, end);
      const name = range.getBoundingClientRect();
      const box = field.getBoundingClientRect();
      return name.left >= box.left && name.right <= box.right;
    })()""")


# ---- Clicks that were meant for something else ----

def test_a_question_takes_no_answer_in_its_first_moment(browser):
    """Otherwise a page could make it appear just where the user is about to click."""
    browser.js("Services.perms.removeAll();")
    browser.in_page("onclick = async () => { document.title = await Notification.requestPermission(); }; true")
    browser.click_at(700, 700)
    request_text(browser)
    assert browser.js("""
      const tab = tyton.tabs.active;
      tyton.tabs.open();
      tyton.tabs.show(tab); // now it comes into view again
      const row = document.getElementById("requests").firstElementChild;
      row.querySelector("button").click();
      await new Promise(resolve => setTimeout(resolve, 100));
      return row.isConnected;""")
    answer(browser, "Allow")
    browser.wait_js("tyton.tabs.active.title === 'granted'")
    browser.js("Services.perms.removeAll();")


def test_a_risky_yes_takes_a_moment(browser):
    browser.js("""
      const { prompt } = Services;
      prompt.asyncConfirmEx(tyton.tabs.active.page.browsingContext, prompt.MODAL_TYPE_CONTENT, "Upload this folder?", "Every file",
        prompt.STD_OK_CANCEL_BUTTONS + prompt.BUTTON_POS_1_DEFAULT + prompt.BUTTON_DELAY_ENABLE, null, null, null, null, false, {});""")
    main = "document.querySelector('.dialog .buttons button:last-child')"
    browser.wait_js(main)
    assert browser.value(main + ".disabled")
    browser.wait_js(f"!{main}.disabled")
    browser.key("Escape")
    browser.wait_js("!document.querySelector('.dialog-layer')")


def test_only_devices_are_asked_for_as_devices(browser):
    """A website's process that was taken over could ask for any permission that way."""
    assert browser.in_page("""
      ChromeUtils.domProcessChild.getActor("Devices").sendQuery("Ask", {
        innerWindowID: content.windowGlobalChild.innerWindowId, names: { install: ["x"] },
      })""", as_engine=True) is None
    assert browser.value("document.getElementById('requests').children.length") == 0
