"""The engine's own test connection (Marionette): runs code in TyTon's window and in its pages."""

import json
import socket
import time


class Connection:
    """`program` (a process) and `log_text()` come from whoever starts the browser."""

    number = 0

    def connect(self, port):
        self.socket = socket.create_connection(("127.0.0.1", port), timeout=30)
        self.stream = self.socket.makefile("rb")
        self._read()  # greeting
        self.command("WebDriver:NewSession", {"capabilities": {"alwaysMatch": {"unhandledPromptBehavior": "ignore"}}})
        self.command("Marionette:SetContext", {"value": "chrome"})

    def _read(self):
        length = b""
        while not length.endswith(b":"):
            byte = self.stream.read(1)
            if not byte:
                raise ConnectionError("The browser closed the connection")
            length += byte
        return json.loads(self.stream.read(int(length[:-1])))

    def command(self, name, parameters=None):
        self.number += 1
        data = json.dumps([0, self.number, name, parameters or {}]).encode()
        self.socket.sendall(str(len(data)).encode() + b":" + data)
        while True:
            _, number, error, result = self._read()
            if number == self.number:
                break
        if error:
            raise RuntimeError(f"{name}: {error.get('error')}: {error.get('message')}\n{error.get('stacktrace', '')[:900]}")
        return result.get("value") if isinstance(result, dict) and "value" in result else result

    def js(self, body, *args):
        """Runs code in the newest window's script and returns what it returns (or resolves to)."""
        code = """
          const window = Services.wm.getMostRecentWindow("navigator:browser");
          const { tyton, document } = window;
          return (async (...args) => { %s })(...arguments);
        """ % body
        return self.command("WebDriver:ExecuteScript", {"script": code, "args": list(args), "newSandbox": True, "sandbox": "system", "scriptTimeout": 20000})

    def value(self, expression, *args):
        return self.js("return (%s);" % expression, *args)

    def in_page(self, expression, *, as_engine=False):
        """The value of an expression inside the active tab's page. The engine itself can ask for
        more than a page (`content` is the page's window then)."""
        return self.js(
            """const page = tyton.tabs.active.page;
               return new Promise((resolve, reject) => {
                 const id = "tyton-test:" + Math.random();
                 const listener = ({ data }) => {
                   page.messageManager.removeMessageListener(id, listener);
                   data.error ? reject(new Error(data.error)) : resolve(data.value);
                 };
                 page.messageManager.addMessageListener(id, listener);
                 const code = `(async () => {
                   try {
                     const value = await (${args[1]}
                       ? (${args[1] ? args[0] : "null"})
                       : Cu.evalInSandbox(${JSON.stringify(args[0])}, Cu.Sandbox(content, { sandboxPrototype: content, wantXrays: false })));
                     sendAsyncMessage(${JSON.stringify(id)}, { value: value === undefined ? null : value });
                   } catch (error) {
                     sendAsyncMessage(${JSON.stringify(id)}, { error: String(error) });
                   }
                 })()`;
                 page.messageManager.loadFrameScript("data:text/javascript;charset=utf-8," + encodeURIComponent(code), false);
               });""", expression, as_engine)

    # ---- Waiting ----

    def wait(self, condition, what, seconds=10):
        end = time.time() + seconds
        while True:
            result = condition()
            if result:
                return result
            if self.program.poll() is not None:
                raise RuntimeError(f"The browser stopped (code {self.program.returncode}) while waiting for {what}\n" + self.log_text()[-3000:])
            if time.time() > end:
                raise TimeoutError(f"Waited {seconds} s for {what}")
            time.sleep(0.05)

    def wait_js(self, expression, *args, seconds=5):
        return self.wait(lambda: self.value(expression, *args), expression, seconds)

    def wait_loaded(self, url=None):
        self.wait_js("!tyton.tabs.active.loading && (args[0] === null || tyton.tabs.active.url === args[0])", url, seconds=6)
