"""Pages that the engine shows in place of a website."""

import json
import ssl
import subprocess

import pytest

from conftest import serve


@pytest.fixture(scope="module")
def nas(tmp_path_factory):
    """A website with a certificate that it made itself, like many devices at home."""
    key, certificate = (tmp_path_factory.mktemp("nas") / name for name in ("key.pem", "certificate.pem"))
    subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=nas.localhost",
                    "-addext", "subjectAltName=DNS:nas.localhost", "-keyout", key, "-out", certificate],
                   check=True, capture_output=True)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(certificate, key)
    with serve(tls) as port:
        yield f"https://nas.localhost:{port}/index.html"


def click(browser, id):
    """Clicks a button on the engine's own error page."""
    button = f"document.querySelector('net-error-card')?.shadowRoot.getElementById({json.dumps(id)})"
    browser.wait(lambda: browser.in_page(f"!!{button}?.getClientRects().length && !{button}.disabled"), id)
    browser.click_at(*browser.in_page(f"""(() => {{
        const button = {button};
        button.scrollIntoView({{ block: "center" }});
        const box = button.getBoundingClientRect();
        return [mozInnerScreenX + box.left + box.width / 2, mozInnerScreenY + box.top + box.height / 2].map(Math.round);
    }})()"""))


def test_a_website_with_a_certificate_of_its_own(browser, nas, site):
    browser.js("tyton.navigate(args[0]);", nas)
    browser.wait_js("tyton.tabs.active.title.includes('Risk')")
    assert browser.value("tyton.tabs.active.url") == nas
    click(browser, "advanced-button")
    click(browser, "exception-button")
    browser.wait_js("tyton.tabs.active.title === 'Page one'")
    # That was enough for this website.
    browser.js("tyton.navigate(args[0]);", site + "two.html")
    browser.wait_loaded(site + "two.html")
    browser.js("tyton.navigate(args[0]);", nas)
    browser.wait_js("tyton.tabs.active.title === 'Page one'")
