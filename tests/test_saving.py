"""Saving pages, pictures and what links lead to."""

import os

SITE = os.path.join(os.path.dirname(__file__), "site")


def pick(browser, label):
    browser.wait_js("document.getElementById('menu').state === 'open'")
    browser.js("""
      const menu = document.getElementById('menu');
      menu.activateItem([...menu.children].find(({ label }) => label === args[0]));
    """, label)


def is_same(browser, file, original):
    with open(os.path.join(SITE, original), "rb") as other:
        content = other.read()
    browser.wait(lambda: file.read_bytes() == content, "all of the file")


def test_picture(browser, tmp_path):
    browser.click_in_page("img", button=3)
    pick(browser, "Save image as...")
    file = tmp_path / "circle"
    browser.save_as(file)
    source = browser.in_page("document.querySelector('img').src").rsplit("/", 1)[1]
    is_same(browser, file, source)


def test_link(browser, tmp_path):
    browser.in_page("document.body.insertAdjacentHTML('afterbegin', '<a id=pdf href=two-pages.pdf>report</a>')")
    browser.click_in_page("#pdf", button=3)
    pick(browser, "Save link as...")
    file = tmp_path / "report.pdf"
    browser.save_as(file)
    is_same(browser, file, "two-pages.pdf")


def test_page(browser, tmp_path):
    browser.key("ctrl+s")
    file = tmp_path / "page.html"
    browser.save_as(file)
    browser.wait(lambda: "Some words to find" in file.read_text(), "the page's text")
