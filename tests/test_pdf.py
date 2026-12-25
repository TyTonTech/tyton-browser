import os


def open_pdf(browser, site):
    browser.js("tyton.navigate(args[0]);", site + "two-pages.pdf")
    browser.wait_loaded(site + "two-pages.pdf")
    wait_drawn(browser)


def wait_drawn(browser):
    browser.wait(lambda: browser.in_page("document.querySelector('.textLayer')?.textContent.includes('red fox')"), "the first page")


def found(browser):
    """What the find bar says about its matches."""
    return browser.value("tyton.findbar._foundMatches.value || tyton.findbar._foundMatches.textContent")


def find_bars(browser):
    """The find bars that can be seen."""
    return browser.value("[...document.querySelectorAll('findbar')].filter(bar => bar.getBoundingClientRect().height > 0).length")


def test_pdf_opens_in_its_tab(browser, site):
    open_pdf(browser, site)
    assert browser.in_page("document.querySelectorAll('.page').length") == 2
    assert browser.value("tyton.tabs.active.title") == "two-pages.pdf"
    browser.shot("/tmp/pdf.png")
    assert browser.value("tyton.tabs.active.url") == site + "two-pages.pdf"


def test_find_in_a_pdf(browser, site):
    open_pdf(browser, site)
    browser.key("ctrl+f")
    browser.wait_js("tyton.findbar && !tyton.findbar.hidden")
    browser.type("blue bird")
    browser.wait(lambda: browser.in_page("document.querySelector('.highlight.selected')?.textContent") == "blue bird", "the words to be marked")
    browser.wait(lambda: found(browser).startswith("1"), "the number of matches")
    # The find bar of another tab still searches that one.
    browser.js("tyton.tabs.open({ url: args[0] });", site + "index.html")
    browser.wait_loaded(site + "index.html")
    assert find_bars(browser) == 0
    browser.key("ctrl+f")
    browser.type("walrus")
    browser.wait(lambda: found(browser).startswith("1 of 2"), "matches on the website")


def test_find_bar_stays_with_its_tab(browser, site):
    browser.key("ctrl+f")
    browser.type("page")
    browser.wait(lambda: found(browser), "matches")
    browser.key("ctrl+t")
    browser.wait_js("tyton.tabs.active.empty")
    assert find_bars(browser) == 0
    browser.key("ctrl+w")
    browser.wait_loaded(site + "index.html")
    assert find_bars(browser) == 1
    assert browser.value("tyton.findbar._findField.value") == "page"


def test_pdf_can_be_saved(browser, site, tmp_path):
    open_pdf(browser, site)
    file = tmp_path / "saved.pdf"
    browser.click_in_page("#downloadButton")
    browser.save_as(file)
    original = os.path.join(os.path.dirname(__file__), "site", "two-pages.pdf")
    browser.wait(lambda: file.read_bytes() == open(original, "rb").read(), "all of the file")


def test_downloaded_pdf_opens_in_a_tab(browser, site, tmp_path):
    browser.js("""
      Services.prefs.setIntPref("browser.download.folderList", 2);
      Services.prefs.setStringPref("browser.download.dir", args[0]);
    """, str(tmp_path))
    browser.in_page("""(() => {
      const link = document.createElement('a');
      link.href = 'two-pages.pdf';
      link.download = 'mine.pdf';
      link.id = 'download';
      link.textContent = 'download';
      document.body.prepend(link);
    })()""")
    browser.click_in_page("#download")
    browser.wait_js("document.querySelector('.download.done')")
    browser.click("#downloads")
    browser.wait_js("document.getElementById('download-panel').matches(':popover-open')")
    browser.click(".download .open")
    browser.wait_js("tyton.tabs.active.url === args[0]", (tmp_path / "mine.pdf").as_uri())
    wait_drawn(browser)
    assert browser.value("tyton.tabs.list.length") == 2
    browser.js("document.querySelector('.download .remove').click();")
