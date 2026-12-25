"""in-ram.py <process id> [...]: what a process's memory consists of, page by page. Only on Windows, as an administrator.

Counts what the "Memory" column of Task Manager counts: pages that are in the computer's memory now and belong to this
process alone. What Windows has only promised (private bytes, commit) can be several times as much, above all in a process
that draws, where it includes the room on the graphics card. Prints MB:

stacks                those of its threads, by the thread's name or the DLL that it started in
heaps of Windows      what DLLs took with malloc or HeapAlloc: the graphics driver, Direct3D and its compiler
the engine's heap     Firefox's own malloc (pieces of 1 MB)
programs and DLLs     data that they wrote to, by file
others                everything else, the largest pieces by themselves
"""

import collections
import ctypes
import json
import struct
import sys

PAGE = 4096
PRIVATE, MAPPED, IMAGE = 0x20000, 0x40000, 0x1000000
PROTECTIONS = {0x01: "no access", 0x02: "read", 0x04: "write", 0x08: "copy on write", 0x10: "run", 0x20: "run, read", 0x40: "run, write",
               0x80: "run, copy on write"}


class Region(ctypes.Structure):
    _fields_ = [("start", ctypes.c_void_p), ("whole", ctypes.c_void_p), ("first", ctypes.c_uint32), ("partition", ctypes.c_uint16),
                ("size", ctypes.c_size_t), ("state", ctypes.c_uint32), ("protection", ctypes.c_uint32), ("kind", ctypes.c_uint32)]


class Page(ctypes.Structure):
    _fields_ = [("address", ctypes.c_size_t), ("flags", ctypes.c_size_t)]


class Thread(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("used", ctypes.c_uint32), ("id", ctypes.c_uint32), ("process", ctypes.c_uint32),
                ("priority", ctypes.c_int32), ("change", ctypes.c_int32), ("flags", ctypes.c_uint32)]


class Piece:
    """What was reserved at once."""

    def __init__(self, region):
        self.start, self.kind = region.whole, region.kind
        self.protection = region.first
        self.size = self.used = self.in_ram = 0


