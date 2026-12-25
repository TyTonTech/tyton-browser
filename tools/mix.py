#!/usr/bin/env python3
"""mix.py [<built> <original Firefox> <target>]: TyTon's own files with Mozilla's compiled engine, for telling
whether something comes from TyTon's window or from the way its engine is built.

<built> is dist/bin of a build of TyTon's, <original Firefox> a folder of the same version, for the same system.
Start the result with: <target>/firefox -app <target>/application.ini
What only a compiled engine of our own can have is imitated by exchanging script files: the parts named in
tyton/config/startup.py and those of tyton/window/components.conf. The ad blocker isn't there.
"""

import collections
import json
import os
import re
import shutil
import subprocess
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.environ.get("ENGINE_SOURCE", "/home/user/mozilla-firefox/firefox")
BUILT, STOCK, MIX = sys.argv[1:] or ["/home/user/work/obj-linux/dist/bin", os.path.join(ROOT, "firefox-linux"), "/home/user/work/engine-mixed"]
PROGRAMS = ["tyton", "certutil", "pingsender", "pk12util", "plugin-container", "rapl", "xpcshell"]
COMPILED = ["firefox", "firefox-bin", "dependentlibs.list", "gfxtest", "glxtest", "vaapitest", "v4l2test"]
LIBRARIES = (".so", ".dll", ".exe")
NO_SHIELD = """export const Shield = {
  listeners: new Set(), isOn: false, start: async () => {}, renew: async () => {},
  worksFor: () => false, isOnFor: () => false, setOn() {}, blockedIn: () => 0,
};
"""


def copy_files():
    shutil.rmtree(MIX, ignore_errors=True)
    shutil.copytree(BUILT, MIX, ignore=lambda folder, names: [
        name for name in names if name.endswith((*LIBRARIES, ".pdb", ".lib", "ArtifactDefinitions.json")) or name.startswith(("gmp-fake", "gtest")) or folder == BUILT and name in PROGRAMS])
    for name in os.listdir(STOCK):
        if name.endswith(LIBRARIES) or name in COMPILED:
            shutil.copy2(os.path.join(STOCK, name), MIX)
    with open(os.path.join(STOCK, "platform.ini")) as theirs, open(os.path.join(MIX, "application.ini")) as ours:
        version, text = re.search(r"Milestone=(.*)", theirs.read())[1], ours.read()
    with open(os.path.join(MIX, "application.ini"), "w") as file:
        file.write(re.sub(r"(M(?:in|ax)Version)=.*", rf"\1={version}", text))
    # Its windows for pop-ups have Firefox's address.
    with open(os.path.join(MIX, "chrome/tyton.manifest"), "a") as manifest:
        manifest.write("content browser tyton/content/\n")
        manifest.write("override chrome://browser/content/browser.xhtml chrome://tyton/content/browser.xhtml\n")
    modules = os.path.join(MIX, "chrome/tyton/modules")
    with open(os.path.join(modules, "Shield.sys.mjs"), "w") as file:
        file.write(NO_SHIELD)
    with open(os.path.join(modules, "App.sys.mjs"), encoding="utf-8") as file:
        text, count = re.subn(r"\n  Shield: \{\n.*?\n  \},", "", file.read(), count=1, flags=re.S)
    assert count == 1
    with open(os.path.join(modules, "App.sys.mjs"), "w", encoding="utf-8") as file:
        file.write(text)


class Anything:
    """Stands for values in a list of parts that don't matter here."""

    def __getattr__(self, _):
        return self

    __getitem__ = __or__ = __call__ = __getattr__


def compiled_parts():
    """Every script part in the engine's list: (names, file address, constructor)."""
    with open(os.path.join(BUILT, "../../config.status.json")) as file:
        substs = collections.defaultdict(str, json.load(file)["substs"])
    files = subprocess.run(["git", "ls-files", "*components.conf"], cwd=SOURCE, capture_output=True, text=True).stdout.split()
    for name in files or [os.path.relpath(os.path.join(folder, "components.conf"), SOURCE).replace("\\", "/")
                          for folder, _, names in os.walk(SOURCE) if "components.conf" in names]:
        if name.startswith("mobile/") or "/test" in name:
            continue
        manifest = dict.fromkeys(["ProcessSelector", "BackgroundTasksSelector"], Anything())
        manifest["buildconfig"] = types.SimpleNamespace(substs=substs)
        manifest["defined"] = lambda name: bool(substs[name])
        try:
            with open(os.path.join(SOURCE, name)) as file:
                exec(file.read(), manifest)
        except Exception as error:
            print("skipped", name, repr(error))
        for part in manifest.get("Classes", []):
            if part.get("esModule") and part.get("contract_ids"):
                yield set(part["contract_ids"]), part["esModule"], part["constructor"]


def path_of(address):
    for start, folder in (
        ("resource://gre/modules/", "modules/"),
        ("resource://devtools/", "chrome/devtools/modules/devtools/"),
        ("moz-src:///", "moz-src/"),
    ):
        if address.startswith(start):
            return os.path.join(MIX, folder, address[len(start):])
    raise ValueError(address)


def imitate(changes):
    parts = list(compiled_parts())
    replaced = dict(changes["REPLACED"])
    replaced["@mozilla.org/embedcomp/prompt-collection;1"] = ("resource://tyton/modules/PromptCollection.sys.mjs", "PromptCollection")
    replaced["@mozilla.org/toolkit/default-clh;1"] = ("resource://tyton/modules/CommandLine.sys.mjs", "CommandLine")
    silent = (changes["ON_REQUEST"] | changes["ABSENT"]) - set(replaced)
    missing = silent | set(replaced)
    written = set()
    addresses = set()
    for names, address, constructor in parts:
        for name in names & set(replaced):
            theirs, export = replaced[name]
            text = f'export {{ {export} as {constructor} }} from "{theirs}";\n'
        if names & silent:
            text = (f"export function {constructor}() {{\n  const nothing = () => {{}};\n"
                    "  return { QueryInterface() { return this; }, observe: nothing, handle: nothing, init: nothing, notify: nothing };\n}\n")
        elif not names & set(replaced):
            continue
        path = path_of(address)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a" if path in written else "w") as file:
            file.write(text)
        written.add(path)
        addresses.add(address)
        missing -= names
    if missing:
        sys.exit(f"not found in the engine: {missing}")
    # Their names still show up in the running browser; the tests look past them.
    with open(os.path.join(MIX, "stand-ins.json"), "w") as file:
        json.dump(sorted(addresses), file, indent=2)


copy_files()
changes = {}
own = ROOT if os.path.isdir(os.path.join(ROOT, "tyton")) else SOURCE
with open(os.path.join(own, "tyton/config/startup.py")) as file:
    exec(file.read(), changes)
imitate(changes)
print("mixed:", MIX)
