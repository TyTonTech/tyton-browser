"""profile-fits.py <merged.profdata> <build folder>: whether a recording is for the code of that build.

What the recording says about a function only counts if the build has a function of the same name, and most names of
Rust functions contain a number that changes with the settings of the whole build. If it is another one, the functions
of that part are built as if nobody had recorded anything, and nothing says so.
"""

import os
import re
import sys

NAME = rb"\b([a-z][a-z0-9_]*)\.([0-9a-f]{16})-cgu\.\d+"
recording, build = sys.argv[1:]
with open(recording, "rb") as file:
    recorded = {}
    for part, number in re.findall(NAME, file.read()):
        recorded.setdefault(part.decode(), set()).add(number.decode())
fits, others = [], []
folder = os.path.join(build, "x86_64-pc-windows-msvc", "release", "deps")
for name in sorted(os.listdir(folder)):
    found = re.fullmatch(r"lib([a-z0-9_]+)-[0-9a-f]{16}\.(rlib|a)", name)
    if not found or found[1] not in recorded:
        continue
    with open(os.path.join(folder, name), "rb") as file:
        built = {number.decode() for part, number in re.findall(NAME, file.read()) if part.decode() == found[1]}
    if built:
        (fits if built & recorded[found[1]] else others).append(found[1])
print(f"{len(fits)} Rust parts fit the recording, {len(others)} don't: {' '.join(others[:40])}")
for part in ("style", "geckoservo", "webrender", "selectors", "neqo_transport"):
    print(f"  {part}: {'fits' if part in fits else 'does NOT fit' if part in others else 'not found'}")
