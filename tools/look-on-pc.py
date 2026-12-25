"""look-on-pc.py <folder for results> <part> <program> [more]: looks at a browser from outside, on Windows.

play <program> [address] [seconds ...]   a normal window, as a user would have it: opens the address and says
                                         after so many seconds whether the picture still moves, and what it needs
memory <program> [address]               what the private memory of each process is made of
Nothing here controls the browser, so websites meet the same browser as with a user. It gets a throwaway
profile in the folder, plays without sound, and is closed again. Results: <folder>/<part>.json and pictures.
"""

import ctypes
import ctypes.wintypes as win
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib

YOUTUBE = "https://www.youtube.com/watch?v=aqz-KE-bpKQ"
PREFS = {
    "media.volume_scale": "0.0",
    "media.autoplay.default": 0,
    "media.autoplay.blocking_policy": 0,
    "browser.shell.checkDefaultBrowser": False,
}

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")
psapi = ctypes.WinDLL("psapi", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")
for function in (user32.GetDC, gdi32.CreateCompatibleDC, gdi32.CreateCompatibleBitmap, gdi32.SelectObject, kernel32.OpenProcess,
                 kernel32.OpenThread, kernel32.CreateToolhelp32Snapshot):
    function.restype = ctypes.c_void_p


# ---- the window ----

def windows(pid):
    """The visible big windows of a process."""
    found = []

    @ctypes.WINFUNCTYPE(win.BOOL, ctypes.c_void_p, ctypes.c_void_p)
    def look(handle, _):
        owner, box = win.DWORD(), win.RECT()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(handle), ctypes.byref(owner))
        user32.GetWindowRect(ctypes.c_void_p(handle), ctypes.byref(box))
        if owner.value == pid and user32.IsWindowVisible(ctypes.c_void_p(handle)) and box.right - box.left > 300:
            found.append(handle)
        return True

    user32.EnumWindows(look, None)
    return found


def picture(box):
    """The pixels of a part of the screen, as rows of BGRA."""
    left, top, width, height = box
    screen = ctypes.c_void_p(user32.GetDC(None))
    memory = ctypes.c_void_p(gdi32.CreateCompatibleDC(screen))
    bitmap = ctypes.c_void_p(gdi32.CreateCompatibleBitmap(screen, width, height))
    gdi32.SelectObject(memory, bitmap)
    gdi32.BitBlt(memory, 0, 0, width, height, screen, left, top, 0x00CC0020)
    header = ctypes.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0))
    pixels = ctypes.create_string_buffer(width * height * 4)
    gdi32.GetDIBits(memory, bitmap, 0, height, pixels, header, 0)
    gdi32.DeleteObject(bitmap)
    gdi32.DeleteDC(memory)
    user32.ReleaseDC(None, screen)
    return pixels.raw


