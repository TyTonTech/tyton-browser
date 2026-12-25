#!/usr/bin/env python3
"""new-engine.py <version> [--take | --show <file>]: moves TyTon to a new version of Firefox's engine, such as 163.0.

Without more it only says what has to be looked at: whether TyTon's changes to the engine (patches/engine.patch) still
fit, what is new in the files of Firefox's that TyTon repeats or stands in for, and the settings that came, went or
changed. --show prints how one file changed. --take brings the source here to the new version, with TyTon's changes on
top; the PC follows with the next package (pack-for-pc.py). After that:
  1. go through what this said, then build here and run all window tests
  2. on the PC: build "trial", look, check-on-pc.py and features-on-pc.py
  3. on the PC: build "record", record-profile.py, profile-fits.py, then build "release" and make-release.ps1
"""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = "/home/user/mozilla-firefox/firefox"
PATCH = f"{ROOT}/patches/engine.patch"

# What Firefox keeps in these files is missing in TyTon unless a part of TyTon does it, and nothing says so.
WATCHED = {
    "browser/app/profile/firefox.js": "window/defaults/preferences/tyton.js",
    "browser/components/DesktopActorRegistry.sys.mjs": "the helpers in pages (window/actors, App)",
    "browser/components/components.conf": "window/components.conf",
    "browser/components/BrowserComponents.manifest": "what starts by itself (App)",
    "browser/components/BrowserGlue.sys.mjs": "the start and the end (App)",
    "browser/modules/ProcessHangMonitor.sys.mjs": "BusyPages",
    "browser/modules/PermissionUI.sys.mjs": "Permissions",
    "browser/actors/WebRTCParent.sys.mjs": "camera, microphone, screen (Devices)",
    "browser/actors/PromptParent.sys.mjs": "Dialogs",
    "browser/base/content/browser-init.js": "BrowserWindow",
    "browser/base/content/browser-fullScreenAndPointerLock.js": "Fullscreen",
    "browser/base/content/nsContextMenu.sys.mjs": "Menus",
    "browser/installer/package-manifest.in": "installer/package-manifest.in",
    "browser/app/moz.build": "app/moz.build",
    "browser/app/nsBrowserApp.cpp": "app",
    "browser/confvars.sh": "confvars.sh",
    "browser/moz.configure": "moz.configure",
    "toolkit/content/widgets/browser-custom-element.mjs": "the pages in the window (Tabs)",
    "toolkit/modules/ActorManagerParent.sys.mjs": "the helpers in pages",
    "toolkit/components/printing/content/printUtils.js": "printing (PageDialogs, PageOpener)",
    "toolkit/actors/AutoCompleteParent.sys.mjs": "suggestions in pages",
    "dom/interfaces/base/nsIBrowser.idl": "the pages in the window",
    "dom/interfaces/base/nsIBrowserDOMWindow.idl": "PageOpener",
    "build/pgo/profileserver.py": "tools/record-profile.py",
    "build/pgo/index.html": "tools/record-profile.py",
    "browser/config/mozconfigs/win64/common-opt": "config/mozconfig-windows-release",
    "security/sandbox/win/src/sandboxbroker/sandboxBroker.cpp": "which files the driver of the graphics card may use",
}


def git(*arguments, check=True, **more):
    done = subprocess.run(["git", *arguments], cwd=SOURCE, capture_output=True, text=True, **more)
    if check and done.returncode:
        sys.exit(f"git {' '.join(arguments)}: {done.stderr.strip()[-600:]}")
    return done.stdout


def tag_of(version):
    return f"FIREFOX_{version.replace('.', '_')}_RELEASE"


def fetch(tag):
    if not git("tag", "--list", tag).strip():
        print("fetching", tag, flush=True)
        git("fetch", "--depth", "1", "--no-tags", "origin", f"refs/tags/{tag}:refs/tags/{tag}")


def settings(commit):
    """{name: value} in firefox.js, whatever the system they are for."""
    text = git("show", f"{commit}:browser/app/profile/firefox.js")
    return dict(re.findall(r'^\s*(?:pref|sticky_pref)\(\s*"([^"]+)",\s*(.*?)\s*\);', text, re.M | re.S))


def changed_lines(old, new, *paths):
    """{path: changed lines}"""
    rows = [line.split("\t") for line in git("diff", "--numstat", old, new, "--", *paths).splitlines()]
    return {path: int(added) + int(removed) for added, removed, path in rows if added != "-"}


def misfits(new):
    """The files in which TyTon's changes and Mozilla's meet. Tried in an index of its own; the source stays as it is."""
    with tempfile.TemporaryDirectory() as folder:
        env = {**os.environ, "GIT_INDEX_FILE": os.path.join(folder, "index")}
        git("read-tree", new, env=env)
        said = subprocess.run(["git", "apply", "--cached", "--3way", "--whitespace=nowarn", PATCH], cwd=SOURCE, env=env,
                              capture_output=True, text=True).stderr
    return sorted(set(re.findall(r"^(?:U |error: )(.*)$", said, re.M)))


def report(old, new):
    ours = re.findall(r"^diff --git a/(\S+)", open(PATCH, encoding="utf-8").read(), re.M)
    both = changed_lines(old, new, *ours)
    print(f"\nTyTon changes {len(ours)} files of the engine, Mozilla {len(both)} of them since {old}:")
    for path, lines in both.items():
        print(f"  {lines:5} lines  {path}")
    found = misfits(new)
    print("TyTon's changes fit everywhere" if not found else "THEY MEET IN:\n  " + "\n  ".join(found))

    print("\nFiles that TyTon repeats or stands in for:")
    for path, lines in changed_lines(old, new, *WATCHED).items():
        print(f"  {lines:5} lines  {path}: {WATCHED[path]}")
    gone = [path for path in WATCHED if git("cat-file", "-t", f"{new}:{path}", check=False).strip() != "blob"]
    if gone:
        print("  NOT THERE ANY MORE:", ", ".join(gone))

    before, after = settings(old), settings(new)
    own = set(re.findall(r'^pref\("([^"]+)"', open(f"{ROOT}/tyton/window/defaults/preferences/tyton.js", encoding="utf-8").read(), re.M))
    print("\nSettings in firefox.js (* = TyTon has it too):")
    for name in sorted({*before, *after}):
        if before.get(name) != after.get(name):
            print(f"  {'*' if name in own else ' '} {name}: {before.get(name, 'new')} -> {after.get(name, 'gone')}"[:200])


def take(new, version):
    if git("diff", "--", ".", ":!tyton") != open(PATCH, encoding="utf-8").read():
        sys.exit("The source has changes that patches/engine.patch doesn't: bring them there first.")
    git("checkout", "--force", "--detach", new)
    done = subprocess.run(["git", "apply", "--3way", "--whitespace=nowarn", PATCH], cwd=SOURCE, capture_output=True, text=True)
    git("reset", "--quiet")  # TyTon's changes stay outside of git's index, as pack-for-pc.py wants them
    print("The source is at", version, "now." if not done.returncode else f"now. TO SETTLE BY HAND:\n{done.stderr.strip()[-3000:]}")


def main():
    version, *more = sys.argv[1:]
    old, new = git("describe", "--tags", "--exact-match", "--match", "FIREFOX_*_RELEASE", "HEAD").strip(), tag_of(version)
    fetch(new)
    if more[:1] == ["--show"]:
        print(git("diff", old, new, "--", more[1]))
    elif more == ["--take"]:
        take(new, version)
    else:
        report(old, new)


if __name__ == "__main__":
    main()
