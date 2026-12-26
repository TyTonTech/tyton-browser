import time


def titles(browser):
    return browser.value("tyton.tabs.list.map(tab => tab.title)")


def urls(browser):
    return browser.value("tyton.tabs.list.map(tab => tab.url.split('/').at(-1))")


def active(browser):
    return browser.value("tyton.tabs.list.indexOf(tyton.tabs.active)")


def test_first_page_shows_title_icon_and_address(browser, site):
    assert titles(browser) == ["Page one"]
    assert browser.value("document.querySelector('.tab.active .title').textContent") == "Page one"
    assert browser.value("document.getElementById('address').value") == site + "index.html"
    assert browser.value("document.title") == "Page one - TyTon Browser"
    browser.wait_js("tyton.tabs.active.icon.startsWith('data:image/png')")
    browser.wait_js("document.querySelector('.tab .icon img').naturalWidth === 32")


def test_new_tab_is_empty_and_starts_no_process(browser):
    browser.key("ctrl+t")
    browser.wait_js("tyton.tabs.list.length === 2")
    assert active(browser) == 1
    assert browser.value("tyton.tabs.active.page === null")
    assert browser.value("document.activeElement.id") == "address"


def test_typing_an_address(browser, site):
    browser.key("ctrl+t")
    browser.type(site.removeprefix("http://") + "two.html")
    browser.key("Return")
    browser.wait_loaded(site + "two.html")
    assert titles(browser) == ["Page one", "Page two"]
    assert browser.value("document.activeElement.localName") == "browser"


def test_typing_words_searches(browser):
    browser.key("ctrl+l")
    browser.type("two words")
    browser.key("Return")
    browser.wait_js("tyton.tabs.active.url === 'https://www.google.com/search?q=two+words'")


def test_escape_puts_the_address_back(browser, site):
    browser.key("ctrl+l")
    browser.type("abc")
    browser.key("Escape")
    assert browser.value("document.getElementById('address').value") == site + "index.html"


def test_link_in_same_tab_and_back(browser, site):
    browser.click_in_page("#same")
    browser.wait_loaded(site + "two.html")
    assert browser.value("!document.getElementById('back').disabled && document.getElementById('forward').disabled")
    browser.key("alt+Left")
    browser.wait_loaded(site + "index.html")
    browser.wait_js("!document.getElementById('forward').disabled")
    browser.click("#forward")
    browser.wait_loaded(site + "two.html")
    browser.click("#back")
    browser.wait_loaded(site + "index.html")


def test_middle_click_and_ctrl_click_open_background_tabs(browser):
    browser.click_in_page("#same", button=2)
    browser.wait_js("tyton.tabs.list.length === 2 && !tyton.tabs.list[1].loading")
    browser.click_in_page("#same", keys="ctrl")
    browser.wait_js("tyton.tabs.list.length === 3 && !tyton.tabs.list[2].loading")
    assert active(browser) == 0
    assert titles(browser) == ["Page one", "Page two", "Page two"]


def test_ctrl_shift_click_opens_tab_in_front(browser):
    browser.xdo("keydown", "ctrl", "keydown", "shift")
    browser.click_in_page("#same")
    browser.xdo("keyup", "shift", "keyup", "ctrl")
    browser.wait_js("tyton.tabs.list.length === 2 && tyton.tabs.active === tyton.tabs.list[1]")


def test_shift_click_opens_a_window(browser):
    browser.click_in_page("#same", keys="shift")
    browser.wait_js("[...Services.wm.getEnumerator('navigator:browser')].length === 2")
    browser.wait_js("tyton.tabs.active?.title === 'Page two'")


def test_new_tab_link_and_window_open(browser):
    browser.click_in_page("#blank")
    browser.wait_js("tyton.tabs.list.length === 2 && tyton.tabs.active.title === 'Page two' && !tyton.tabs.active.loading")
    assert "opener: false" in browser.in_page("document.body.innerText")
    browser.key("ctrl+w")
    browser.wait_js("tyton.tabs.list.length === 1")
    browser.click_in_page("#open")
    browser.wait_js("tyton.tabs.list.length === 2 && tyton.tabs.active.title === 'Page two' && !tyton.tabs.active.loading")
    assert "opener: true" in browser.in_page("document.body.innerText")
    # The page can close the tab it opened.
    browser.click_in_page("#close")
    browser.wait_js("tyton.tabs.list.length === 1")


