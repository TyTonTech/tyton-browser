"""Taking over the passwords that another browser saved in a file. All names and passwords here are made up."""

import subprocess
import time

import pytest

from test_saving import pick

DIALOG = "document.querySelector('.dialog-layer:not([hidden])')"
HEADER = "name,url,username,password,note\n"


@pytest.fixture(autouse=True)
def no_logins(browser):
    yield
    browser.js("await Services.logins.removeAllUserFacingLoginsAsync();")


def choose(browser, file):
    """The menu button, and then the system's window for picking a file."""
    browser.click("#options")
    pick(browser, "Import passwords...")
    search = ["xdotool", "search", "--onlyvisible", "--name", "^Choose the file"]
    browser.wait(lambda: subprocess.run(search, env=browser.env, capture_output=True).stdout, "the window to pick a file")
    time.sleep(0.5)
    if file is None:
        browser.key("Escape")
        return
    browser.key("ctrl+l")
    browser.key("ctrl+a")
    browser.type(str(file))
    time.sleep(0.5)
    browser.key("Return")


def import_file(browser, tmp_path, content, name="Passwords.csv"):
    """What TyTon says about it."""
    file = tmp_path / name
    file.write_bytes(content.encode() if isinstance(content, str) else content)
    choose(browser, file)
    browser.wait_js(DIALOG)
    return file, browser.value(DIALOG + ".querySelector('.text').textContent")


def press(browser, label):
    time.sleep(1.1)  # deleting can't be chosen at once
    browser.js(DIALOG + "; [...document.querySelectorAll('.dialog-layer:not([hidden]) button')].find(one => one.textContent === args[0]).click();", label)
    browser.wait_js("!" + DIALOG)


def logins(browser):
    return browser.value("""Services.logins.getAllLogins().then(list =>
        list.map(one => [one.origin, one.username, one.password].join(" ")).sort())""")


def test_a_file_from_chrome(browser, site, tmp_path):
    host = site.rstrip("/")
    file, text = import_file(browser, tmp_path, "\ufeff" + HEADER +
        f"here,{site}login.html,ann,secret1,\n"
        "Example,https://www.example.com/sign/in?a=1,bob,\"a,\"\"b\"\" ü\",\"two\nlines\"\n"
        "Example,https://www.example.com/,bella,second,\n"
        "Example,https://www.example.com/other,bob,older,\n"
        "An app,android://aBc_1-2==@com.example.app/,carl,app-secret,\n"
        "None,https://empty.example/,dora,,\n"
        "No name,https://noname.example/,,only-password,\n"
        "Broken,not an address,emil,secret,\n")
    assert logins(browser) == sorted([
        f"{host} ann secret1",
        'https://www.example.com bob a,"b" ü',
        "https://www.example.com bella second",
        "https://noname.example  only-password",
    ])
    assert "Added 4 passwords." in text
    assert "1 was already saved" in text
    assert "3 were left out" in text
    assert "secret" not in text
    press(browser, "Keep the file")
    assert file.exists()
    # They are filled in like others.
    browser.js("tyton.navigate(args[0]);", site + "login.html")
    browser.wait_loaded(site + "login.html")
    browser.wait(lambda: browser.in_page("user.value + ' ' + pass.value") == "ann secret1", "the password to be filled in")


def test_the_file_can_be_deleted(browser, tmp_path):
    file, text = import_file(browser, tmp_path, HEADER + "A,https://a.example/,ann,secret1,\n")
    assert "Added 1 password." in text
    assert "anyone who opens it can read" in text
    press(browser, "Delete the file")
    browser.wait(lambda: not file.exists(), "the file to be deleted")
    assert logins(browser) == ["https://a.example ann secret1"]


def test_enter_keeps_the_file(browser, tmp_path):
    file, _ = import_file(browser, tmp_path, HEADER + "A,https://a.example/,ann,secret1,\n")
    time.sleep(1.1)
    browser.key("Return")
    browser.wait_js("!" + DIALOG)
    time.sleep(0.3)
    assert file.exists()


def test_what_tyton_saved_itself_stays(browser, tmp_path):
    content = HEADER + "A,https://a.example/,ann,from-file,\n"
    import_file(browser, tmp_path, content)
    press(browser, "Keep the file")
    browser.js("""
      const [login] = await Services.logins.getAllLogins();
      const changes = Cc["@mozilla.org/hash-property-bag;1"].createInstance(Ci.nsIWritablePropertyBag2);
      changes.setPropertyAsAString("password", "newer");
      await Services.logins.modifyLoginAsync(login, changes);
    """)
    _, text = import_file(browser, tmp_path, content)
    assert "No new passwords." in text
    assert "1 was already saved" in text
    assert logins(browser) == ["https://a.example ann newer"]
    press(browser, "Keep the file")


@pytest.mark.parametrize("content", [
    "just some words\n", "", "name,url,username\nA,https://a.example/,ann\n", b"\xff\xfe\x00\x01 not text",
], ids=["words", "empty", "no passwords", "not text"])
def test_other_files(browser, tmp_path, content):
    file, text = import_file(browser, tmp_path, content)
    assert text.startswith("This file doesn't have passwords in it that TyTon can read.")
    press(browser, "OK")
    assert file.exists()
    assert logins(browser) == []


def test_choosing_nothing(browser):
    choose(browser, None)
    time.sleep(0.5)
    assert not browser.value("!!" + DIALOG)


def test_the_menu_button(browser):
    browser.click("#options")
    pick(browser, "New window")
    browser.wait_js("[...Services.wm.getEnumerator('navigator:browser')].length === 2")


def test_no_errors(browser):
    assert browser.problems() == []
