import base64
import contextlib
import functools
import http.server
import os
import threading
import time

import pytest

from driver import Browser

SITE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site")


class Handler(http.server.SimpleHTTPRequestHandler):
    received = 0
    asked = []  # everything that was asked for, as host and path

    def do_GET(self):
        """Files, with %PORT% in pages filled in, /members for those who know the password,
        /kept, which the browser may keep, /moved, which is now index.html, and /nothing, which
        has no page to show."""
        Handler.asked.append(self.headers["Host"].split(":")[0] + self.path)
        if self.path == "/members":
            known = self.headers["Authorization"] == "Basic " + base64.b64encode(b"ann:secret1").decode()
            return self.answer(f"<!doctype html><title>{'members' if known else 'strangers'}</title>", 200 if known else 401)
        if self.path == "/nothing":
            self.send_response(204)
            return self.end_headers()
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/index.html")
            return self.end_headers()
        if self.path == "/kept":
            return self.answer("<!doctype html><title>kept</title>", keep=600)
        path = self.translate_path(self.path)
        if not path.endswith(".html") or not os.path.exists(path):
            return super().do_GET()
        with open(path) as file:
            self.answer(file.read().replace("%PORT%", str(self.server.server_port)))

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        super().end_headers()

    def answer(self, page, status=200, keep=None):
        self.send_response(status)
        if keep:
            self.send_header("Cache-Control", f"max-age={keep}")
        if status == 401:
            self.send_header("WWW-Authenticate", 'Basic realm="Members only"')
        self.send_header("Content-Type", "text/html; charset=utf-8")
        data = page.encode()
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        """Answers a sent form with how many have arrived."""
        Handler.received += 1
        self.rfile.read(int(self.headers["Content-Length"]))
        self.answer(f"<!doctype html><title>received {Handler.received}</title>")

    def log_message(self, *_):
        pass


class Server(http.server.ThreadingHTTPServer):
    connected = []  # when each connection came, in seconds, with its port

    def get_request(self):
        connection, address = super().get_request()
        Server.connected.append((time.time(), address[1]))
        return connection, address


@contextlib.contextmanager
def serve(tls=None):
    """A web server for the pages in `site`. Gives its port."""
    server = Server(("127.0.0.1", 0), functools.partial(Handler, directory=SITE))
    if tls:
        server.socket = tls.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port
    server.shutdown()


@pytest.fixture(scope="session")
def site():
    with serve() as port:
        yield f"http://127.0.0.1:{port}/"


@pytest.fixture
def asked():
    """What pages ask for during a test, as host and path."""
    Handler.asked.clear()
    return Handler.asked


@pytest.fixture(scope="module")
def shared(site):
    """One browser for all tests of a file, since starting it takes a few seconds."""
    with Browser(site + "index.html") as browser:
        browser.wait_loaded(site + "index.html")
        yield browser


@pytest.fixture
def browser(shared, site):
    """The shared browser with one window and one tab, showing page one."""
    yield shared
    if shared.program.poll() is None:
        shared.reset(site + "index.html")


@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_makereport(item):
    """Keeps a picture and the log of what the browser showed when a test failed."""
    report = (yield).get_result()
    if report.when == "call" and report.failed:
        for value in item.funcargs.values():
            if isinstance(value, Browser):
                path = f"/tmp/failed-{item.name}.png"
                try:
                    value.shot(path)
                except Exception:
                    continue
                report.sections.append(("picture", path))
                report.sections.append(("TyTon's errors", "\n".join(value.problems()[-20:])))