def test_closing_shows_the_tab_it_came_from(browser):
    browser.key("ctrl+t")
    browser.key("ctrl+1")
    browser.click_in_page("#blank")
    browser.wait_js("tyton.tabs.list.length === 3 && !tyton.tabs.active.loading")
    assert active(browser) == 1
    browser.click(".tab.active .close")
    browser.wait_js("tyton.tabs.list.length === 2")
    assert active(browser) == 0


def test_a_page_brings_up_the_tab_that_it_opened(browser):
    browser.click_in_page("#open")
    browser.wait_js("tyton.tabs.list.length === 2 && tyton.tabs.active.title === 'Page two'")
    browser.key("ctrl+1")
    browser.wait_js("tyton.tabs.active === tyton.tabs.list[0]")
    browser.in_page("box.setAttribute('onclick', 'opened.focus()'); true")
    browser.click_in_page("#box")
    browser.wait_js("tyton.tabs.active === tyton.tabs.list[1]")
    browser.wait(lambda: browser.in_page("document.hasFocus()"), "the page to have the keyboard")


def test_a_page_gets_the_keyboard_when_its_tab_shows(browser, site):
    record = "window.typed = ''; addEventListener('keydown', ({ key }) => { window.typed += key }, true); true"
    browser.in_page(record)
    browser.js("tyton.tabs.open({ url: args[0] });", site + "two.html")
    browser.wait_loaded(site + "two.html")
    browser.in_page(record)
    browser.type("new")
    browser.wait(lambda: browser.in_page("typed") == "new", "the new page to get what was typed")
    browser.key("ctrl+Tab")
    browser.type("old")
    browser.wait(lambda: browser.in_page("typed").endswith("old"), "the other page to get what was typed")


def test_the_address_field_keeps_the_keyboard_when_a_page_shows_late(browser, site):
    browser.js("tyton.tabs.open({ url: args[0] }); tyton.toolbar.focusAddress();", site + "two.html")
    browser.wait_loaded(site + "two.html")
    browser.wait_js("tyton.tabs.active.page.classList.contains('showing')")
    assert browser.value("document.activeElement.id") == "address"


def test_middle_click_closes_a_tab(browser):
    browser.key("ctrl+t")
    browser.wait_js("tyton.tabs.list.length === 2")
    browser.click(".tab:nth-child(1)", button=2)
    browser.wait_js("tyton.tabs.list.length === 1")
    assert urls(browser) == [""]


def test_reopen_closed_tab_keeps_its_history(browser, site):
    browser.key("ctrl+t")
    browser.type(site.removeprefix("http://") + "index.html")
    browser.key("Return")
    browser.wait_loaded(site + "index.html")
    browser.click_in_page("#same")
    browser.wait_loaded(site + "two.html")
    browser.key("ctrl+w")
    browser.wait_js("tyton.tabs.list.length === 1")
    browser.key("ctrl+shift+t")
    browser.wait_js("tyton.tabs.list.length === 2")
    browser.wait_loaded(site + "two.html")
    browser.key("alt+Left")
    browser.wait_loaded(site + "index.html")


def test_switching_by_keyboard(browser, site):
    browser.click_in_page("#same", button=2)
    browser.wait_js("tyton.tabs.list.length === 2 && !tyton.tabs.list[1].loading")
    browser.key("ctrl+Tab")
    browser.wait_js("tyton.tabs.active === tyton.tabs.list[1]")
    browser.wait_js("tyton.tabs.active.page.classList.contains('showing') && !tyton.tabs.list[0].page.classList.contains('showing')")
    assert browser.value("document.getElementById('address').value") == site + "two.html"
    browser.key("ctrl+Tab")
    browser.wait_js("tyton.tabs.active === tyton.tabs.list[0]")
    browser.key("ctrl+shift+Tab")
    browser.wait_js("tyton.tabs.active === tyton.tabs.list[1]")
    browser.key("ctrl+1")
    browser.wait_js("tyton.tabs.active === tyton.tabs.list[0]")
    browser.key("ctrl+9")
    browser.wait_js("tyton.tabs.active === tyton.tabs.list[1]")


def drag(browser, start, end):
    browser.xdo("mousemove", *start, "mousedown", 1)
    for step in range(1, 13):
        browser.xdo("mousemove", *(round(a + (b - a) * step / 12) for a, b in zip(start, end)))
        time.sleep(0.03)
    time.sleep(0.2)
    browser.xdo("mouseup", 1)


def test_a_link_dropped_beside_the_tabs_opens_in_a_new_one(browser):
    x, y = browser.center("#new-tab")
    drag(browser, browser.center_in_page("#same"), (x + 300, y))
    browser.wait_js("tyton.tabs.list.length === 2 && tyton.tabs.active.title === 'Page two'")
    assert titles(browser) == ["Page one", "Page two"]


