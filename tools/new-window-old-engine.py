"""new-window-old-engine.py <folder with tyton.exe> <tyton-source.zip> <new folder>: a copy of a finished TyTon with
the window's files (tyton/window) from the package, to try a change on the PC before the long build. Not for users."""
import os
import shutil
import sys
import zipfile

old, package, new = sys.argv[1:]
with zipfile.ZipFile(package) as files:
    window = {name.split("tyton/window/", 1)[1]: files.read(name) for name in files.namelist() if name.startswith("tyton/window/")}
shutil.copytree(old, new)
changed = set()
for folder, _, names in os.walk(new):
    for name in filter(lambda one: one == "omni.ja", names):
        path = os.path.join(folder, name)
        with zipfile.ZipFile(path) as before, zipfile.ZipFile(path + ".new", "w", zipfile.ZIP_DEFLATED) as after:
            for entry in before.namelist():
                data = before.read(entry)
                for own, wanted in window.items():
                    if own.startswith(("modules/", "actors/", "chrome/content/")) and own.endswith((".mjs", ".js", ".css", ".xhtml")) and (
                            entry.endswith("/tyton/" + own) or entry.endswith("/tyton/" + own.removeprefix("chrome/"))):
                        if data != wanted:
                            data = wanted
                            changed.add(own)
                after.writestr(entry, data)
        os.replace(path + ".new", path)
print("changed:", *sorted(changed) or ["nothing: the names inside omni.ja don't fit"])
