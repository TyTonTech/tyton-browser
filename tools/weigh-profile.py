"""weigh-profile.py <folder of a recording> [<other folder> <part>=<times> ...]: which functions count as busy?

The compilers take the most trouble with the functions that hold 99 % of all that was counted. A film counts so much in a
few loops that what a website needs for a click can fall out of these. This says for each part of a recording how often
something has to run to be among them, and what counts most. With another folder it also merges the parts into a recording
there, each part counted so many times (0: left out; not named: once), and says the same about the result.
"""

import os
import re
import shutil
import subprocess
import sys

TOOL = os.environ.get("LLVM_PROFDATA") or shutil.which("llvm-profdata") or os.path.expanduser("~/.mozbuild/clang/bin/llvm-profdata.exe")
SHARES = "900000,990000,999000,999900,999999"


def describe(path):
    text = subprocess.run([TOOL, "show", "--detailed-summary", "--detailed-summary-cutoffs=" + SHARES, "--topn=12", path],
                          capture_output=True, text=True, errors="replace").stdout
    print(f"\n{path}")
    for line in text.split("\n"):
        if re.search(r"Total functions|Total count|Total number of blocks|account for|max count|Maximum", line):
            print("  " + line.strip()[:170])


def main():
    folder, *rest = sys.argv[1:]
    parts = {name[:-len(".profdata")]: os.path.join(folder, name) for name in sorted(os.listdir(folder)) if name.endswith(".profdata")}
    for path in parts.values():
        describe(path)
    if rest:
        target, *weights = rest
        times = dict(word.split("=") for word in weights)
        parts.pop("merged", None)
        unknown = set(times) - set(parts)
        if unknown:
            sys.exit(f"There is no part {', '.join(unknown)}")
        os.makedirs(target, exist_ok=True)
        merged = os.path.join(target, "merged.profdata")
        # For --no-function see record-profile.py.
        subprocess.run([TOOL, "merge", r"--no-function=(^|;)\?\?_9", "-o", merged,
                        *(f"-weighted-input={times.get(part, 1)},{path}" for part, path in parts.items() if times.get(part) != "0")], check=True)
        shutil.copyfile(os.path.join(folder, "en-US.log"), os.path.join(target, "en-US.log"))
        describe(merged)


if __name__ == "__main__":
    main()