def test_a_link_from_elsewhere_dropped_on_a_page_opens_in_a_new_tab(browser):
    browser.in_page("window.kept = true")
    browser.click_in_page("#same", keys="shift")
    browser.wait_js("[...Services.wm.getEnumerator('navigator:browser')].length === 2 && tyton.tabs.active.title === 'Page two'")
    browser.js("window.resizeTo(600, 500); window.moveTo(780, 380);")
    time.sleep(0.5)
    drag(browser, browser.center_in_page("#back"), (300, 700))
    first = "[...Services.wm.getEnumerator('navigator:browser')].find(window => window.outerWidth > 600).tyton.tabs"
    browser.wait_js(f"{first}.list.length === 2 && {first}.active.title === 'Page one'")
    assert browser.value(f"{first}.list[0].page !== null")


def test_dragging_a_tab(browser):
    browser.click_in_page("#same", button=2)
    browser.wait_js("tyton.tabs.list.length === 2 && !tyton.tabs.list[1].loading")
    x, y = browser.center(".tab:nth-child(1)")
    browser.xdo("mousemove", x, y, "mousedown", 1)
    for step in range(1, 16):
        browser.xdo("mousemove", x + step * 20, y)
        time.sleep(0.02)
    browser.xdo("mouseup", 1)
    browser.wait_js("tyton.tabs.list[0].title === 'Page two'")
    assert browser.value("[...document.querySelectorAll('.tab .title')].map(title => title.textContent)") == ["Page two", "Page one"]
    assert active(browser) == 1


def open_in_background(browser, site, count):
    for number in range(1, count + 1):
        browser.js("tyton.tabs.open({ url: args[0], background: true });", site + f"two.html?{number}")
    browser.wait_js("tyton.tabs.list.every(tab => !tab.loading)")


def test_dragging_a_tab_with_a_fast_and_unsteady_hand(browser, site):
    open_in_background(browser, site, 4)
    order = "tyton.tabs.list.map(tab => tab.url.split('?')[1] ?? '0').join('')"
    shown = "[...document.querySelectorAll('.tab')].map(element => tyton.tabs.list.findIndex(tab => tab.id == element.dataset.id)).join('')"
    left, right = browser.center(".tab:nth-child(1)"), browser.center(".tab:nth-child(5)")

    def fling(start, end, steps):
        """The mouse leaves the strip at once, and the window hears of only a few places on its way."""
        browser.xdo("mousemove", *start, "mousedown", 1)
        for step in range(1, steps + 1):
            browser.xdo("mousemove", *(round(a + (b - a) * step / steps) for a, b in zip(start, end)))
            time.sleep(0.03)
        browser.xdo("mouseup", 1)

    fling(right, (left[0] - 20, left[1] + 300), 3)
    browser.wait_js(f"{order} === '40123'")
    fling(left, (right[0] + 20, right[1]), 1)
    browser.wait_js(f"{order} === '01234'")
    assert browser.value(shown) == "01234"
    # The button was let go outside: the next move over the strip drags nothing.
    browser.xdo("mousemove", *left, "mousemove", *right)
    time.sleep(0.2)
    assert browser.value(order) == "01234"
    assert browser.value("document.querySelector('.dragging') === null")


def test_sleeping_tab_keeps_its_history(browser, site):
    browser.click_in_page("#same")
    browser.wait_loaded(site + "two.html")
    browser.key("ctrl+t")
    browser.js("await tyton.tabs.sleep(tyton.tabs.list[0]);")
    assert browser.value("tyton.tabs.list[0].asleep && tyton.tabs.list[0].page === null")
    assert titles(browser)[0] == "Page two"
    browser.click(".tab:nth-child(1)")
    browser.wait_loaded(site + "two.html")
    browser.key("alt+Left")
    browser.wait_loaded(site + "index.html")


def test_crashed_page_can_be_loaded_again(browser, site):
    import os
    import signal

    os.kill(browser.value("tyton.tabs.active.page.browsingContext.currentWindowGlobal.osPid"), signal.SIGKILL)
    browser.wait_js("tyton.tabs.active.crashed && !document.getElementById('crashed').hidden")
    browser.key("F5")
    browser.wait_loaded(site + "index.html")
    assert browser.value("document.getElementById('crashed').hidden")
    assert browser.in_page("document.title") == "Page one"


def test_no_errors(browser):
    assert browser.problems() == []
