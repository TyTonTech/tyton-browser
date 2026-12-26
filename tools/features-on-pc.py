"""features-on-pc.py <program> <folder for results> [part ...]: does what only a real Windows can show?

certificate    websites with broken certificates stay closed, with the engine's page that says so
warning        a website from the lists of harmful ones stays closed, with TyTon's warning
spelling       a misspelled word in a text field gets its red line
printers       Windows' printers, the preview with each of them, and a page as a PDF file. Prints nothing on paper
notification   a website's notification arrives in the corner of the screen, with TyTon's name and icon, and a click
               on it brings up its tab. Uses the mouse for a moment
program        a link that another program opens asks first, and names that program
tabs           a tab changes its place when the mouse drags it, slowly, fast and off the strip. Uses the mouse for
               some seconds; whoever sits at the PC shouldn't touch theirs meanwhile. Only when asked for by name
download       a file goes to the downloads folder (here one of the test's own) and is marked as from the internet
Without any part: all of these but tabs. Writes results.json and pictures into the folder; look at the pictures, they are half
of the check. Starts the program with an empty profile. Needs connection.py and check-on-pc.py beside it.
"""

import ctypes
import http.server
import importlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import traceback
import winreg

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
check = importlib.import_module("check-on-pc")
user32 = ctypes.windll.user32

PAGE = """<!doctype html><meta charset=utf-8><title>TyTon's test page</title><style>body { font: 20px sans-serif }</style>
<h1>TyTon's test page</h1><p>Some words to print, with a picture: <img src=/icon.png width=64 height=64></p>
<textarea id=area rows=4 cols=40></textarea><p><a id=file href=/file.txt download>A file</a></p>"""
PREVIEW = "document.querySelector('.printPreviewBrowser')"


class Website(http.server.BaseHTTPRequestHandler):
    icon = b""

    def do_GET(self):
        kind, body = {"/icon.png": ("image/png", self.icon), "/file.txt": ("text/plain", b"From TyTon's test page\n" * 50)}.get(
            self.path, ("text/html", PAGE.encode()))
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


def website():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Website)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{server.server_port}/"


def powershell(command):
    done = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True)
    return (done.stdout + done.stderr).strip()


class Box(ctypes.Structure):
    _fields_ = [(side, ctypes.c_long) for side in ("left", "top", "right", "bottom")]


def screen(browser, name, box=None):
    """A picture of what is on the screen there, only of the test's own window without `box`. `browser.picture` asks the
    program to draw its window once more, which goes wrong for the preview before printing: it gets another size."""
    if box is None:
        box = Box()
        user32.GetWindowRect(browser.handle, ctypes.byref(box))
        box = [box.left, box.top, box.right, box.bottom]
    left, top, width, height = box[0], box[1], box[2] - box[0], box[3] - box[1]
    path = os.path.join(browser.folder, name + ".png")
    powershell(f"""Add-Type -AssemblyName System.Drawing
      $picture = New-Object System.Drawing.Bitmap {width}, {height}
      [System.Drawing.Graphics]::FromImage($picture).CopyFromScreen({left}, {top}, 0, 0, $picture.Size)
      $picture.Save('{path}')""")


def certificate(browser):
    result = {}
    for name in ("expired", "self-signed", "wrong.host", "untrusted-root"):
        browser.open(f"https://{name}.badssl.com/")
        result[name] = {"shown": browser.value("tyton.tabs.active.page.documentURI.spec.slice(0, 60)"),
                        "text": browser.in_page("""content.document.querySelector("net-error-card")
                          ?.openOrClosedShadowRoot.textContent.replace(/\\s+/g, " ").trim().slice(0, 200)""", as_engine=True)}
        browser.picture(f"certificate-{name}")
    return result


