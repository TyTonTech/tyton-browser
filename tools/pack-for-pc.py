#!/usr/bin/env python3
"""pack-for-pc.py: puts everything the PC needs for its build into one file in the project's folder.

engine/ has each file of the engine that TyTon changes, whole, tyton/ its own part, and launcher/ and
installer/ what goes around it; engine-version says which of Mozilla's versions the rest is from.
tools/unpack-on-pc.py takes it apart there. The scripts that run on the PC go beside it.
"""
import os
import shutil
import subprocess
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = "/home/user/mozilla-firefox/firefox"
FOR_PC = "/mnt/project-files/tyton-engine/for-pc"
PACKAGE = f"{FOR_PC}/tyton-source.zip"
SCRIPTS = ["tools/unpack-on-pc.py", "tools/build-tyton.ps1", "tools/check-on-pc.py", "tests/connection.py",
           "tools/measure-on-pc.py", "tools/profile-summary.py", "tools/profile-tree.py", "tools/record-profile.py", "tools/record-webgl.html", "tools/kinds.html", "tools/profile-fits.py", "tools/weigh-profile.py", "tools/mix.py", "tools/look-on-pc.py", "tools/features-on-pc.py", "tools/new-window-old-engine.py", "tools/endure-on-pc.py", "tools/in-ram.py", "tools/make-release.ps1", "tools/test-first-start.py", "tools/test-small-update.py", "tools/compare/compare.ps1", "tools/compare/devtools.ps1"]

changed = subprocess.run(["git", "diff", "--name-only"], cwd=SOURCE, capture_output=True, text=True, check=True).stdout.split()
version = subprocess.run(["git", "describe", "--tags", "--exact-match", "--match", "FIREFOX_*_RELEASE", "HEAD"],
                         cwd=SOURCE, capture_output=True, text=True, check=True).stdout.strip()
os.makedirs(FOR_PC, exist_ok=True)
with zipfile.ZipFile("/tmp/tyton-source.zip", "w", zipfile.ZIP_DEFLATED) as package:
    package.writestr("engine-version", version)
    for name in changed:
        package.write(os.path.join(SOURCE, name), f"engine/{name}")
    own = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "tyton", "launcher", "installer"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    for name in filter(None, own):
        if os.path.exists(os.path.join(ROOT, name)):
            package.write(os.path.join(ROOT, name), name)
if os.path.isdir("/tmp/films") and not os.path.isdir(f"{FOR_PC}/films"):  # from tools/make-films.sh
    shutil.copytree("/tmp/films", f"{FOR_PC}/films")
with open("/tmp/tyton-source.zip", "rb") as file, open(PACKAGE, "wb") as copy:
    copy.write(file.read())
for name in SCRIPTS:
    shutil.copyfile(os.path.join(ROOT, name), os.path.join(FOR_PC, os.path.basename(name)))
print(len(changed), "engine files,", os.path.getsize(PACKAGE) // 1024, "KB:", PACKAGE)
