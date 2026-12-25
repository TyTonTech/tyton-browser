#!/usr/bin/env python3
"""profile-tree.py <profile-raw.json> <from ms> <to ms> [least ms] [thread ...]: where threads spend a part of a
profile from measure-on-pc.py's parts "startup" and "profile". Times count from the main process's start.

For each thread that works at least `least` ms (5) in that time: its longest notes (markers), and where it is, as a
tree with ms, and in brackets how much of that it works; the rest it waits. A program without debug symbols has no
names for its own functions, so those are left out."""

import collections
import json
import re
import sys

path, begin, end, *more = sys.argv[1:]
begin, end = float(begin), float(end)
least = float(more[0]) if more else 5
chosen = more[1:]
raw = json.load(open(path, encoding="utf-8"))
zero = raw["meta"].get("processStartTime") or raw["meta"]["startTime"]


def all_processes(profile):
    yield profile
    for other in profile.get("processes", []):
        yield from all_processes(json.loads(other) if isinstance(other, str) else other)


def frames_of(thread):
    strings, frames, stacks = thread["stringTable"], thread["frameTable"]["data"], thread["stackTable"]["data"]
    known = {None: ()}
    nameless = re.compile(r"(0x[0-9a-f]+)|.*\[?\+0x[0-9a-f]+\]?|\(root\)")

    def names(stack):
        missing = []
        while stack not in known:
            missing.append(stack)
            stack = stacks[stack][0]
        for one in reversed(missing):
            name = strings[frames[stacks[one][1]][0]]
            above = known[stacks[one][0]]
            known[one] = above if nameless.fullmatch(name) or above[-1:] == (name[:120],) else (*above, name[:120])
        return known[stack] if not missing else known[missing[0]]
    return names


class Node(dict):
    ms = work = 0.0


def show(node, depth, out):
    for name, child in sorted(node.items(), key=lambda one: -one[1].ms):
        if child.ms >= least and depth < 40:
            out.append("    " + "  " * depth + f"{child.ms:.0f} ({child.work:.0f}) {name}")
            show(child, depth + 1, out)


for process in all_processes(raw):
    shift = process["meta"]["startTime"] - zero
    per_ms = {"ns": 1e6, "\u00b5s": 1e3}[process["meta"]["sampleUnits"]["threadCPUDelta"]]
    for thread in process["threads"]:
        if chosen and thread["name"] not in chosen:
            continue
        samples, schema = thread["samples"]["data"], thread["samples"]["schema"]
        names, root = frames_of(thread), Node()
        cpu = schema.get("threadCPUDelta")
        for sample, following in zip(samples, samples[1:]):
            at = sample[schema["time"]] + shift
            if begin <= at < end:
                took = min(following[schema["time"]] - sample[schema["time"]], 20)
                known = cpu is not None and len(following) > cpu and following[cpu] is not None
                work = min(took, following[cpu] / per_ms) if known else took  # since the last look
                node = root
                for name in (None, *names(sample[schema["stack"]])):
                    node = root if name is None else node.setdefault(name, Node())
                    node.ms += took
                    node.work += work
        notes, table = [], thread["markers"]
        schema, strings = table["schema"], thread["stringTable"]
        for note in table["data"]:
            start, stop = note[schema["startTime"]], note[schema["endTime"]]
            if start and stop and least <= stop - start <= end - begin and start + shift < end and stop + shift > begin:
                facts = dict(note[schema["data"]] or {}) if len(note) > schema["data"] else {}
                text = " ".join(str(value)[:90] for key, value in facts.items() if key not in ("type", "stack", "cpuTime", "innerWindowID"))
                notes.append((start + shift, stop - start, f"{strings[note[schema['name']]]} {text}"))
        if root.work < least and not (chosen and notes):
            continue
        print(f"== {thread.get('processType')} {thread.get('processName') or ''} / {thread['name']}: {root.work:.0f} ms of work")
        for start, took, text in sorted(notes, key=lambda one: -one[1])[:25]:
            if not text.startswith("Awake"):
                print(f"  at {start:.0f}: {took:.0f} ms {text}")
        lines = []
        show(root, 0, lines)
        print("\n".join(lines))
