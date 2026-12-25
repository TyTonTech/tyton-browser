"""test-first-start.py <debug build of the starter> <test installer> <folder> [website]: an old TyTon after its update.

Stands in for GitHub on this computer. The starter is alone in a folder with an old uninstaller, as the update of
TyTon 0.4 leaves it. It has to fetch the installer, show how far it is, and hand over. The installer must be one
with a name and Id of its own. Says what was asked for and what the starter started.
"""
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import sys
import threading
import time

starter, installer, folder, *website = sys.argv[1:]
PROJECT = "/TyTonTech/tyton-browser/releases"
data = open(installer, "rb").read()
asked = []


class Page(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        asked.append(self.path)
        if self.path == "/repos" + PROJECT + "/latest":
            answer = json.dumps({"tag_name": "v0.5.0", "assets": [{
                "name": "TyTon-Browser-Setup.exe", "size": len(data), "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
                "browser_download_url": f"https://github.com{PROJECT}/download/v0.5.0/TyTon-Browser-Setup.exe"}]}).encode()
        elif self.path == PROJECT + "/download/v0.5.0/TyTon-Browser-Setup.exe":
            answer = data
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        for start in range(0, len(answer), len(answer) // 40 + 1):  # takes about four seconds, to see the window
            self.wfile.write(answer[start:start + len(answer) // 40 + 1])
            time.sleep(0.1 if len(answer) > 10**6 else 0)

    def log_message(self, *arguments):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
threading.Thread(target=server.serve_forever, daemon=True).start()
shutil.rmtree(folder, ignore_errors=True)
os.makedirs(folder)
shutil.copy(starter, os.path.join(folder, "tyton-browser.exe"))
open(os.path.join(folder, "unins000.exe"), "w").close()
began = time.time()
code = subprocess.run([os.path.join(folder, "tyton-browser.exe"), *website],
                      env={**os.environ, "TYTON_TEST_SERVER": f"http://127.0.0.1:{server.server_port}"}).returncode
print("asked for:", asked)
print("the starter ended with", code, "after", round(time.time() - began, 1), "s")
