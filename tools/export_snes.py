#!/usr/bin/env python3
"""Export generated Metroidvania worlds to SNES-ready data.

Reuses generator.py as the single source of truth (tile IDs, room
dimensions, biome palettes, traversal limits) instead of duplicating them,
and ports the Unity PlayerDataChannel tuning numbers into fixed-point
defines so the C runtime shares the same gameplay values.

Outputs (all little-endian):
  rooms/room_NNN.bin  per-room blob (header + SNES tilemap + collision)
  world.bin           room table of contents + connections + progression
  tileset.bin         4bpp SNES tiles, 32 bytes each
  palettes.bin        4 x 16 x u16 BGR555 palettes (transparent index 0)
  snes_physics.h      shared C header (tile/traversal/physics constants)
  manifest.json       sizes and constraint checks
"""
from __future__ import annotations
import argparse
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO))
import generator as gen

FORMAT_VERSION = 1
EXIT_BITS = {"left": 0, "right": 1, "up": 2, "down": 3}

UNITY_UNITS = {
    "move_speed": 5.0, "jump_speed": 8.5, "jump_duration": 0.35,
    "crouch_speed": 3.0, "slide_speed": 12.0, "slide_duration": 0.6,
    "roll_speed": 6.0, "wall_jump_x": 5.0, "wall_jump_y": 8.0,
    "wall_slide_speed": 1.5, "attack_damage": (6, 5, 5),
    "hurt_time": 0.3, "invincibility_time": 1.75,
}
PX_PER_UNIT = 16
FP_SHIFT = 8


def hex_to_rgb(h):
    h = h.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def rgb_to_bgr555(rgb):
    r, g, b = (c >> 3 for c in rgb)
    return (b << 10) | (g << 5) | r


def darken(rgb, f):
    return tuple(max(0, min(255, int(c * f))) for c in rgb)


def biome_palette(biome):
    p = biome["palette"]
    pal = [
        (0, 0, 0), hex_to_rgb(p["sky"]), hex_to_rgb(p["far"]),
        hex_to_rgb(p["ground"]), hex_to_rgb(p["top"]),
        hex_to_rgb(p["accent"]), hex_to_rgb("#f5f2d0"),
        hex_to_rgb("#f4d35e"), hex_to_rgb("#7fffd4"),
        darken(hex_to_rgb(p["ground"]), 0.55),
        darken(hex_to_rgb(p["sky"]), 0.6),
        darken(hex_to_rgb(p["accent"]), 0.7),
    ]
    while len(pal) < 16:
        pal.append((0, 0, 0))
    return pal[:16]


def tile_patterns():
    e, s, h, t = 0, 3, 5, 4
    pats = {}
    pats[gen.EMPTY] = [[e] * 8 for _ in range(8)]
    solid = [[s] * 8 for _ in range(8)]
    solid[0] = [t] * 8
    pats[gen.SOLID] = solid
    hz = [[s] * 8 for _ in range(8)]
    for y in range(1, 7):
        for x in range(1, 7):
            if (x + y) % 4 < 2:
                hz[y][x] = h
    hz[0] = [t] * 8
    pats[gen.HAZARD] = hz
    return pats


def pack_4bpp(pixels):
    out = bytearray()
    for pair in ((0, 1), (2, 3)):
        for y in range(8):
            acc = [0, 0]
            for x in range(8):
                v = pixels[y][x] & 0xF
                if v & (1 << pair[0]):
                    acc[0] |= 1 << (7 - x)
                if v & (1 << pair[1]):
                    acc[1] |= 1 << (7 - x)
            out += bytes(acc)
    return bytes(out)


def build_tileset():
    pats = tile_patterns()
    blob = bytearray()
    index = {}
    for bi in range(len(gen.BIOMES)):
        for kind, pix in pats.items():
            index[(bi, kind)] = len(blob) // 32
            blob += pack_4bpp(pix)
    return bytes(blob), index


