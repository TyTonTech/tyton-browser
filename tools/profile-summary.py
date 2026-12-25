#!/usr/bin/env python3
"""profile-summary.py <profile-raw.json> [least]: what each process and thread did per second, from
measure-on-pc.py's part "profile". Leaves out threads under `least` ms of work per second (0.3). Says of a video
how often the drawing looked for a new picture, and how late and how evenly the pictures came."""

import collections
import json
import re
import statistics
import sys

raw = json.load(open(sys.argv[1], encoding="utf-8"))
least = float(sys.argv[2]) if len(sys.argv) > 2 else 0.3


def pictures(thread):
    """The drawing's own notes about a video: when it showed which picture."""
    schema, strings = thread["markers"]["schema"], thread["stringTable"]
    looks, shown = 0, []
    for marker in thread["markers"]["data"]:
        if strings[marker[schema["name"]]] == "UpdateCompositedFrame":
            note = (marker[schema["data"]] or {}).get("name", "")
            note = strings[note] if isinstance(note, int) else note
            looks += 1
            due = re.search(r"relative timestamp (-?[\d.]+)ms", note)
            if due and "no change" not in note:
                shown.append((marker[schema["startTime"]], -float(due[1])))
    if len(shown) > 2:
        gaps = [later[0] - one[0] for one, later in zip(shown, shown[1:])]
        late = [one[1] for one in shown]
        print(f"  {len(shown)} pictures in {looks} looks; late: median {statistics.median(late):.1f} ms, at most {max(late):.1f}; "
              f"from one to the next: median {statistics.median(gaps):.1f} ms, spread {statistics.pstdev(gaps):.1f}, "
              f"{min(gaps):.1f} to {max(gaps):.1f}")


def all_processes(profile):
    yield profile
    for other in profile.get("processes", []):
        yield from all_processes(json.loads(other) if isinstance(other, str) else other)


in_all = 0
for process in all_processes(raw):
    threads = process["threads"]
    if not threads:
        continue
    first, rows = threads[0], []
    for thread in threads:
        schema, strings = thread["markers"]["schema"], thread["stringTable"]
        name, start, end, data = (schema[key] for key in ("name", "startTime", "endTime", "data"))
        counts, work, times = collections.Counter(), 0, []
        for marker in thread["markers"]["data"]:
            facts = marker[data] if len(marker) > data else None
            kind = strings[marker[name]]
            times += [time for time in (marker[start], marker[end]) if time]
            if kind == "Awake":
                work += (facts or {}).get("cpuTime", 0) if marker[end] else 0
                counts[kind] += 1 if marker[end] else 0
            elif not marker[end] or marker[start]:
                if kind == "DOMEvent":
                    kind += " " + (facts or {}).get("eventType", "")
                counts[kind] += 1
        if times:
            rows.append([work, thread["name"], max(times) - min(times), counts])
    took = max((row[2] for row in rows), default=0) / 1000
    if not took:
        continue
    total = sum(row[0] for row in rows)
    in_all += total / took
    print(f"== {first.get('processType')} {first.get('processName') or ''} {first.get('eTLD+1') or ''}: {total / took:.1f} ms of work per second, {took:.1f} s")
    for thread in threads:
        pictures(thread)
    for work, name, _, counts in sorted(rows, key=lambda row: -row[0]):
        if work / took >= least:
            print(f"  {work / took:6.1f} ms  {name}, awake {counts.pop('Awake', 0) / took:.0f} times per second: "
                  + ", ".join(f"{kind} {count / took:.0f}" for kind, count in counts.most_common(9) if count / took >= 1))
print(f"{in_all:.0f} ms of work per second in all processes")