def warning(browser):
    """Asks for a harmful website under its real name, which the test leads to this PC: nothing is asked of the real one."""
    folder = os.path.join(browser.profile, "shield", "other")
    browser.wait(lambda: os.path.exists(os.path.join(folder, "phishing.txt")) and browser.js("""
      return ChromeUtils.importESModule("resource://tyton/modules/Shield.sys.mjs").Shield.isOn;"""), "the lists", 120)
    result = {}
    for name in ("phishing", "urlhaus"):
        with open(os.path.join(folder, name + ".txt"), encoding="utf-8") as file:
            hosts = re.findall(r"^\|\|([a-z0-9.-]+\.[a-z]+)\^\$all$", file.read(), re.M)
        browser.js("Services.prefs.setCharPref('network.dns.localDomains', args[0]);", hosts[0])
        browser.open(f"http://{hosts[0]}/")
        result[name] = {"hosts in the list": len(hosts), "stopped": browser.value("tyton.tabs.active.stopped"),
                        "text": browser.value("document.body.innerText.replace(/\\s+/g, ' ').slice(0, 400)")}
        browser.picture(f"warning-{name}")
    browser.js("Services.prefs.clearUserPref('network.dns.localDomains');")
    return result


def spelling(browser):
    browser.open(browser.site)
    browser.in_page("area.focus()")
    browser.js("tyton.tabs.active.page.focus();")
    marked = """(() => {
      const { editor } = content.document.getElementById("area");
      const { selectionController } = editor;
      const words = selectionController.getSelection(Ci.nsISelectionController.SELECTION_SPELLCHECK);
      return [...Array(words.rangeCount).keys()].map(one => words.getRangeAt(one).toString());
    })()"""
    browser.in_page("""(() => {
      const { editor } = content.document.getElementById("area");
      editor.insertText("These words are rigth, but not all of thier letters. ");
    })()""", as_engine=True)
    try:
        browser.wait(lambda: len(browser.in_page(marked, as_engine=True)) == 2, "two words to be marked", 15)
    except TimeoutError:
        pass
    browser.picture("spelling")
    return {"marked": browser.in_page(marked, as_engine=True)}


def printers(browser):
    result = {"printers": browser.js("""
      const list = Cc["@mozilla.org/gfx/printerlist;1"].getService(Ci.nsIPrinterList);
      const printers = await list.printers;
      return { default: list.systemDefaultPrinterName, all: printers.map(one => one.QueryInterface(Ci.nsIPrinter).name) };""")}
    browser.open(browser.site)
    path = os.path.join(browser.folder, "page.pdf")
    browser.js("""
      const service = Cc["@mozilla.org/gfx/printsettings-service;1"].getService(Ci.nsIPrintSettingsService);
      const settings = service.createNewPrintSettings();
      settings.outputDestination = Ci.nsIPrintSettings.kOutputDestinationFile;
      settings.outputFormat = Ci.nsIPrintSettings.kOutputFormatPDF;
      settings.toFileName = args[0];
      settings.printSilent = true;
      await tyton.tabs.active.page.browsingContext.print(settings);""", path)
    with open(path, "rb") as file:
        data = file.read()
    result["PDF"] = {"bytes": len(data), "starts with": data[:8].decode("latin-1")}
    began = time.time()
    browser.js("window.setTimeout(() => tyton.print());")  # it ends with the preview
    ready = f"{PREVIEW}?.getAttribute('sheet-count') && !{PREVIEW}.parentElement.hasAttribute('rendering')"
    dialog = "document.querySelector('.printSettingsBrowser').contentWindow"
    try:
        browser.wait_js(f"!!({ready})", seconds=20)
        result["preview after"] = round(time.time() - began, 1)
        names = browser.wait_js(f"""(() => {{
          const options = [...{dialog}.document.querySelector("#printer-picker").options].map(one => one.value);
          return options.length && options;
        }})()""", seconds=20)
        for number, name in enumerate(names):
            browser.js(f"""const dialog = {dialog};
                           const picker = dialog.document.querySelector("#printer-picker");
                           picker.value = args[0];
                           picker.dispatchEvent(new dialog.Event("change", {{ bubbles: true }}));""", name)
            time.sleep(2)
            try:
                browser.wait_js(f"!!({ready})", seconds=20)
                result.setdefault("previews", {})[name] = browser.value(f"""({{
                  sheets: {PREVIEW}.getAttribute("sheet-count"),
                  button: {dialog}.document.querySelector("#print-button").disabled ? "off" : "on",
                  error: [...{dialog}.document.querySelectorAll(".error-message")].filter(one => !one.hidden).map(one => one.textContent.trim()).join(" "),
                }})""")
            except TimeoutError as error:
                result.setdefault("previews", {})[name] = str(error)
            screen(browser, f"preview-{number}")
    finally:
        browser.js(f"{dialog}.document.querySelector('#cancel-button')?.click();")
        time.sleep(1)
    result["closed again"] = browser.value(f"!{PREVIEW}")
    return result


