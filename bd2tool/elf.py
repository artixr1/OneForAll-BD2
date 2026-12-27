"""Minimal 64-bit little-endian ELF reader for libil2cpp.so RVA/byte operations."""
from __future__ import annotations

import struct

PT_LOAD = 1
PF_X = 0x1


class ElfError(Exception):
    pass


class Elf:
    def __init__(self, path: str):
        self.path = path
        with open(path, "rb") as f:
            self.data = f.read()
        if len(self.data) < 64 or self.data[:4] != b"\x7fELF":
            raise ElfError(f"not an ELF file: {path}")
        if self.data[4] != 2 or self.data[5] != 1:
            raise ElfError("only ELF64 little-endian is supported")
        e_phoff = struct.unpack_from("<Q", self.data, 0x20)[0]
        e_phentsize = struct.unpack_from("<H", self.data, 0x36)[0]
        e_phnum = struct.unpack_from("<H", self.data, 0x38)[0]
        self.segments: list[dict] = []
        self._exec_segments: list[dict] = []
        for i in range(e_phnum):
            o = e_phoff + i * e_phentsize
            if o + 56 > len(self.data):
                break
            p_type, p_flags = struct.unpack_from("<II", self.data, o)
            p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = struct.unpack_from("<QQQQQQ", self.data, o + 8)
            if p_type != PT_LOAD or p_filesz == 0:
                continue
            seg = {
                "offset": p_offset,
                "vaddr": p_vaddr,
                "filesz": p_filesz,
                "memsz": p_memsz,
                "flags": p_flags,
            }
            self.segments.append(seg)
            if p_flags & PF_X:
                self._exec_segments.append(seg)
        if not self.segments:
            raise ElfError("no PT_LOAD segments found")

    # -- address translation ------------------------------------------------
    def vaddr_to_offset(self, vaddr: int) -> int | None:
        for seg in self.segments:
            if seg["vaddr"] <= vaddr < seg["vaddr"] + seg["filesz"]:
                return seg["offset"] + (vaddr - seg["vaddr"])
        return None

    def is_mapped(self, vaddr: int, n: int = 1) -> bool:
        for seg in self.segments:
            if seg["vaddr"] <= vaddr and vaddr + n <= seg["vaddr"] + seg["filesz"]:
                return True
        return False

    def read(self, vaddr: int, n: int) -> bytes:
        off = self.vaddr_to_offset(vaddr)
        if off is None or off + n > len(self.data):
            raise ElfError(f"vaddr 0x{vaddr:x} (+{n}) not mapped")
        return self.data[off:off + n]

    def read_hex(self, vaddr: int, n: int) -> str:
        try:
            return self.read(vaddr, n).hex()
        except ElfError:
            return ""

    def read_hex_at(self, vaddr: int, hex_bytes_len: int) -> str:
        return self.read_hex(vaddr, hex_bytes_len // 2)

    # -- searches -----------------------------------------------------------
    def find_in_exec(self, pattern: bytes, limit: int = 64) -> list[int]:
        """Return RVAs where pattern occurs in executable PT_LOAD segments."""
        hits: list[int] = []
        for seg in self._exec_segments:
            start = seg["offset"]
            blob = self.data[start:start + seg["filesz"]]
            pos = 0
            while len(hits) < limit:
                idx = blob.find(pattern, pos)
                if idx < 0:
                    break
                hits.append(seg["vaddr"] + idx)
                pos = idx + 1
        return hits

    def find_all_segments(self, pattern: bytes, limit: int = 64) -> list[int]:
        hits: list[int] = []
        for seg in self.segments:
            start = seg["offset"]
            blob = self.data[start:start + seg["filesz"]]
            pos = 0
            while len(hits) < limit:
                idx = blob.find(pattern, pos)
                if idx < 0:
                    break
                hits.append(seg["vaddr"] + idx)
                pos = idx + 1
        return hits

    def exec_segments(self) -> list[tuple[int, bytes]]:
        return [(seg["vaddr"], self.data[seg["offset"]:seg["offset"] + seg["filesz"]]) for seg in self._exec_segments]
