"""unpack-on-pc.py <tyton-source.zip> <engine source>: brings the source on the PC to the state
in the file. What is the same already stays untouched, so the build doesn't make it again. launcher
and installer go beside the engine source. A package for another version of Mozilla's gets that one first."""
import os
import shutil
import subprocess
import sys
import zipfile

package, source = sys.argv[1:]
wrote = []


def put(name, data, is_text, base=source):
    path = os.path.join(base, *name.split("/"))
    old = None
    if os.path.exists(path):
        with open(path, "rb") as file:
            old = file.read()
        if is_text and b"\r\n" in old:
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")  # as git has it on this PC
    if old != data:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as file:
            file.write(data)
        wrote.append(name)


def git(*arguments):
    return subprocess.run(["git", *arguments], cwd=source, capture_output=True, text=True, check=True).stdout


with zipfile.ZipFile(package) as files:
    wanted = {info.filename: files.read(info) for info in files.infolist()}
engine = {name[len("engine/"):]: data for name, data in wanted.items() if name.startswith("engine/")}
own = {name: data for name, data in wanted.items() if name.startswith("tyton/")}
beside = {name: data for name, data in wanted.items() if name.startswith(("launcher/", "installer/"))}

version = wanted["engine-version"].decode()
if version not in git("tag", "--points-at", "HEAD").split():
    git("fetch", "--depth", "1", "--no-tags", "origin", f"refs/tags/{version}:refs/tags/{version}")
    git("checkout", "--force", "--detach", version)
    wrote.append(f"the engine is {version} now")
for name in git("diff", "--name-only").split():
    if name not in engine:
        git("checkout", "--", name)
        wrote.append(f"{name} (back to the original)")
for name, data in engine.items():
    put(name, data, True)
for name, data in own.items():
    put(name, data, False)
for name, data in beside.items():
    put(name, data, False, os.path.dirname(os.path.abspath(source)))
for folder, folders, files in os.walk(os.path.join(source, "tyton"), topdown=False):
    for name in files:
        path = os.path.join(folder, name)
        if os.path.relpath(path, source).replace("\\", "/") not in own:
            os.remove(path)
            wrote.append(f"{os.path.relpath(path, source)} (deleted)")
    if not os.listdir(folder):
        os.rmdir(folder)
print(len(wrote), "files changed")
print("\n".join(wrote[:60]))
