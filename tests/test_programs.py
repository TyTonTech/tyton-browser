"""Links that open another program, such as those of games, meetings and mail."""

import os
from unittest import mock

import pytest

from driver import Browser

QUESTION = "[...document.querySelectorAll('#pages > .dialogStack .dialogFrame')].find(frame => frame.contentDocument?.querySelector('dialog')?._buttons)"
ACCEPT = f"{QUESTION}?.contentDocument.querySelector('dialog').getButton('accept')"


@pytest.fixture(scope="module")
def opened(tmp_path_factory):
    """What a program on this computer was given to open. It is there for "tytontest:" links."""
    home = tmp_path_factory.mktemp("programs")
    applications = home / "applications"
    applications.mkdir()
    file, program = home / "opened.txt", home / "player.sh"
    file.touch()
    program.write_text(f'#!/bin/sh\necho "$1" >> "{file}"\n')
    program.chmod(0o755)
    (applications / "player.desktop").write_text(
        f"[Desktop Entry]\nType=Application\nName=Test Player\nExec={program} %u\nMimeType=x-scheme-handler/tytontest;\n")
    (applications / "mimeapps.list").write_text(
        "[Default Applications]\nx-scheme-handler/tytontest=player.desktop\n")
    with mock.patch.dict(os.environ, XDG_DATA_HOME=str(home), XDG_CONFIG_HOME=str(home)):
        yield file


@pytest.fixture(scope="module")
def shared(site, opened):
    with Browser(site + "index.html") as browser:
        browser.wait_loaded(site + "index.html")
        yield browser


def ask(browser):
    """Clicks a link to the other program, and gives what TyTon asks."""
    browser.in_page("document.body.insertAdjacentHTML('afterbegin', '<a id=play href=tytontest:film>play</a>')")
    browser.click_in_page("#play")
    browser.wait_js(f"{ACCEPT}?.disabled === false")  # the engine gives everyone a second to read it
    return browser.value(f"{QUESTION}.contentDocument.querySelector('dialog').textContent")


def test_a_link_opens_another_program(browser, opened):
    assert "Test Player" in ask(browser)
    browser.shot("/tmp/program.png")
    browser.click_at(*browser.value(f"""(() => {{
        const button = {ACCEPT};
        const box = button.getBoundingClientRect();
        const window = button.documentGlobal;
        return [window.mozInnerScreenX + box.left + box.width / 2, window.mozInnerScreenY + box.top + box.height / 2].map(Math.round);
    }})()"""))
    browser.wait(lambda: opened.read_text() == "tytontest:film\n", "the program to open the link")
    browser.wait_js(f"!{QUESTION}")
    assert browser.value("tyton.tabs.active.title") == "Page one"


def test_or_not(browser, opened):
    before = opened.read_text()
    ask(browser)
    browser.key("Escape")
    browser.wait_js(f"!{QUESTION}")
    browser.wait(lambda: browser.in_page("document.hasFocus()"), "the page to have the keyboard")
    assert opened.read_text() == before


def test_no_errors(browser):
    assert browser.problems() == []
