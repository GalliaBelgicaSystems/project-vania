#!/usr/bin/env python3
"""Validate build/metroidvania.sfc: LoROM header, checksum, room blobs."""
from __future__ import annotations
import struct
import sys
from pathlib import Path

EXIT_BITS = {"left": 0, "right": 1, "up": 2, "down": 3}


def fail(msg):
    print("FAIL:", msg)
    return False


def main() -> int:
    rom = Path(sys.argv[1]).read_bytes()
    ok = True
    if len(rom) != 65536:
        ok = fail(f"size {len(rom)} != 65536") and ok
    hdr = 0x7FC0  # LoROM header lives in bank $00 (reset vectors fetch there)
    title = rom[hdr:hdr + 21].split(b"\x00")[0].decode("ascii", "replace")
    print("title:", title)
    chk = struct.unpack("<H", rom[hdr + 28:hdr + 30])[0]
    comp = struct.unpack("<H", rom[hdr + 30:hdr + 32])[0]
    if chk ^ comp != 0xFFFF:
        ok = fail(f"checksum pair {chk:04X}/{comp:04X}") and ok
    else:
        print("checksum: %04X OK" % chk)
    reset = struct.unpack("<H", rom[hdr + 0x3C:hdr + 0x3E])[0]
    nmi = struct.unpack("<H", rom[hdr + 0x2A:hdr + 0x2C])[0]
    print("reset=%04X nmi=%04X" % (reset, nmi))
    if not 0x8000 <= reset <= 0xFFFF:
        ok = fail("reset vector out of range") and ok
    if not 0x8000 <= nmi <= 0xFFFF:
        ok = fail("nmi vector out of range") and ok
    # room blobs: 'MV' magic, 1924 bytes each, sane fields
    found = []
    i = rom.find(b"MV")
    while i != -1 and len(found) < 32:
        if i + 1924 <= len(rom) and rom[i + 2] == 1:
            ver, bi, rid = rom[i + 2], rom[i + 3], struct.unpack("<H", rom[i + 4:i + 6])[0]
            mask = rom[i + 6]
            if bi < 4 and rid < 64 and mask < 16:
                found.append((i, rid, bi, mask))
        i = rom.find(b"MV", i + 1)
    print("rooms found:", len(found))
    if len(found) != 16:
        ok = fail(f"expected 16 room blobs, got {len(found)}") and ok
    for off, rid, bi, mask in found:
        tm = struct.unpack("<896H", rom[off + 20:off + 20 + 1792])
        if any((w & 0x3FF) >= 12 or ((w >> 10) & 7) >= 4 for w in tm):
            ok = fail(f"room {rid}: bad tilemap entry") and ok
        # exit mask bits must agree with neighbor slots (-1 = none),
        # and neighbors must be real room ids
        left, right, up, down = struct.unpack("<4h", rom[off + 8:off + 16])
        for bit, name, nb in ((0, "left", left), (1, "right", right),
                              (2, "up", up), (3, "down", down)):
            has_exit = bool(mask & (1 << bit))
            has_nb = nb != -1
            if has_exit != has_nb:
                ok = fail(f"room {rid}: {name} exit bit={has_exit} "
                          f"but neighbor={nb}") and ok
            elif has_nb and not 0 <= nb < 16:
                ok = fail(f"room {rid}: {name} neighbor {nb} out of range") and ok
    if ok:
        print("PASS")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
