"""Packages uBlock Origin's scriptlets and stand-in files for the built-in ad blocker.

Reads uBlock Origin's source files as text (nothing from them is run) and writes the
JSON list of resources that the adblock engine loads (tyton/shield/stand-ins.json). Run it
again to pick up newer scriptlets when uBlock Origin updates them:

    git clone --depth 1 https://github.com/gorhill/uBlock.git ubo
    python -I tools/build_ubo_resources.py ubo tyton/shield/stand-ins.json

uBlock Origin is GPLv3; these files come from https://github.com/gorhill/uBlock.
"""

import base64
import json
import re
import sys
from pathlib import Path

# Top-level `function name(` or `class Name` definitions (scriptlet helpers can be classes).
DEFINITION_START = re.compile(
    r"^(?:export\s+)?(?:(?:async\s+)?function\s*\*?\s*([A-Za-z0-9_$]+)\s*\(|class\s+([A-Za-z0-9_$]+)\b)", re.M
)
PARENT_IMPORT = re.compile(r"from\s+'\.\./([A-Za-z0-9_.-]+\.js)'")
REGISTER = re.compile(r"^registerScriptlet\(\s*([A-Za-z0-9_$]+)\s*,\s*\{", re.M)
PUSH = re.compile(r"^builtinScriptlets\.push\(\s*\{", re.M)
STRING = r"'([^'\\]*(?:\\.[^'\\]*)*)'"

MIME_TYPES = {
    ".gif": "image/gif", ".png": "image/png", ".js": "application/javascript",
    ".css": "text/css", ".html": "text/html", ".json": "application/json",
    ".txt": "text/plain", ".xml": "text/xml", ".mp3": "audio/mp3", ".mp4": "video/mp4",
}


def block_end(text, start):
    """uBlock Origin's sources close every top-level block on a line of its own at
    column 0, so a block runs from `start` to the next such line."""
    match = re.compile(r"^\}\)?;?[ \t]*$", re.M).search(text, start)
    if not match:
        raise ValueError(f"no end of block after offset {start}")
    return match.end()


def definitions_in(text):
    found = {}
    for match in DEFINITION_START.finditer(text):
        source = text[match.start():block_end(text, match.start())]
        found[match.group(1) or match.group(2)] = re.sub(r"^export\s+", "", source)
    return found


def details_of(block):
    def strings(key):
        listed = re.search(key + r"\s*:\s*\[([^\]]*)\]", block)
        if listed:
            return [item.strip().strip("'\"") for item in listed.group(1).split(",") if item.strip()]
        single = re.search(key + r"\s*:\s*" + STRING, block)
        return [single.group(1)] if single else []

    name = re.search(r"\bname\s*:\s*" + STRING, block)
    fn = re.search(r"\bfn\s*:\s*([A-Za-z0-9_$]+)", block)
    return {
        "name": name.group(1) if name else None,
        "fn": fn.group(1) if fn else None,
        "aliases": strings(r"\baliases"),
        "dependencies": strings(r"\bdependencies"),
        "trusted": bool(re.search(r"\brequiresTrust\s*:\s*true", block)),
    }


def scriptlets(resources_dir):
    functions, registered, parents = {}, [], set()
    for path in sorted(resources_dir.glob("*.js")):
        text = path.read_text(encoding="utf-8")
        functions.update(definitions_in(text))
        parents.update(PARENT_IMPORT.findall(text))
        for match in REGISTER.finditer(text):
            details = details_of(text[match.end():block_end(text, match.end())])
            details["fn"] = match.group(1)
            registered.append(details)
        for match in PUSH.finditer(text):
            registered.append(details_of(text[match.end():block_end(text, match.end())]))

    # Some helpers are shared with uBlock Origin's main code and live one folder up.
    for name in sorted(parents):
        for found_name, source in definitions_in((resources_dir.parent / name).read_text(encoding="utf-8")).items():
            functions.setdefault(found_name, source)

    # Dependencies may name another scriptlet's function instead of its resource name.
    name_of_function = {entry["fn"]: entry["name"] for entry in registered}
    resources = []
    for entry in registered:
        if not entry["name"] or entry["fn"] not in functions:
            raise ValueError(f"incomplete scriptlet entry: {entry}")
        dependencies = [name_of_function.get(dep, dep) for dep in entry["dependencies"]]
        resource = {
            "name": entry["name"],
            "aliases": entry["aliases"],
            "kind": {"mime": "fn/javascript" if entry["name"].endswith(".fn") else "application/javascript"},
            "content": base64.b64encode(functions[entry["fn"]].encode()).decode(),
            "dependencies": dependencies,
        }
        if entry["trusted"]:
            resource["permission"] = 1
        resources.append(resource)

    known = {resource["name"] for resource in resources}
    for resource in resources:
        missing = [dep for dep in resource["dependencies"] if dep not in known]
        if missing:
            raise ValueError(f"{resource['name']} depends on unknown {missing}")
    return resources


def stand_ins(ubo, taken):
    mapping = (ubo / "src/js/redirect-resources.js").read_text(encoding="utf-8")
    resources = []
    for match in re.finditer(r"\[\s*" + STRING + r"\s*,\s*\{([^}]*)\}\s*\]", mapping):
        name, details = match.group(1), match.group(2)
        path = ubo / "src/web_accessible_resources" / name
        mime = MIME_TYPES.get(Path(name).suffix)
        if name in taken or not path.is_file() or not mime:
            continue
        alias = re.search(r"alias\s*:\s*(\[[^\]]*\]|" + STRING + ")", details)
        aliases = re.findall(STRING, alias.group(1)) if alias else []
        resources.append({
            "name": name,
            "aliases": aliases,
            "kind": {"mime": mime},
            "content": base64.b64encode(path.read_bytes()).decode(),
        })
    return resources


def main():
    if len(sys.argv) != 3:
        sys.exit("usage: python -I build_ubo_resources.py <uBlock checkout> <output.json>")
    ubo, out = Path(sys.argv[1]), Path(sys.argv[2])
    resources = scriptlets(ubo / "src/js/resources")
    resources += stand_ins(ubo, {resource["name"] for resource in resources})
    out.write_text(json.dumps(resources, separators=(",", ":")), encoding="utf-8")
    scripts = sum(1 for r in resources if r["kind"]["mime"] == "application/javascript")
    print(f"wrote {len(resources)} resources ({scripts} scripts) to {out}")


if __name__ == "__main__":
    main()
