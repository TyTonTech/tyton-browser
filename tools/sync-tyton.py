#!/usr/bin/env python3
"""Puts TyTon's project folder into the engine's source. Unchanged files stay as they are,
so the build doesn't make them again."""
import filecmp
import os
import shutil

SOURCE, TARGET = "/home/user/work/engine/tyton", "/home/user/mozilla-firefox/firefox/tyton"


def sync(source, target):
    os.makedirs(target, exist_ok=True)
    wanted = set(os.listdir(source))
    for name in set(os.listdir(target)) - wanted:
        path = os.path.join(target, name)
        shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
    for name in wanted:
        old, new = os.path.join(target, name), os.path.join(source, name)
        if os.path.isdir(new):
            sync(new, old)
        elif not (os.path.exists(old) and filecmp.cmp(old, new, shallow=False)):
            shutil.copy2(new, old)


sync(SOURCE, TARGET)