def toast_windows():
    """[left, top, right, bottom] of Windows' own small windows for notifications that are in sight."""
    found, name = [], ctypes.create_unicode_buffer(200)
    kind = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def look(handle, _):
        user32.GetClassNameW(ctypes.c_void_p(handle), name, 200)
        if name.value == "Windows.UI.Core.CoreWindow" and user32.IsWindowVisible(ctypes.c_void_p(handle)):
            box, hidden = Box(), ctypes.c_int()
            user32.GetWindowRect(ctypes.c_void_p(handle), ctypes.byref(box))
            ctypes.windll.dwmapi.DwmGetWindowAttribute(ctypes.c_void_p(handle), 14, ctypes.byref(hidden), 4)  # DWMWA_CLOAKED
            if not hidden.value and 200 < box.right - box.left < 700 and box.bottom - box.top < 700:
                found.append([box.left, box.top, box.right, box.bottom])
        return True

    user32.EnumWindows(kind(look), None)
    return found


def notification(browser):
    result = {}
    for name in ("ToastEnabled", "NoToastApplicationNotification"):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\PushNotifications") as key:
                result[f"Windows' setting {name}"] = winreg.QueryValueEx(key, name)[0]
        except OSError:
            result[f"Windows' setting {name}"] = None
    result["Windows' services"] = powershell("Get-Service WpnService, WpnUserService* | ForEach-Object { \"$($_.Name) $($_.Status) $($_.StartType)\" }").splitlines()
    result["TyTon's name is registered"] = powershell(
        "Get-ItemProperty 'HKCU:\\Software\\Classes\\AppUserModelId\\TyTonTech.TyTonBrowser' -ErrorAction SilentlyContinue | Select-Object DisplayName, IconUri | ConvertTo-Json -Compress")
    browser.open(browser.site)
    browser.js("""Services.perms.addFromPrincipal(tyton.tabs.active.page.contentPrincipal, "desktop-notification", Services.perms.ALLOW_ACTION);""")
    before = toast_windows()
    browser.in_page("""void (() => {
      window.told = [];
      window.hello = new Notification("Hello from TyTon", { body: "A website's notification. The test clicks on it.", icon: "/icon.png" });
      for (const name of ["show", "error", "click", "close"]) { hello.addEventListener(name, () => told.push(name)); }
    })()""")
    browser.js("tyton.tabs.open();")
    time.sleep(2.5)
    toasts = [box for box in toast_windows() if box not in before]
    # The engine counts in pixels of 1/96 inch, Windows in the screen's.
    own = browser.value("""[...Services.wm.getEnumerator("alert:alert")].map(one =>
      [one.screenX, one.screenY, one.screenX + one.outerWidth, one.screenY + one.outerHeight].map(side => Math.round(side * one.devicePixelRatio)))""")
    for box in (toasts or own)[:1]:  # nothing else: the rest of the screen is the user's
        screen(browser, "notification", box)
    result.update({"Windows' window": toasts, "the engine's own window": own, "active tab before": browser.value("tyton.tabs.list.indexOf(tyton.tabs.active)")})
    result["events before the click"] = told(browser)
    for left, top, right, bottom in (toasts or own)[:1]:
        class Point(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
        at = Point()
        user32.GetCursorPos(ctypes.byref(at))
        user32.SetCursorPos((left + right) // 2, bottom - (bottom - top) // 3)
        time.sleep(0.3)
        user32.mouse_event(2, 0, 0, 0, 0)
        user32.mouse_event(4, 0, 0, 0, 0)
        time.sleep(0.2)
        user32.SetCursorPos(at.x, at.y)
        time.sleep(2)
    result["active tab after the click"] = browser.value("tyton.tabs.list.indexOf(tyton.tabs.active)")
    result["events"] = told(browser)
    browser.js("for (const tab of tyton.tabs.list.slice(1)) { await tyton.tabs.close(tab); }")
    return result


def tabs(browser):
    """Drags with Windows' real mouse. For each drag: the order before was 01234."""
    class Point(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    def place(number):
        return browser.value("""(() => { const box = document.querySelectorAll(".tab")[args[0]].getBoundingClientRect();
          return [window.mozInnerScreenX + box.left + box.width / 2, window.mozInnerScreenY + box.top + box.height / 2].map(side => Math.round(side * window.devicePixelRatio)); })()""", number)

    def drag(start, end, steps, wait):
        user32.SetCursorPos(*start)
        time.sleep(0.3)
        user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [Point], ctypes.c_void_p
        user32.GetAncestor.argtypes, user32.GetAncestor.restype = [ctypes.c_void_p, ctypes.c_uint], ctypes.c_void_p
        user32.GetCursorPos(ctypes.byref(at_now := Point()))
        below = user32.GetAncestor(user32.WindowFromPoint(at_now), 2)
        if below != browser.handle.value or abs(at_now.x - start[0]) > 2:
            raise RuntimeError("Another window is under the mouse, or somebody moves it: nothing was clicked")
        user32.mouse_event(2, 0, 0, 0, 0)
        time.sleep(wait)
        for step in range(1, steps + 1):
            user32.SetCursorPos(*(round(a + (b - a) * step / steps) for a, b in zip(start, end)))
            time.sleep(0.01)
        time.sleep(0.1)
        user32.mouse_event(4, 0, 0, 0, 0)
        time.sleep(0.5)

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except OSError:
        pass  # it is aware already
    order = "tyton.tabs.list.map(tab => tab.url.split('?')[1] ?? '0').join('')"
    at, result = Point(), {}
    user32.GetCursorPos(ctypes.byref(at))
    try:
        # name: from which tab to which, how far down it goes, in how many steps, how long the button waits
        for name, (start, end, down, steps, wait) in {
            "active tab to the right": (0, 4, 0, 60, 0.1), "other tab to the left": (4, 0, 0, 60, 0.1),
            "after a long press": (3, 0, 0, 60, 1), "at once": (4, 0, 0, 60, 0), "fast": (4, 0, 0, 3, 0),
            "slowly over the page": (4, 0, 150, 60, 0.1), "fast over the page": (0, 4, 150, 4, 0),
        }.items():
            browser.open(browser.site)
            browser.js("""
              const [first] = [tyton.tabs.active];
              for (const tab of [...tyton.tabs.list]) { if (tab !== first) { await tyton.tabs.close(tab, { ask: false }); } }
              for (let one = 1; one < 5; one++) { tyton.tabs.open({ url: args[0] + "?" + one, background: true }); }
              window.seen = [];
              if (!window.watched) {
                window.watched = true;
                for (const type of ["pointerdown", "mousedown", "pointermove", "pointerup", "pointercancel", "lostpointercapture", "dragstart", "blur", "focus"]) {
                  window.addEventListener(type, event => {
                    if (window.seen.at(-1)?.[0] === type) { window.seen.at(-1)[1]++; } else { window.seen.push([type, 1]); }
                  }, true);
                }
              }""", browser.site)
            browser.wait_js("tyton.tabs.list.every(tab => !tab.loading)")
            time.sleep(0.5)
            (x, y), (to, _) = place(start), place(end)
            drag((x, y), (to + (15 if end > start else -15), y + down), steps, wait)
            wanted = list("01234")
            wanted.insert(end, wanted.pop(start))
            got = browser.value(order)
            result[name] = {"works": got == "".join(wanted), "order": got, "events": browser.value("window.seen.map(one => one.join(' ')).join(', ')")}
    finally:
        user32.mouse_event(4, 0, 0, 0, 0)
        user32.SetCursorPos(at.x, at.y)
    browser.js("for (const tab of tyton.tabs.list.slice(1)) { await tyton.tabs.close(tab); }")
    return result


def told(browser):
    """What the notification told the page, which may be in the background."""
    return browser.js("""
      const { page } = tyton.tabs.list[0];
      return new Promise(resolve => {
        page.messageManager.addMessageListener("features:told", function listener({ data }) {
          page.messageManager.removeMessageListener("features:told", listener);
          resolve(data);
        });
        page.messageManager.loadFrameScript("data:,sendAsyncMessage('features:told', [...(content.wrappedJSObject.told ?? [])])", false);
      });""")


def program(browser):
    result = {}
    for address in ("steam://nav/library", "discord://-/channels/@me", "mailto:nobody@example.com"):
        browser.open(browser.site)
        browser.in_page(f"void (location.href = {json.dumps(address)})")
        time.sleep(2)
        name = address.split(":")[0]
        result[name] = browser.value("""[...document.querySelectorAll(".dialogStack.showing .dialogFrame")]
          .map(one => one.contentDocument.documentElement.textContent.replace(/\\s+/g, " ").trim().slice(0, 300)).filter(Boolean)""")
        browser.picture(f"program-{name}")
        # Or the next one's question comes on top of it.
        browser.js("""for (const one of document.querySelectorAll(".dialogStack.showing .dialogFrame")) {
                        one.contentDocument.querySelector("dialog")?.cancelDialog();
                      }""")
        time.sleep(1)
    return result


def download(browser):
    folder = os.path.join(browser.folder, "downloads")
    os.makedirs(folder, exist_ok=True)
    browser.js("""Services.prefs.setIntPref("browser.download.folderList", 2);
                  Services.prefs.setStringPref("browser.download.dir", args[0]);""", folder)
    browser.open(browser.site)
    browser.in_page("document.getElementById('file').click()")
    path = os.path.join(folder, "file.txt")
    browser.wait(lambda: os.path.exists(path) and os.path.getsize(path), "the file", 20)
    time.sleep(1)
    browser.picture("download")
    try:
        with open(path + ":Zone.Identifier", encoding="utf-8") as file:
            mark = file.read()
    except OSError as error:
        mark = str(error)
    return {"bytes": os.path.getsize(path), "Windows' mark": mark}


def main():
    path, folder, *parts = sys.argv[1:]
    ctypes.windll.kernel32.SetThreadExecutionState(0x80000003)  # the screen stays on
    folder = os.path.abspath(folder)
    os.makedirs(folder, exist_ok=True)
    icon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "firefox", "tyton", "branding", "content", "icon128.png")
    if os.path.exists(icon):
        with open(icon, "rb") as file:
            Website.icon = file.read()
    browser = check.Program(os.path.abspath(path), folder, {"layout.spellcheckDefault": 1})
    browser.site, results = website(), {}
    try:
        browser.place(True, small=True)
        for part in parts or ["certificate", "warning", "spelling", "printers", "notification", "program", "download"]:
            try:
                results[part] = globals()[part](browser)
            except Exception as error:
                results[part] = {"failed": str(error)[:1200], "where": traceback.format_exc()[-600:]}
                try:
                    browser.picture(part + "-failed")
                except Exception:
                    pass
            print(part + ":", json.dumps(results[part], ensure_ascii=False), flush=True)
    finally:
        results["closing"] = browser.quit()
        with open(os.path.join(folder, "results.json"), "w", encoding="utf-8") as file:
            json.dump(results, file, indent=1, ensure_ascii=False)
    print("closing:", results["closing"])


if __name__ == "__main__":
    main()
