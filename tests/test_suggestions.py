"""What the address bar suggests while the user types: visited pages and bookmarks."""

import pytest

VALUE = "document.getElementById('address').value"


def shown(browser):
    """The suggestions that the user sees, as [title, address]; None without a list."""
    return browser.value("""(() => {
      const list = document.getElementById("suggestions");
      return list.matches(":popover-open")
        ? [...list.children].map(row => [...row.querySelectorAll("span")].map(part => part.textContent))
        : null;
    })()""")


def type_new(browser, text):
    browser.key("ctrl+l")
    browser.type(text)


@pytest.fixture
def visited(browser, site):
    """The user has been on both pages, and has no bookmarks."""
    browser.js("""
      const { PlacesUtils } = ChromeUtils.importESModule("resource://gre/modules/PlacesUtils.sys.mjs");
      await PlacesUtils.history.clear();
      const { Bookmarks } = ChromeUtils.importESModule("resource://tyton/modules/Bookmarks.sys.mjs");
      Bookmarks.items.length = 0;
      Bookmarks.changed(false);""")
    for name, title in ("two.html", "Page two"), ("index.html", "Page one"):
        browser.js("tyton.navigate(args[0]);", site + name)
        browser.wait_loaded(site + name)
        browser.wait_js("""(async () => {
          const { PlacesUtils } = ChromeUtils.importESModule("resource://gre/modules/PlacesUtils.sys.mjs");
          return (await PlacesUtils.history.fetch(args[0]))?.title === args[1];
        })()""", site + name, title)
    return browser


def test_visited_pages_are_found_by_title_and_address(visited, site):
    host = site.removeprefix("http://")
    type_new(visited, "page tw")
    visited.wait(lambda: shown(visited) == [["Page two", host + "two.html"]], "page two")
    visited.shot("/tmp/suggestions.png")
    type_new(visited, "index")
    visited.wait(lambda: shown(visited) == [["Page one", host + "index.html"]], "page one")
    type_new(visited, "nothing has this")
    visited.wait(lambda: shown(visited) is None, "no list")


def test_a_click_opens_the_page(visited, site):
    type_new(visited, "two")
    visited.wait(lambda: shown(visited), "the list")
    visited.click("#suggestions li")
    visited.wait_loaded(site + "two.html")
    assert shown(visited) is None
    assert visited.value("tyton.tabs.list.length") == 1


def test_arrow_keys_choose(visited, site):
    type_new(visited, "page")
    visited.wait(lambda: len(shown(visited) or []) == 2, "both pages")
    pages = ["http://" + address for _, address in shown(visited)]
    visited.key("Down")
    assert visited.value(VALUE) == pages[0]
    visited.key("Down")
    assert visited.value(VALUE) == pages[1]
    visited.key("Down")
    assert visited.value(VALUE) == "page"
    visited.key("Up")
    assert visited.value(VALUE) == pages[1]
    visited.key("Return")
    visited.wait_loaded(pages[1])
    assert shown(visited) is None


def test_escape_closes_the_list_first(visited, site):
    type_new(visited, "two")
    visited.wait(lambda: shown(visited), "the list")
    visited.key("Down", "Escape")
    assert shown(visited) is None
    assert visited.value(VALUE) == "two"
    visited.key("Escape")
    assert visited.value(VALUE) == site + "index.html"


def test_a_known_website_is_completed(visited, site):
    news = site.replace("127.0.0.1", "news.localhost")
    visited.js("tyton.navigate(args[0]);", news + "two.html")
    visited.wait_loaded(news + "two.html")
    type_new(visited, "ne")
    visited.wait_js(VALUE + " === args[0]", news[len("http://"):-1])
    assert visited.value("[document.getElementById('address').selectionStart, document.getElementById('address').selectionEnd]") \
        == [2, len(news) - len("http:///")]
    visited.type("ws")
    visited.key("Return")
    visited.wait_loaded(news)


def test_who_types_on_quickly_still_gets_the_known_website(visited, site):
    news = site.replace("127.0.0.1", "news.localhost")
    visited.js("tyton.navigate(args[0]);", news + "two.html")
    visited.wait_loaded(news + "two.html")
    type_new(visited, "ne")
    visited.wait_js(VALUE + " === args[0]", news[len("http://"):-1])
    # From here on the next answer about known websites doesn't come in time.
    places = 'ChromeUtils.importESModule("resource://gre/modules/PlacesUtils.sys.mjs").PlacesUtils'
    visited.js(f"window.connect = {places}.promiseDBConnection; {places}.promiseDBConnection = () => new Promise(() => {{}});")
    try:
        visited.type("ws")
        assert visited.value(VALUE) == news[len("http://"):-1]
        visited.key("Return")
        visited.wait_loaded(news)
    finally:
        visited.js(f"{places}.promiseDBConnection = window.connect;")


def test_what_the_user_deletes_doesnt_come_back(visited, site):
    news = site.replace("127.0.0.1", "news.localhost")
    visited.js("tyton.navigate(args[0]);", news + "two.html")
    visited.wait_loaded(news + "two.html")
    type_new(visited, "new")
    visited.wait_js(VALUE + ".length > 3")
    visited.key("BackSpace")
    visited.wait(lambda: shown(visited), "the list")
    assert visited.value(VALUE) == "new"


def test_bookmarks_are_found(visited):
    visited.js("""
      const { Bookmarks } = ChromeUtils.importESModule("resource://tyton/modules/Bookmarks.sys.mjs");
      Bookmarks.toggle({ title: "My favourite", url: "https://bookmark.example/some/page", icon: "" });""")
    type_new(visited, "favou")
    visited.wait(lambda: shown(visited) == [["My favourite", "bookmark.example/some/page"]], "the bookmark")
    type_new(visited, "book")
    visited.wait_js(VALUE + " === 'bookmark.example'")


def test_a_suggestion_can_be_forgotten(visited, site):
    type_new(visited, "two")
    visited.wait(lambda: shown(visited), "the list")
    visited.key("Down", "shift+Delete")
    visited.wait(lambda: shown(visited) is None, "no list")
    assert visited.value(VALUE) == "two"
    assert not visited.js("""
      const { PlacesUtils } = ChromeUtils.importESModule("resource://gre/modules/PlacesUtils.sys.mjs");
      return !!await PlacesUtils.history.fetch(args[0]);""", site + "two.html")


def test_the_list_goes_with_the_address_bar(visited):
    type_new(visited, "page")
    visited.wait(lambda: shown(visited), "the list")
    visited.click_at(700, 700)
    assert shown(visited) is None
