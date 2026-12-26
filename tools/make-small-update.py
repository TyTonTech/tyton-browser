#!/usr/bin/env python3
"""make-small-update.py <finished engine folder> <the commit it was built from> <version> <new folder>

A new version without building the engine, if only the window (tyton/window) changed since. Makes in the new folder:
  engine/   the whole version, as make-release.ps1 -Engine takes it. Those who can't use the small update get this one.
  small/    what "tyton-browser.exe --pack-small" makes the signed small update of (launcher/src/small.rs)

The finished engine has to be from a build, not from this script. It refuses if anything else changed that is
compiled into the engine. To go back after a bad update, publish the window's older state as a still newer version.

omni.ja, the archive with the scripts of the engine and of the window, stays as it was built: the list of its files
first, then the files in the order in which a start needs them. The window's new files come after all of the engine's
part, and the list says so. The old ones stay in there unused, so that part is the same in every version with this engine.
"""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Where the window's files are in omni.ja.
PLACES = {
    "tyton/window/modules/": "chrome/tyton/modules/",
    "tyton/window/actors/": "chrome/tyton/actors/",
    "tyton/window/chrome/content/": "chrome/tyton/content/",
    "tyton/window/expected/": "modules/",
    "tyton/window/defaults/preferences/": "defaults/pref/",
}
# Folders in which nothing but the window's files are, so that one that is gone can be told.
OWN = re.compile(r"chrome/tyton/(modules|actors)/|chrome/tyton/content/[^/]+$")
# These say which version it is, and nothing else.
VERSIONS = {"tyton/window/application.ini", "tyton/config/version.txt", "tyton/config/version_display.txt"}
MARK = "; The window is newer than the engine, which is the one of "

ENTRY = struct.Struct("<4s6H3I5H2I")  # of the list
LOCAL = struct.Struct("<4s5H3I2H")  # before each file
END = struct.Struct("<4s4H2IH")
SMALLEST_ZIP = 10


def git(*arguments):
    return subprocess.run(["git", *arguments], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")


def compiled_in(changed):
    """Which of the changed files are part of the engine's program."""
    return [name for name in changed if name.startswith(("tyton/", "patches/")) and name not in VERSIONS
            and not name.startswith(tuple(PLACES))]


def window():
    files = {}
    for folder, place in PLACES.items():
        for name in filter(None, git("ls-files", folder)):
            with open(os.path.join(ROOT, name), "rb") as file:
                files[place + name.removeprefix(folder)] = file.read()
    return files


class Archive:
    def __init__(self, data):
        """The list in front, as Mozilla's build leaves it; its files aren't compressed."""
        self.first_read = data[:4]  # how much of it a start needs, counted in bytes
        self.entries = {}
        at = 4
        while data[at:at + 4] == b"PK\1\2":
            fields = list(ENTRY.unpack_from(data, at))
            name, more, comment = fields[10:13]
            self.entries[data[at + ENTRY.size:at + ENTRY.size + name].decode()] = fields
            if more or comment:
                raise SystemExit("omni.ja isn't built as this script knows it.")
            at += ENTRY.size + name
        if data[at:at + 4] != b"PK\5\6" or not self.entries:
            raise SystemExit("omni.ja isn't built as this script knows it.")
        self.start = at + END.size
        self.engine = data[self.start:-END.size]
        if data[-END.size:-END.size + 4] != b"PK\5\6":
            raise SystemExit("omni.ja isn't built as this script knows it.")

    def with_window(self, files):
        """What comes before and after the engine's part."""
        like = next(iter(self.entries.values()))
        names = [name for name in self.entries if name in files or not OWN.match(name)]
        names += [name for name in files if name not in self.entries]
        size = 4 + sum(ENTRY.size + len(name.encode()) for name in names) + END.size
        tail = bytearray()
        listed = bytearray()
        for name in names:
            encoded = name.encode()
            fields = list(self.entries.get(name, like))
            if name in files:
                data = files[name]
                checksum = zlib.crc32(data)
                fields[4] = 0  # not compressed
                fields[7:11] = checksum, len(data), len(data), len(encoded)
                fields[16] = size + len(self.engine) + len(tail)
                tail += LOCAL.pack(b"PK\3\4", SMALLEST_ZIP, 0, 0, *fields[5:7], checksum, len(data), len(data), len(encoded), 0)
                tail += encoded + data
            else:
                fields[16] += size - self.start
            listed += ENTRY.pack(*fields) + encoded
        end = END.pack(b"PK\5\6", 0, 0, len(names), len(names), len(listed), 4, 0)
        return self.first_read + bytes(listed) + end, bytes(tail) + end


def read(path):
    with open(path, "rb") as file:
        return file.read()


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as file:
        file.write(data)


def make(built, files, version, new):
    about = read(os.path.join(built, "application.ini")).decode()
    if MARK in about:
        raise SystemExit("This engine folder is from a small update. Take the one that was built.")
    old = re.search(r"^Version=(\S+)", about, re.M)[1]
    about = MARK + old + ".\n" + about.replace(f"\nVersion={old}", f"\nVersion={version}", 1)
    archive = Archive(read(os.path.join(built, "omni.ja")))
    front, tail = archive.with_window(files)
    pieces = {"application.ini": {"about": about.encode()}, "omni.ja": {"front": front, "tail": tail}}
    whole = {"application.ini": about.encode(), "omni.ja": front + archive.engine + tail}

    described = {}
    for name in sorted(os.listdir(built)):
        source, target = os.path.join(built, name), os.path.join(new, "engine", name)
        if not os.path.isfile(source):
            raise SystemExit(f"{name} is a folder. The starter only knows files there.")
        if name in whole:
            write(target, whole[name])
        else:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(source, target)
        described[name] = {"sha256": hashlib.sha256(read(target)).hexdigest()}
        if name in whole:
            described[name]["pieces"] = [{"brought": f"pieces/{piece}"} for piece in pieces[name]]
            for piece, data in pieces[name].items():
                write(os.path.join(new, "small", "pieces", piece), data)
    described["omni.ja"]["pieces"].insert(1, {
        "installed": "omni.ja", "begins": archive.engine[:64].hex(), "size": len(archive.engine)})
    write(os.path.join(new, "small", "update.json"), json.dumps({"version": version, "files": described}, indent=1).encode())
    return old


def main():
    built, commit, version, new = sys.argv[1:]
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit("A version looks like 0.5.3.")
    if os.path.exists(new):
        raise SystemExit(f"{new} is there already.")
    if any(git("status", "--porcelain", "--", "tyton", "patches")):
        raise SystemExit("Commit the changes first, so that the release can be told from its commit.")
    changed = list(filter(None, git("diff", "--name-only", commit, "HEAD", "--", "tyton", "patches")))
    if compiled_in(changed):
        raise SystemExit("This needs a build of the engine: " + ", ".join(compiled_in(changed)))
    old = make(built, window(), version, new)
    print(f"{version}, on the engine of {old}. Changed since:", *changed)


if __name__ == "__main__":
    main()
