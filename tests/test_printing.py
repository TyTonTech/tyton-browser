"""Printing, with the engine's own preview inside the tab, and other questions the engine asks there."""

import subprocess

import pytest

PREVIEW = "document.querySelector('.printPreviewBrowser')"
# Something stays laid out while its tab is in the background, but isn't visible.
VISIBLE = f"{PREVIEW}?.checkVisibility({{ visibilityProperty: true }})"


def wait_for_preview(browser, sheets=1):
    """Waits until the tab shows what the printed page will look like."""
    browser.wait_js(f"{VISIBLE} && {PREVIEW}.getAttribute('sheet-count') === '{sheets}' && !{PREVIEW}.parentElement.hasAttribute('rendering')")


def wait_for_end(browser):
    browser.wait_js(f"!{PREVIEW}")
    browser.wait(lambda: browser.in_page("document.hasFocus()"), "the page to have the keyboard")


def click_in_dialog(browser, selector):
    """Clicks something in the list of settings beside the preview."""
    browser.click_at(*browser.value("""(() => {
        const { contentWindow } = document.querySelector('.printSettingsBrowser');
        const box = contentWindow.document.querySelector(args[0]).getBoundingClientRect();
        return [contentWindow.mozInnerScreenX + box.left + box.width / 2, contentWindow.mozInnerScreenY + box.top + box.height / 2].map(Math.round);
    })()""", selector))


def test_save_as_pdf(browser, site, tmp_path):
    browser.key("ctrl+p")
    wait_for_preview(browser)
    browser.shot("/tmp/print.png")
    click_in_dialog(browser, "#print-button")
    file = tmp_path / "page.pdf"
    browser.save_as(file)
    wait_for_end(browser)
    assert file.read_bytes().startswith(b"%PDF")
    text = subprocess.run(["pdftotext", file, "-"], check=True, capture_output=True, text=True).stdout
    assert "Some words to find" in text


def test_escape_closes_the_preview(browser):
    browser.key("ctrl+p")
    wait_for_preview(browser)
    browser.key("Escape")
    wait_for_end(browser)


def test_a_page_with_a_print_button_of_its_own(browser):
    browser.in_page("document.body.insertAdjacentHTML('afterbegin', '<button id=print onclick=print()>Print</button>')")
    browser.click_in_page("#print")
    wait_for_preview(browser)
    assert browser.value("tyton.tabs.list.length") == 1
    browser.key("Escape")
    wait_for_end(browser)


def test_the_preview_belongs_to_its_tab(browser):
    browser.key("ctrl+p")
    wait_for_preview(browser)
    browser.key("ctrl+t")
    browser.wait_js(f"tyton.tabs.list.length === 2 && {PREVIEW} && !{VISIBLE}")
    browser.type("walrus")
    browser.wait_js("document.getElementById('address').value === 'walrus'")
    browser.key("ctrl+w")
    wait_for_preview(browser)
    browser.key("Escape")
    wait_for_end(browser)


@pytest.mark.parametrize("how", ["goes on", "closes"])
def test_the_preview_ends_with_its_page(browser, site, how):
    browser.key("ctrl+t")
    browser.type(site.removeprefix("http://") + "index.html")
    browser.key("Return")
    browser.wait_loaded(site + "index.html")
    browser.key("ctrl+p")
    wait_for_preview(browser)
    if how == "closes":
        browser.key("ctrl+w")
    else:
        browser.js("tyton.navigate(args[0]);", site + "two.html")
        browser.wait_loaded(site + "two.html")
    wait_for_end(browser)
    assert browser.value("document.querySelectorAll('#pages .dialogStack').length") <= (how == "goes on")


def test_no_errors(browser):
    assert browser.problems() == []
