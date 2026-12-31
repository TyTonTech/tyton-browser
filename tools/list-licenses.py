#!/usr/bin/env python3
"""list-licenses.py: writes vpn/THIRD-PARTY.txt, the licenses of what tyton-vpn.exe is made of. Run it when vpn/Cargo.lock changes."""
import json
import os
import re
import subprocess

VPN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vpn")
found = json.loads(subprocess.run(["cargo", "metadata", "--format-version", "1", "--locked", "--filter-platform", "x86_64-pc-windows-msvc"],
                                  cwd=VPN, capture_output=True, text=True, check=True).stdout)
packages = {package["id"]: package for package in found["packages"]}
uses = {node["id"]: [other["pkg"] for other in node["deps"] if any(kind["kind"] is None for kind in other["dep_kinds"])] for node in found["resolve"]["nodes"]}
root = found["resolve"]["root"]
seen, left = {root}, [root]
while left:
    new = set(uses[left.pop()]) - seen
    seen |= new
    left += new

texts, names = {}, []
for package in sorted((packages[one] for one in seen - {root}), key=lambda package: (package["name"], package["version"])):
    name = f"{package['name']} {package['version']}"
    names.append(f"{name}  ({package['license']})  {package['repository'] or ''}".rstrip())
    folder = os.path.dirname(package["manifest_path"])
    files = [os.path.join(where, file) for where, _, inside in os.walk(folder) for file in inside
             if re.match(r"(?i)(licen[sc]e|copying|copyright|notice|unlicense)", file) and not file.endswith((".rs", ".py"))]
    # Where the choice is ours, the MIT license is the one taken.
    if "MIT" in package["license"] and " AND " not in package["license"]:
        files = [file for file in files if not re.search(r"(?i)apache", os.path.basename(file))]
    for file in sorted(files, key=lambda file: os.path.relpath(file, folder).replace(os.sep, "/")):
        with open(file, encoding="utf-8", errors="replace") as opened:
            text = "\n".join(line.rstrip() for line in opened.read().strip().splitlines())
        texts.setdefault(text, []).append(name)

ARTI = """Copyright (c) The Tor Project, Inc. and the contributors to Arti

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE."""
with open(os.path.join(VPN, "THIRD-PARTY.txt"), "w", encoding="utf-8", newline="\n") as out:
    out.write("tyton-vpn.exe is made of TyTon's own code (GPL-3.0) and of these packages.\n\n" + "\n".join(names) + "\n")
    out.write(f"\n{'=' * 80}\nArti, the Tor Project's packages above, which come without a license file\n\n{ARTI}\n")
    for text, users in texts.items():
        out.write(f"\n{'=' * 80}\n{', '.join(users)}\n\n{text}\n")