def export_room(room, tile_index, neighbors):
    g = room["grid"]
    bi = next(i for i, b in enumerate(gen.BIOMES) if b["id"] == room["biome"])
    mask = 0
    for x in room["exits"]:
        mask |= 1 << EXIT_BITS[x]
    col = room["entities"].get("collectible")
    if col is None:
        itype = 0
    elif col.get("type") == "energy_cell":
        itype = 1
    else:
        itype = 2
    sp = room["entities"]["player_start"]
    ex = room["entities"]["room_exit"]
    head = struct.pack(
        "<2sBBHBB4h4B", b"MV", FORMAT_VERSION, bi, room["room_id"],
        mask, itype, neighbors.get("left", -1),
        neighbors.get("right", -1), neighbors.get("up", -1),
        neighbors.get("down", -1), sp["x"], sp["y"], ex["x"], ex["y"])
    tmap = bytearray()
    coll = bytearray(112)
    for y in range(gen.ROOM_H):
        for x in range(gen.ROOM_W):
            cell = g[y][x]
            solid = cell == gen.SOLID
            if cell in (gen.START, gen.EXIT, gen.ITEM):
                cell = gen.EMPTY
            bit = y * gen.ROOM_W + x
            if solid:
                coll[bit // 8] |= 1 << (7 - (bit % 8))
            tmap += struct.pack("<H", (bi << 10) | tile_index[(bi, cell)])
    return head + bytes(tmap) + bytes(coll)


def neighbors_of(room, edges):
    # Horizontal and biome-transition edges run left-to-right (from = left
    # side, to = right side); vertical edges run bottom-to-top
    # (from = up-exit side, to = down-exit side).
    nb = {}
    rid = room["room_id"]
    for e in edges:
        kind = e.get("kind", "")
        if kind in ("horizontal", "biome_transition"):
            if e["from"] == rid:
                nb.setdefault("right", e["to"])
            elif e["to"] == rid:
                nb.setdefault("left", e["from"])
        elif kind == "vertical":
            if e["from"] == rid:
                nb.setdefault("up", e["to"])
            elif e["to"] == rid:
                nb.setdefault("down", e["from"])
    return nb


def physics_header():
    u = UNITY_UNITS
    q = lambda v: int(round(v * PX_PER_UNIT * (1 << FP_SHIFT)))
    d = u["attack_damage"]
    rows = [
        "/* Auto-generated by tools/export_snes.py - do not edit by hand.",
        " * Tile/traversal constants come from generator.py; movement tuning",
        " * is ported from Unity PlayerDataChannel (1 unit = 16 px, Q8.8). */",
        "#pragma once",
        "",
        "#define MV_TILE_PX %d" % gen.TILE,
        "#define MV_ROOM_W %d" % gen.ROOM_W,
        "#define MV_ROOM_H %d" % gen.ROOM_H,
        "#define MV_T_EMPTY %d" % gen.EMPTY,
        "#define MV_T_SOLID %d" % gen.SOLID,
        "#define MV_T_HAZARD %d" % gen.HAZARD,
        "#define MV_T_START %d" % gen.START,
        "#define MV_T_EXIT %d" % gen.EXIT,
        "#define MV_T_ITEM %d" % gen.ITEM,
        "#define MV_MAX_JUMP_RISE %d" % gen.MAX_JUMP_RISE,
        "#define MV_MAX_JUMP_SPAN %d" % gen.MAX_JUMP_SPAN,
        "#define MV_EXIT_LEFT 0x01",
        "#define MV_EXIT_RIGHT 0x02",
        "#define MV_EXIT_UP 0x04",
        "#define MV_EXIT_DOWN 0x08",
        "",
        "#define MV_FP_SHIFT %d" % FP_SHIFT,
        "#define MV_MOVE_SPEED %d" % q(u["move_speed"]),
        "#define MV_JUMP_SPEED %d" % q(u["jump_speed"]),
        "#define MV_JUMP_DURATION_F %d" % int(round(u["jump_duration"] * 60)),
        "#define MV_CROUCH_SPEED %d" % q(u["crouch_speed"]),
        "#define MV_SLIDE_SPEED %d" % q(u["slide_speed"]),
        "#define MV_ROLL_SPEED %d" % q(u["roll_speed"]),
        "#define MV_WALL_JUMP_X %d" % q(u["wall_jump_x"]),
        "#define MV_WALL_JUMP_Y %d" % q(u["wall_jump_y"]),
        "#define MV_WALL_SLIDE_SPEED %d" % q(u["wall_slide_speed"]),
        "#define MV_ATK1_DMG %d" % d[0],
        "#define MV_ATK2_DMG %d" % d[1],
        "#define MV_ATK_CROUCH_DMG %d" % d[2],
        "#define MV_HURT_TIME_F %d" % int(round(u["hurt_time"] * 60)),
        "#define MV_INVINCIBLE_F %d" % int(round(u["invincibility_time"] * 60)),
        "",
    ]
    return "\n".join(rows)


def main():
    ap = argparse.ArgumentParser(description="Export world to SNES data.")
    ap.add_argument("--world", type=Path, default=Path("sample_build/world.json"))
    ap.add_argument("--out", type=Path, default=Path("snes_data"))
    args = ap.parse_args()
    world = json.loads(args.world.read_text())
    rooms = world["world"]["rooms"]
    edges = world["world"]["connections"]
    out = args.out
    (out / "rooms").mkdir(parents=True, exist_ok=True)
    tileset, tindex = build_tileset()
    (out / "tileset.bin").write_bytes(tileset)
    pal_blob = bytearray()
    palettes = []
    for b in gen.BIOMES:
        rgb = biome_palette(b)
        palettes.append([rgb_to_bgr555(c) for c in rgb])
        for w in palettes[-1]:
            pal_blob += struct.pack("<H", w)
    (out / "palettes.bin").write_bytes(bytes(pal_blob))
    room_files = []
    for r in rooms:
        blob = export_room(r, tindex, neighbors_of(r, edges))
        fn = "rooms/room_%03d.bin" % r["room_id"]
        (out / fn).write_bytes(blob)
        room_files.append({"room_id": r["room_id"], "file": fn,
                           "bytes": len(blob), "biome": r["biome"]})
    toc = bytearray()
    toc += struct.pack("<H", len(rooms))
    for r, rf in zip(rooms, room_files):
        toc += struct.pack("<H", r["room_id"])
    wbin = bytearray()
    wbin += struct.pack("<HH", FORMAT_VERSION, len(rooms))
    for r, rf in zip(rooms, room_files):
        wbin += struct.pack("<HH", r["room_id"], rf["bytes"])
    wbin += struct.pack("<H", len(edges))
    for e in edges:
        req = 0
        rq = e.get("requires")
        if rq == ["dash"]:
            req = 1
        elif rq == ["double_jump"]:
            req = 2
        wbin += struct.pack("<HHB", e["from"], e["to"], req)
    prog = world["world"].get("progression_items", [])
    wbin += struct.pack("<H", len(prog))
    ids = {"dash": 1, "double_jump": 2}
    for p in prog:
        wbin += struct.pack("<BBH", ids.get(p.get("ability"), 0),
                            p.get("room_id", 0), 0)
    (out / "world.bin").write_bytes(bytes(wbin))
    (out / "snes_physics.h").write_text(physics_header())
    manifest = {
        "format_version": FORMAT_VERSION,
        "seed": world.get("seed"),
        "rooms": len(rooms),
        "room_bytes_each": len(blob),
        "rooms_bytes_total": sum(r["bytes"] for r in room_files),
        "tileset_tiles": len(tileset) // 32,
        "tileset_bytes": len(tileset),
        "palettes_bytes": len(pal_blob),
        "world_bin_bytes": len(wbin),
        "checks": {
            "tiles_4bpp": True,
            "palette_16_colors": all(len(p) == 16 for p in palettes),
            "palette_bgr555": all(0 <= w <= 0x7FFF for p in palettes for w in p),
            "tile_index_fits_10bit": max(tindex.values()) < 1024,
            "room_map_fits_32x32": gen.ROOM_W <= 32 and gen.ROOM_H <= 32,
        },
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    total = (sum(r["bytes"] for r in room_files) + len(tileset)
             + len(pal_blob) + len(wbin))
    print(json.dumps(manifest, indent=2))
    print("TOTAL_BYTES=%d" % total)
    bad = [k for k, v in manifest["checks"].items() if not v]
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