class Process:
    def __init__(self, pid):
        self.pid = pid
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.ntdll = ctypes.WinDLL("ntdll")
        for name in ("OpenProcess", "OpenThread", "CreateToolhelp32Snapshot"):
            getattr(self.kernel32, name).restype = ctypes.c_void_p
        self.kernel32.VirtualQueryEx.restype = ctypes.c_size_t
        handle = self.kernel32.OpenProcess(0x410, False, pid)  # PROCESS_QUERY_INFORMATION, PROCESS_VM_READ
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        self.handle = ctypes.c_void_p(handle)
        self.pieces = self.find_pieces()

    def find_pieces(self):
        pieces, region, at = {}, Region(), 0
        while self.kernel32.VirtualQueryEx(self.handle, ctypes.c_void_p(at), ctypes.byref(region), ctypes.sizeof(region)):
            if region.state != 0x10000:  # MEM_FREE
                piece = pieces.setdefault(region.whole, None) or Piece(region)
                pieces[region.whole] = piece
                piece.size += region.size
                if region.state == 0x1000:  # MEM_COMMIT
                    piece.used += region.size
                    piece.in_ram += self.pages_in_ram(region.start, region.size) * PAGE
            at = (region.start or 0) + region.size
        return pieces

    def pages_in_ram(self, start, size):
        """How many pages of a piece are in memory, and there for this process alone."""
        count, most = 0, 1 << 16
        for first in range(0, size // PAGE, most):
            pages = (Page * min(most, size // PAGE - first))()
            for number, page in enumerate(pages, first):
                page.address = start + number * PAGE
            if self.kernel32.K32QueryWorkingSetEx(self.handle, pages, ctypes.sizeof(pages)):
                count += sum(1 for page in pages if page.flags & 0x8001 == 1)  # valid, not shared
        return count

    def read(self, address, size):
        content = (ctypes.c_char * size)()
        got = self.kernel32.ReadProcessMemory(self.handle, ctypes.c_void_p(address), content, ctypes.c_size_t(size), None)
        return content.raw if got else None

    def file_of(self, piece):
        name = ctypes.create_unicode_buffer(600)
        self.kernel32.K32GetMappedFileNameW(self.handle, ctypes.c_void_p(piece.start), name, 600)
        return name.value.rsplit("\\", 1)[-1].lower() or "?"

    def piece_at(self, address):
        region = Region()
        if self.kernel32.VirtualQueryEx(self.handle, ctypes.c_void_p(address), ctypes.byref(region), ctypes.sizeof(region)):
            return self.pieces.get(region.whole)

    def threads(self):
        """Each thread's name, or the DLL that it started in, and the piece with its stack."""
        snapshot = ctypes.c_void_p(self.kernel32.CreateToolhelp32Snapshot(4, 0))  # TH32CS_SNAPTHREAD
        thread = Thread(size=ctypes.sizeof(Thread))
        more = self.kernel32.Thread32First(snapshot, ctypes.byref(thread))
        while more:
            if thread.process == self.pid:
                handle = ctypes.c_void_p(self.kernel32.OpenThread(0x40, False, thread.id))  # THREAD_QUERY_INFORMATION
                if handle:
                    yield self.name_of_thread(handle), self.stack_of(handle)
                    self.kernel32.CloseHandle(handle)
            more = self.kernel32.Thread32Next(snapshot, ctypes.byref(thread))
        self.kernel32.CloseHandle(snapshot)

    def name_of_thread(self, handle):
        name = ctypes.c_wchar_p()
        if self.kernel32.GetThreadDescription(handle, ctypes.byref(name)) >= 0 and name.value:
            return name.value.rstrip("0123456789# ")
        start = ctypes.c_size_t()
        self.ntdll.NtQueryInformationThread(handle, 9, ctypes.byref(start), 8, None)  # ThreadQuerySetWin32StartAddress
        piece = self.piece_at(start.value)
        return self.file_of(piece) if piece and piece.kind == IMAGE else "?"

    def stack_of(self, handle):
        basic = (ctypes.c_size_t * 6)()
        self.ntdll.NtQueryInformationThread(handle, 0, basic, ctypes.sizeof(basic), None)  # ThreadBasicInformation
        teb = self.read(basic[1], 24) if basic[1] else None
        return self.piece_at(struct.unpack("<Q", teb[16:24])[0]) if teb else None  # its StackLimit

    def is_windows_heap(self, piece):
        """Every segment of such a heap has the same mark near its start."""
        head = self.read(piece.start, 24)
        return bool(head) and struct.unpack("<I", head[16:20])[0] in (0xFFEEFFEE, 0xDDEEDDEE)

    def account(self, largest=12):
        stacks = collections.defaultdict(lambda: [0, 0.0])
        known = set()
        for name, stack in self.threads():
            stacks[name][0] += 1
            if stack and stack.start not in known:
                known.add(stack.start)
                stacks[name][1] += stack.in_ram / 1e6
        files, heaps, engine, others, mapped = collections.Counter(), [0, 0], [0, 0], [], 0
        for piece in self.pieces.values():
            if piece.start in known:
                continue
            if piece.kind == IMAGE:
                files[self.file_of(piece)] += piece.in_ram / 1e6
            elif piece.kind == MAPPED:
                mapped += piece.in_ram / 1e6
            elif piece.in_ram and self.is_windows_heap(piece):
                heaps = [heaps[0] + piece.in_ram / 1e6, heaps[1] + piece.used / 1e6]
            elif piece.start % (1 << 20) == 0 and piece.size % (1 << 20) == 0 and piece.size <= 16 << 20:
                engine = [engine[0] + piece.in_ram / 1e6, engine[1] + piece.used / 1e6]
            else:
                others.append(piece)
        others.sort(key=lambda piece: -piece.in_ram)
        sizes = collections.defaultdict(lambda: [0, 0.0, 0.0])
        for piece in others:
            size = sizes[1 << max(16, (piece.size - 1).bit_length())]
            size[0] += 1
            size[1] += piece.in_ram / 1e6
            size[2] += piece.used / 1e6
        return {
            "in all": round(sum(piece.in_ram for piece in self.pieces.values()) / 1e6, 1),
            "stacks": {name: f"{count} with {mb:.2f}" for name, (count, mb) in sorted(stacks.items(), key=lambda one: -one[1][1])},
            "stacks in all": f"{sum(count for count, _ in stacks.values())} with {sum(mb for _, mb in stacks.values()):.1f}",
            "heaps of Windows": f"{heaps[0]:.1f} of {heaps[1]:.1f}",
            "the engine's heap": f"{engine[0]:.1f} of {engine[1]:.1f}",
            "programs and DLLs": {"in all": round(sum(files.values()), 1), **{name: round(mb, 1) for name, mb in files.most_common(10) if mb >= 0.2}},
            "mapped files": round(mapped, 1),
            "others": {"in all": round(sum(piece.in_ram for piece in others) / 1e6, 1),
                       "by size": {f"up to {size >> 10} KB": f"{count} with {mb:.1f} of {used:.1f}"
                                   for size, (count, mb, used) in sorted(sizes.items()) if mb >= 0.3},
                       "largest": [f"{piece.in_ram / 1e6:.1f} of {piece.size / 1e6:.1f}, {describe(piece.protection)}" for piece in others[:largest]]},
        }

    def close(self):
        self.kernel32.CloseHandle(self.handle)


def describe(protection):
    extra = [word for bit, word in ((0x100, "guarded"), (0x200, "not cached"), (0x400, "write combined")) if protection & bit]
    return ", ".join([PROTECTIONS.get(protection & 0xFF, hex(protection & 0xFF)), *extra])


def account(pid):
    process = Process(pid)
    try:
        return process.account()
    finally:
        process.close()


if __name__ == "__main__":
    for pid in map(int, sys.argv[1:]):
        print(pid, json.dumps(account(pid), indent=1))