def save(pixels, width, height, path):
    """As a PNG file, at half the size."""
    rows = []
    for y in range(0, height - 1, 2):
        row = pixels[y * width * 4:(y + 1) * width * 4]
        small = bytearray((width // 2) * 3)
        small[0::3], small[1::3], small[2::3] = (row[2::8][:width // 2], row[1::8][:width // 2], row[0::8][:width // 2])
        rows.append(b"\0" + bytes(small))

    def part(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    with open(path, "wb") as file:
        file.write(b"\x89PNG\r\n\x1a\n" + part(b"IHDR", struct.pack(">IIBBBBB", width // 2, len(rows), 8, 2, 0, 0, 0))
                   + part(b"IDAT", zlib.compress(b"".join(rows), 6)) + part(b"IEND", b""))


def differing(one, other):
    """How much of two pictures differs, in percent, looking at every 50th pixel."""
    points = range(0, len(one), 200)
    return round(100 * sum(one[at:at + 3] != other[at:at + 3] for at in points) / len(points), 1)


# ---- processes ----

class Entry(ctypes.Structure):
    _fields_ = [("size", win.DWORD), ("usage", win.DWORD), ("pid", win.DWORD), ("heap", ctypes.c_void_p), ("module", win.DWORD),
                ("threads", win.DWORD), ("parent", win.DWORD), ("priority", win.LONG), ("flags", win.DWORD), ("name", ctypes.c_wchar * 260)]


class ThreadEntry(ctypes.Structure):
    _fields_ = [("size", win.DWORD), ("usage", win.DWORD), ("thread", win.DWORD), ("pid", win.DWORD), ("base", win.LONG),
                ("delta", win.LONG), ("flags", win.DWORD)]


def every(kind, entry, first, following):
    snapshot = ctypes.c_void_p(kernel32.CreateToolhelp32Snapshot(kind, 0))
    one = entry()
    one.size = ctypes.sizeof(entry)
    more = first(snapshot, ctypes.byref(one))
    while more:
        yield one
        more = following(snapshot, ctypes.byref(one))
    kernel32.CloseHandle(snapshot)


def family(pid):
    """A process and everything it started, with the processes' names for themselves."""
    parents = {one.pid: one.parent for one in every(2, Entry, kernel32.Process32FirstW, kernel32.Process32NextW)}
    found = [pid]
    for one in found:
        found += [child for child, parent in parents.items() if parent == one and child not in found]
    lines = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-CimInstance Win32_Process | ForEach-Object { \"$($_.ProcessId) $($_.CommandLine)\" }"],
                           capture_output=True, text=True).stdout.splitlines()
    commands = dict(line.split(" ", 1) for line in lines if " " in line)
    names = {}
    for one in found:
        command = commands.get(str(one), "")
        names[one] = command.split()[-1] if "-contentproc" in command else "main"
    return names


def started(program):
    """A process of the same name that the program started: the engine's program may leave all work to it."""
    path = os.path.basename(program.args[0]).lower()
    return next((one.pid for one in every(2, Entry, kernel32.Process32FirstW, kernel32.Process32NextW)
                 if one.parent == program.pid and one.name.lower() == path), program.pid)


def priority(pid):
    """How much of the processor Windows gives a process."""
    process, throttling = ctypes.c_void_p(kernel32.OpenProcess(0x1000, False, pid)), (win.ULONG * 3)(1, 0, 0)
    kind = kernel32.GetPriorityClass(process)
    kernel32.GetProcessInformation(process, 4, throttling, 12)
    kernel32.CloseHandle(process)
    names = {0x20: "normal", 0x40: "idle", 0x80: "high", 0x4000: "below normal", 0x8000: "above normal"}
    return names.get(kind, hex(kind)) + (", saving power" if throttling[1] & 1 and throttling[2] & 1 else "")


def used():
    """Private memory in use and memory on the graphics card of every process, in MB."""
    command = """Get-CimInstance Win32_PerfRawData_PerfProc_Process | ForEach-Object { "m $($_.IDProcess) $($_.WorkingSetPrivate)" };
      (Get-Counter '\\GPU Process Memory(*)\\Dedicated Usage' -ErrorAction SilentlyContinue).CounterSamples | ForEach-Object {
        if ($_.InstanceName -match '^pid_(\\d+)_') { "g $($Matches[1]) $($_.CookedValue)" } }"""
    lines = subprocess.run(["powershell", "-NoProfile", "-Command", command], capture_output=True, text=True).stdout.splitlines()
    own, card = {}, {}
    for line in lines:
        what, pid, amount = line.split()
        table = own if what == "m" else card
        table[int(pid)] = table.get(int(pid), 0) + float(amount) / 1e6
    return own, card


class Region(ctypes.Structure):
    _fields_ = [("base", ctypes.c_uint64), ("allocation", ctypes.c_uint64), ("allowed", win.DWORD), ("partition", win.DWORD),
                ("size", ctypes.c_uint64), ("state", win.DWORD), ("protection", win.DWORD), ("type", win.DWORD), ("_", win.DWORD)]


class Page(ctypes.Structure):
    _fields_ = [("address", ctypes.c_uint64), ("flags", ctypes.c_uint64)]


def parts(pid):
    """The private memory in use of a process, by what it belongs to. {what: [MB, places]}"""
    process = ctypes.c_void_p(kernel32.OpenProcess(0x0400 | 0x0010, False, pid))
    if not process:
        return {"no access": [0, 0]}
    stacks, starts = {}, {}
    for one in every(4, ThreadEntry, kernel32.Thread32First, kernel32.Thread32Next):
        if one.pid != pid:
            continue
        thread = ctypes.c_void_p(kernel32.OpenThread(0x0040, False, one.thread))
        info, start, done = ctypes.create_string_buffer(48), ctypes.c_uint64(), ctypes.c_size_t()
        if ntdll.NtQueryInformationThread(thread, 0, info, 48, None) == 0:
            frame = ctypes.create_string_buffer(24)
            teb = struct.unpack_from("<Q", info, 8)[0]
            if kernel32.ReadProcessMemory(process, ctypes.c_void_p(teb), frame, 24, ctypes.byref(done)):
                stacks[one.thread] = struct.unpack_from("<QQ", frame, 8)  # its top and its bottom
        if ntdll.NtQueryInformationThread(thread, 9, ctypes.byref(start), 8, None) == 0:
            starts[one.thread] = start.value
        kernel32.CloseHandle(thread)
    result, threads, region, address = {}, {}, Region(), 0
    reserved = set()  # where the memory set aside for each stack begins
    for top, _ in stacks.values():
        if kernel32.VirtualQueryEx(process, ctypes.c_void_p(top - 1), ctypes.byref(region), ctypes.sizeof(region)):
            reserved.add(region.allocation)

    def name(base):
        path = ctypes.create_unicode_buffer(600)
        psapi.GetMappedFileNameW(process, ctypes.c_void_p(base), path, 600)
        return path.value.split("\\")[-1].lower() or "?"

    names = {}
    while kernel32.VirtualQueryEx(process, ctypes.c_void_p(address), ctypes.byref(region), ctypes.sizeof(region)):
        address = region.base + region.size
        if region.type == 0x1000000 and region.allocation not in names:
            names[region.allocation] = [name(region.base), region.allocation, address]
        elif region.type == 0x1000000:
            names[region.allocation][2] = address
        if region.state != 0x1000 or region.type == 0x40000:
            continue
        count = region.size // 4096
        pages = (Page * count)(*((region.base + at * 4096, 0) for at in range(count)))
        psapi.QueryWorkingSetEx(process, pages, ctypes.sizeof(pages))
        private = sum(1 for page in pages if page.flags & 1 and not page.flags >> 15 & 1) * 4096 / 1e6
        if region.type == 0x1000000:
            what = "file " + names[region.allocation][0]
        elif region.allocation in reserved:
            what = "stacks"
        else:
            size = region.size
            what = "blocks of " + next((text for limit, text in ((65536, "up to 64 KB"), (1 << 20, "up to 1 MB"), (4 << 20, "up to 4 MB"),
                                                                (16 << 20, "up to 16 MB")) if size <= limit), "more than 16 MB")
            what += {0x40: ", code", 0x20: ", code", 0x10: ", code"}.get(region.protection & 0xFF, "") + (", shared with the card" if region.protection & 0x600 else "")
        entry = result.setdefault(what, [0, 0])
        entry[0] += private
        entry[1] += 1
    for start in starts.values():
        owner = next((label for label, begin, end in names.values() if begin <= start < end), "?")
        threads[owner] = threads.get(owner, 0) + 1
    kernel32.CloseHandle(process)
    result = {what: [round(amount, 1), places] for what, (amount, places) in sorted(result.items(), key=lambda one: -one[1][0]) if amount >= 0.2}
    result["threads"] = dict(sorted(threads.items(), key=lambda one: -one[1]))
    return result


# ---- the browser ----

class Browser:
    """A normal window with an address, in front of the others."""

    def __init__(self, program, folder, address):
        self.profile = tempfile.mkdtemp(prefix="profile-", dir=folder)
        with open(os.path.join(self.profile, "user.js"), "w") as file:
            for name, value in PREFS.items():
                file.write(f"user_pref({json.dumps(name)}, {json.dumps(value)});\n")
        self.program = subprocess.Popen([program, "--no-remote", "--profile", self.profile, address])
        self.pid, end = self.program.pid, time.time() + 30
        while not windows(self.pid):
            if time.time() > end:
                self.close()
                raise TimeoutError("no window after 30 s")
            time.sleep(0.2)
            self.pid = next((pid for pid in (self.program.pid, started(self.program)) if windows(pid)), self.program.pid)
        time.sleep(1)
        self.window = ctypes.c_void_p(windows(self.pid)[0])
        user32.SetWindowPos(self.window, ctypes.c_void_p(-1), 0, 0, 1920, 1080, 0x40)

    def box(self):
        box = win.RECT()
        user32.GetWindowRect(self.window, ctypes.byref(box))
        return box.left, box.top, box.right - box.left, box.bottom - box.top

    def close(self):
        """The way a user closes it. Only this program, by its own process."""
        process = ctypes.c_void_p(kernel32.OpenProcess(0x00100000, False, self.pid))
        for handle in windows(self.pid):
            user32.PostMessageW(ctypes.c_void_p(handle), 0x0010, 0, 0)
        if process.value and kernel32.WaitForSingleObject(process, 20000):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.pid)], capture_output=True)
        kernel32.CloseHandle(process)
        time.sleep(1)
        shutil.rmtree(self.profile, ignore_errors=True)


def play(folder, program, *more):
    address = next((one for one in more if one.startswith("http")), YOUTUBE)
    moments = [int(one) for one in more if one.isdigit()] or [20, 50, 70, 90, 120, 180, 240]
    browser, began, result = Browser(program, folder, address), time.time(), {}
    try:
        for moment in moments:
            time.sleep(max(0, began + moment - time.time()))
            left, top, width, height = box = browser.box()
            first = picture(box)
            time.sleep(1)
            second = picture(box)
            save(second, width, height, os.path.join(folder, f"play-{moment}.png"))
            own, card = used()
            names = family(browser.pid)
            rows = sorted(((names[pid], round(own.get(pid, 0)), round(card.get(pid, 0))) for pid in names), key=lambda row: -row[1])
            result[moment] = {"moved": differing(first, second), "processes": rows}
            print(f"after {moment} s: {result[moment]['moved']} % of the window changed within a second; "
                  f"{sum(row[1] for row in rows)} MB, card {sum(row[2] for row in rows)} MB: "
                  + ", ".join(f"{kind} {mine}/{cards}" for kind, mine, cards in rows), flush=True)
    finally:
        browser.close()
    return result


def memory(folder, program, address="https://en.wikipedia.org/wiki/Web_browser"):
    browser, result = Browser(program, folder, address), {}
    try:
        time.sleep(20)
        own, card = used()
        for pid, kind in family(browser.pid).items():
            result[f"{kind} {pid}"] = {"in all": [round(own.get(pid, 0), 1), round(card.get(pid, 0), 1)], "priority": priority(pid), **parts(pid)}
            print(f"{kind} {pid}: {json.dumps(result[f'{kind} {pid}'])}", flush=True)
    finally:
        browser.close()
    return result


def main():
    folder, part, program, *more = sys.argv[1:]
    folder = os.path.abspath(folder)
    os.makedirs(folder, exist_ok=True)
    user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    kernel32.SetThreadExecutionState(0x80000003)  # the screen stays on, or nothing gets drawn
    result = {"play": play, "memory": memory}[part](folder, os.path.abspath(program), *more)
    with open(os.path.join(folder, part + ".json"), "w", encoding="utf-8") as file:
        json.dump(result, file, indent=1)


if __name__ == "__main__":
    main()
