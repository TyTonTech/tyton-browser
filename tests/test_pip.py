"""A video in a small window of its own, which stays above all others."""

import pytest

from test_pages import menu_labels, pick

SMALL = 'Services.wm.getMostRecentWindow("Toolkit:PictureInPicture")'


@pytest.fixture
def video(browser, site):
    browser.js("tyton.navigate(args[0]);", site + "video.html")
    browser.wait_js("tyton.tabs.active.title === 'Video plays'")
    yield browser
    browser.js(f"{SMALL}?.close();")
    browser.wait_js(f"!{SMALL}")


def open_from_menu(browser):
    browser.click_in_page("video", button=3)
    assert "Picture in picture" in menu_labels(browser)
    pick(browser, "Picture in picture")
    browser.wait_js(f"{SMALL}?.document.readyState === 'complete'")


def test_the_menu_opens_it(video):
    open_from_menu(video)
    video.wait_js(f"{SMALL}.innerWidth > 200 && {SMALL}.innerHeight > 100")
    video.wait(lambda: video.in_page("content.document.querySelector('video').isCloningElementVisually", as_engine=True), "the video")
    video.xdo("mousemove", 5, 5)
    video.shot("/tmp/pip.png")


def test_the_keyboard_opens_it(video):
    video.click_in_page("video")
    video.key("ctrl+shift+bracketright")
    video.wait_js(f"{SMALL}?.document.readyState === 'complete'")


def test_the_button_on_the_video_opens_it(video):
    x, y = video.center_in_page("video")
    video.xdo("mousemove", x, y)
    video.xdo("mousemove", x + 5, y)
    button = "content.document.querySelector('video').openOrClosedShadowRoot.querySelector('.pip-wrapper, #pictureInPictureToggle')"
    video.wait(lambda: video.in_page(f"!!{button}?.getBoundingClientRect().width", as_engine=True), "the button")
    video.click_at(*video.in_page(f"""(() => {{
      const box = {button}.getBoundingClientRect();
      return [content.mozInnerScreenX + box.left + box.width / 2, content.mozInnerScreenY + box.top + box.height / 2].map(Math.round);
    }})()""", as_engine=True))
    video.wait_js(f"{SMALL}?.document.readyState === 'complete'")


def test_the_page_goes_on_behind_another_tab(video):
    open_from_menu(video)
    video.js("tyton.tabs.open();")
    assert video.value("tyton.tabs.list[0].page.docShellIsActive")
    video.js("""
      const { Sleep } = ChromeUtils.importESModule("resource://tyton/modules/Sleep.sys.mjs");
      tyton.tabs.list[0].lastShown -= 2 * 3600_000;
      await Sleep.look();""")
    assert not video.value("tyton.tabs.list[0].asleep")


def test_the_small_window_leads_back_to_the_tab(video):
    open_from_menu(video)
    video.js("tyton.tabs.open();")
    video.js(f"{SMALL}.document.getElementById('unpip').click();")
    video.wait_js(f"!{SMALL} && tyton.tabs.active === tyton.tabs.list[0]")


def test_it_closes_with_the_tab(video):
    video.key("ctrl+t")
    video.wait_js("tyton.tabs.list.length === 2")
    video.key("ctrl+1")
    open_from_menu(video)
    video.js("await tyton.tabs.close(tyton.tabs.list[0]);")
    video.wait_js(f"!{SMALL}")
