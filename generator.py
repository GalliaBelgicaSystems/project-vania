#!/usr/bin/env python3
"""Metroidvania SNES Lab — deterministic procedural world/room prototype.

Requires Python 3.11+ and Pillow. Generates one-screen, 32x28-tile rooms.
This is a development-time generator; it does not run on the SNES.
"""
from __future__ import annotations
import argparse, json, random
from pathlib import Path
from collections import deque
from PIL import Image, ImageDraw

TILE = 8
ROOM_W, ROOM_H = 32, 28
SCREEN_W, SCREEN_H = ROOM_W*TILE, ROOM_H*TILE
EMPTY, SOLID, HAZARD, START, EXIT, ITEM = 0, 1, 2, 3, 4, 5

# v0.2 traversal model. Shared conceptually with the future fixed-point
# runtime: rise/span limits the validator enforces every room against.
MAX_JUMP_RISE = 4
MAX_JUMP_SPAN = 5
FLOOR_Y = 26

BIOMES = [
    {"id":"surface", "name":"Overgrown Surface", "palette":{"sky":"#182b38","far":"#294b45","ground":"#47734c","top":"#8bb65a","accent":"#d4c77b"}, "platforms":(4,7), "hazards":0},
    {"id":"crystal", "name":"Crystal Caverns", "palette":{"sky":"#171d3a","far":"#343a70","ground":"#4d568b","top":"#9bb7df","accent":"#68e0db"}, "platforms":(6,10), "hazards":1},
    {"id":"ruins", "name":"Sunken Ruins", "palette":{"sky":"#18333a","far":"#32615c","ground":"#657b68","top":"#b3b58a","accent":"#d2a96c"}, "platforms":(5,9), "hazards":1},
    {"id":"volcanic", "name":"Volcanic Depths", "palette":{"sky":"#301b27","far":"#65323a","ground":"#62505a","top":"#c18a61","accent":"#ff704e"}, "platforms":(7,11), "hazards":2},
]

def empty_grid():
    return [[EMPTY for _ in range(ROOM_W)] for _ in range(ROOM_H)]

def put_rect(g, x, y, w, h, tile=SOLID):
    for yy in range(max(0,y), min(ROOM_H,y+h)):
        for xx in range(max(0,x), min(ROOM_W,x+w)):
            g[yy][xx] = tile

def in_bounds(x, y):
    return 0 <= x < ROOM_W and 0 <= y < ROOM_H

def is_solid(g, x, y):
    if not in_bounds(x, y):
        return True
    return g[y][x] == SOLID

def is_passable(g, x, y):
    if not in_bounds(x, y):
        return False
    return g[y][x] != SOLID

def has_support(g, x, y):
    # Standing requires a solid tile directly below (or the room bottom edge).
    if not in_bounds(x, y) or not is_passable(g, x, y):
        return False
    if y + 1 >= ROOM_H:
        return True
    return g[y+1][x] == SOLID

def clear_box(g, x0, y0, w, h, keep_floor=True):
    # Clear a safe approach volume; never removes the structural floor rows.
    for yy in range(y0, y0+h):
        for xx in range(x0, x0+w):
            if not in_bounds(xx, yy):
                continue
            if keep_floor and yy >= FLOOR_Y and g[yy][xx] == SOLID:
                continue
            if g[yy][xx] == SOLID:
                g[yy][xx] = EMPTY

def ensure_floor(g, x, y=FLOOR_Y):
    if in_bounds(x, y) and g[y][x] != SOLID:
        g[y][x] = SOLID
    if in_bounds(x, y+1) and g[y+1][x] != SOLID:
        g[y+1][x] = SOLID

def generate_room(rng, room_id, biome, room_type, exits, difficulty):
    g = empty_grid()
    # Boundary walls + solid ceiling; door openings carved below.
    # Bottom row stays solid except an explicit down-exit shaft.
    for y in range(ROOM_H):
        g[y][0] = SOLID
        g[y][ROOM_W-1] = SOLID
    for x in range(ROOM_W):
        g[0][x] = SOLID
        g[ROOM_H-1][x] = SOLID
    floor_y = FLOOR_Y
    # Ground is segmented to create pits. The route platforms bridge each pit.
    # Pits stay clear of spawn (x<=5), exit (x>=26) and the central shaft (13-18)
    # so guaranteed routes never overlap.
    pit_count = min(3, max(0, difficulty // 2))
    pits = []
    for _ in range(pit_count):
        px = rng.randint(7, 23)
        pw = rng.randint(2, 3)
        if px < 13 + pw and px + pw > 13 - 1:
            continue
        if all(px+pw < a or px > b for a,b in pits):
            pits.append((px, px+pw))
    for x in range(1, ROOM_W-1):
        if not any(a <= x <= b for a,b in pits):
            g[floor_y][x] = SOLID
            g[floor_y+1][x] = SOLID
    # Door openings are centered at floor level; side exits connect room graph.
    if "left" in exits:
        for y in range(22,27): g[y][0] = EMPTY
        for x in (1, 2, 3):
            ensure_floor(g, x)
        clear_box(g, 1, 21, 4, 5)
    if "right" in exits:
        for y in range(22,27): g[y][ROOM_W-1] = EMPTY
        for x in (ROOM_W-2, ROOM_W-3, ROOM_W-4):
            ensure_floor(g, x)
        clear_box(g, ROOM_W-5, 21, 4, 5)
    if "up" in exits:
        for x in range(14,18): g[0][x] = EMPTY
        # Vertical shaft: keep the column open from the ceiling down to the
        # staircase head so the exit is physically reachable.
        clear_box(g, 14, 1, 4, 8, keep_floor=False)
    if "down" in exits:
        for x in range(14,18): g[ROOM_H-1][x] = EMPTY
        clear_box(g, 14, FLOOR_Y-6, 4, 6, keep_floor=False)
        # Shaft landing: solid rim around the hole so the player can stand
        # next to it without sliding in accidentally.
        ensure_floor(g, 13)
        ensure_floor(g, 18)

    # Reachable platform chain state comes first so pit bridges join the
    # occupied set and later platforms never block their landings.
    occupied = []
    # Place a guaranteed stepping route over every pit.
    for a,b in pits:
        width = b-a+1
        put_rect(g, a-1, floor_y-3, width+2, 1)
        occupied.append((a-1, floor_y-3, width+2))
    chain_x, chain_y = 5, floor_y
    steps = rng.randint(3, 5) + (1 if room_type in ("vertical", "ability") else 0)
    for _ in range(steps):
        w = rng.randint(3, 5)
        nx = min(ROOM_W-6, max(2, chain_x + rng.randint(2, MAX_JUMP_SPAN - 1)))
        ny = max(6, chain_y - rng.randint(1, min(3, MAX_JUMP_RISE - 1)))
        if nx < 13 + w and nx + w > 13 and ny < 12 and "up" in exits:
            nx = 20  # keep the shaft column open; route passes beside it
        if "down" in exits and ny >= FLOOR_Y - 8 and nx < 19 and nx + w > 13:
            nx = 20  # keep the down-shaft column open; route passes beside it
        if nx <= 5 and ny > 20:
            nx = 7  # keep spawn approach clear
        if nx + w >= ROOM_W - 5 and ny > 20:
            nx = ROOM_W - 6 - w  # keep exit approach clear
        put_rect(g, nx, ny, w, 1)
        occupied.append((nx, ny, w))
        chain_x, chain_y = nx, ny
    # Directed connector for up exits: from the chain head, step toward the
    # shaft head (x~20, y~6) with rise<=2 and span<=4 so the staircase base
    # is always attached to the reachable chain.
    if "up" in exits:
        guard = 0
        while chain_y > 7 and guard < 8:
            guard += 1
            step_x = max(-(MAX_JUMP_SPAN - 1), min(MAX_JUMP_SPAN - 1, 20 - chain_x))
            nx = max(19, min(ROOM_W - 6, chain_x + step_x))
            ny = max(6, chain_y - 2)
            if nx == chain_x and ny == chain_y:
                break
            put_rect(g, nx, ny, 3, 1)
            occupied.append((nx, ny, 3))
            chain_x, chain_y = nx, ny
    # Extra biome platforms only where they stay near the reachable chain.
    count_lo, count_hi = biome["platforms"]
    extra = rng.randint(count_lo, count_hi) // 2
    for _ in range(extra):
        w = rng.randint(3, 5)
        x = rng.randint(2, ROOM_W-w-2)
        y = rng.randint(10, 21)
        if x < 6 and y > 18:
            continue
        if x > 24 and y > 18:
            continue
        if 13 <= x <= 18 and y < 12 and "up" in exits:
            continue
        if "down" in exits and y >= FLOOR_Y - 8 and x < 19 and x + w > 13:
            continue
        near_chain = any(abs(x - ox) <= MAX_JUMP_SPAN and -1 <= y - oy <= MAX_JUMP_RISE
                         for ox, oy, ow in occupied)
        near_floor = (floor_y - y) <= MAX_JUMP_RISE and y < floor_y
        if not (near_chain or near_floor):
            continue
        if any(not (x+w < ox or x > ox+ow or y < oy-2 or y > oy+2) for ox,oy,ow in occupied):
            continue
        put_rect(g, x, y, w, 1)
        occupied.append((x,y,w))
    # Vertical escape staircase when an up exit exists: small steps beside
    # the shaft so the ceiling hole is always climbable from the chain.
    if "up" in exits:
        sx = 19
        for sy in range(16, 2, -2):
            put_rect(g, sx, sy, 3, 1)
            occupied.append((sx, sy, 3))
            sx = 20 if sx == 19 else 19
    # Down shaft steps when a down exit exists.
    if "down" in exits:
        sx = 11
        for sy in range(16, FLOOR_Y, 3):
            put_rect(g, sx, sy, 3, 1)
            occupied.append((sx, sy, 3))
            sx = 12 if sx == 11 else 11
    # A few vertical structures / columns in deeper biomes, kept out of the
    # door lanes, shaft, spawn and exit approaches.
    if room_type in ("vertical","ability") or biome["id"] in ("crystal","volcanic"):
        for x in rng.sample(range(5,27), k=2):
            if x <= 6 or x >= ROOM_W - 5:
                continue
            if 13 <= x <= 18:
                continue
            h = rng.randint(2,3)
            put_rect(g, x, floor_y-h, 1, h)
    # Hazards sit above solid floor only, never on pit bridges, shafts,
    # spawn/exit approaches or door lanes.
    bridge_cells = set()
    for a, b in pits:
        for x in range(a-1, b+2):
            bridge_cells.add((x, floor_y-3))
    hazard_count = biome["hazards"] + (1 if room_type == "combat" else 0)
    placed = 0
    for _ in range(hazard_count * 6 + 4):
        if placed >= hazard_count:
            break
        x = rng.randint(4,27)
        if x <= 5 or x >= ROOM_W - 4:
            continue
        if 13 <= x <= 18 and ("up" in exits or "down" in exits):
            continue
        if (x, floor_y-1) in bridge_cells:
            continue
        if g[floor_y][x] == SOLID and is_passable(g, x, floor_y-1):
            g[floor_y-1][x] = HAZARD
            placed += 1
    # Safe spawn / exit: guaranteed floor below, headroom above, approach clear.
    start = {"x":2, "y":floor_y-1}
    end = {"x":ROOM_W-3, "y":floor_y-1}
    ensure_floor(g, start["x"])
    ensure_floor(g, end["x"])
    clear_box(g, start["x"]-1, start["y"]-3, 3, 3)
    clear_box(g, end["x"]-1, end["y"]-3, 3, 3)
    g[start["y"]][start["x"]] = START
    g[end["y"]][end["x"]] = EXIT
    # Optional collectible on a reachable chain platform (highest first).
    item = None
    if room_type in ("secret","ability") or rng.random() < 0.35:
        chain_sorted = sorted(occupied, key=lambda t: -t[1])
        candidates = [(x, y, w) for x, y, w in chain_sorted if y >= 6]
        if candidates:
            x, y, w = candidates[0]
            ix, iy = x + w // 2, y - 1
            if is_passable(g, ix, iy) or g[iy][ix] == SOLID:
                g[iy][ix] = ITEM
                item = {"type":"energy_cell" if room_type=="ability" else "artifact", "x":ix, "y":iy}
    return {
        "room_id":room_id, "biome":biome["id"], "room_type":room_type,
        "width_tiles":ROOM_W, "height_tiles":ROOM_H, "tile_size_px":TILE,
        "exits":exits, "difficulty":difficulty, "grid":g,
        "entities":{"player_start":start, "room_exit":end, "collectible":item},
        "generation":{"algorithm":"pit-bridged-platform-field-v2",
                       "traversal":{"max_jump_rise":MAX_JUMP_RISE,
                                     "max_jump_span":MAX_JUMP_SPAN}}
    }

def room_reachability(room):
    """Physics-aware v0.2 check: can the player stand on the exit, item and
    every declared door from the spawn using walk / fall / bounded jumps?"""
    g = room["grid"]
    start = room["entities"]["player_start"]
    targets = {"room_exit": (room["entities"]["room_exit"]["x"],
                               room["entities"]["room_exit"]["y"]),
               "left_door": (1, FLOOR_Y - 1) if "left" in room["exits"] else None,
               "right_door": (ROOM_W - 2, FLOOR_Y - 1) if "right" in room["exits"] else None,
               "up_shaft": (15, 2) if "up" in room["exits"] else None,
               "down_shaft": (15, FLOOR_Y - 2) if "down" in room["exits"] else None}
    col = room["entities"].get("collectible")
    if col:
        targets["collectible"] = (col["x"], col["y"])
    targets = {k: v for k, v in targets.items() if v is not None}

    def drop_to_support(x, y):
        # Fall straight down until a standable tile (or void -> None).
        while in_bounds(x, y) and is_passable(g, x, y) and not has_support(g, x, y):
            y += 1
            if y >= ROOM_H:
                return None
        if has_support(g, x, y):
            return (x, y)
        return None

    s0 = drop_to_support(start["x"], start["y"])
    if s0 is None:
        return {"ok": False, "unreachable": sorted(targets),
                "reason": "spawn has no support"}
    seen = {s0}
    q = deque([s0])
    while q:
        x, y = q.popleft()
        # Walk / drop to neighbours.
        for nx in (x - 1, x + 1):
            if not in_bounds(nx, y) or not is_passable(g, nx, y):
                continue
            landing = drop_to_support(nx, y)
            if landing and landing not in seen:
                seen.add(landing)
                q.append(landing)
        # Bounded jumps: rise up to MAX_JUMP_RISE, span up to MAX_JUMP_SPAN,
        # with vertical headroom that must stay passable.
        for dy in range(1, MAX_JUMP_RISE + 1):
            for dx in range(-MAX_JUMP_SPAN, MAX_JUMP_SPAN + 1):
                nx, ny = x + dx, y - dy
                if not in_bounds(nx, ny) or not is_passable(g, nx, ny):
                    continue
                step = max(1, abs(dx))
                blocked = False
                for i in range(1, step + 1):
                    ix = x + round(dx * i / step)
                    iy = y - round(dy * i / step)
                    if not is_passable(g, ix, iy):
                        blocked = True
                        break
                if blocked:
                    continue
                landing = drop_to_support(nx, ny)
                if landing and landing not in seen:
                    seen.add(landing)
                    q.append(landing)
    unreachable = []
    for name, (tx, ty) in targets.items():
        if name in ("up_shaft", "down_shaft"):
            if not is_passable(g, tx, ty):
                unreachable.append(name)
            elif not any(abs(sx - tx) <= MAX_JUMP_SPAN and 0 <= sy - ty <= MAX_JUMP_RISE + 2
                         for sx, sy in seen):
                unreachable.append(name)
        else:
            spot = drop_to_support(tx, ty)
            if spot is None or spot not in seen:
                unreachable.append(name)
    return {"ok": not unreachable, "unreachable": sorted(unreachable),
            "standing_reached": len(seen)}

def make_world(seed, room_count):
    rng = random.Random(seed)
    room_count = max(8, room_count)
    # Interleave biomes as connected regions: each biome has a spine and optional branch.
    rooms, edges = [], []
    biome_sizes = [room_count//4 + (1 if i < room_count%4 else 0) for i in range(4)]
    room_id = 0
    previous_biome_last = None
    biome_room_ids = []
    for bi, biome in enumerate(BIOMES):
        ids = []
        n = biome_sizes[bi]
        for j in range(n):
            ids.append(room_id); room_id += 1
        biome_room_ids.append(ids)
        for j, rid in enumerate(ids):
            exits = []
            if j > 0: exits.append("left")
            if j < n-1: exits.append("right")
            if j == 0 and bi > 0: exits.append("left")  # biome transition
            if j == n-1 and bi < 3: exits.append("right")
            # A few vertical links make the topology less linear.
            if j % 3 == 1: exits.append("up")
            if j % 3 == 2: exits.append("down")
            types = ["traversal","combat","vertical","secret","ability"]
            rtype = "start" if bi == 0 and j == 0 else ("boss" if bi == 3 and j == n-1 else rng.choice(types))
            difficulty = min(5, bi + (1 if rtype in ("combat","boss") else 0))
            room = generate_room(rng, rid, biome, rtype, sorted(set(exits)), difficulty)
            room["name"] = f'{biome["name"]} {j+1:02d}'
            rooms.append(room)
            if j > 0: edges.append({"from":ids[j-1],"to":rid,"kind":"horizontal"})
        if previous_biome_last is not None:
            edges.append({"from":previous_biome_last,"to":ids[0],"kind":"biome_transition","requires":None if bi==1 else ["dash"] if bi==2 else ["double_jump"]})
        previous_biome_last = ids[-1]
    # Vertical links: pair every up-exit room with a down-exit room so no
    # shaft is decorative. Shifted cross-biome pairing (up[i] -> down[i+1])
    # keeps vertical travel from duplicating the horizontal spine. Edge
    # direction is meaningful: from = the up side, to = the down side.
    ups = sorted(r["room_id"] for r in rooms if "up" in r["exits"])
    dns = sorted(r["room_id"] for r in rooms if "down" in r["exits"])
    for i, u in enumerate(ups):
        if not dns:
            break
        v = dns[(i + 1) % len(dns)]
        if v == u and len(dns) > 1:
            v = dns[(i + 2) % len(dns)]
        if v != u:
            edges.append({"from": u, "to": v, "kind": "vertical"})
    # Explicit progression items; placed in earlier biomes than their gates.
    progression = [
        {"ability":"dash","room_id":biome_room_ids[1][0],"purpose":"opens selected long-gap routes"},
        {"ability":"double_jump","room_id":biome_room_ids[2][0],"purpose":"opens selected vertical routes"},
    ]
    return {"format_version":1,"seed":seed,"target":{"platform":"SNES","screen_px":[256,224],"tile_px":8,"room_tiles":[32,28]},
            "world":{"biomes":[{"id":b["id"],"name":b["name"],"room_ids":biome_room_ids[i]} for i,b in enumerate(BIOMES)],
                     "rooms":rooms,"connections":edges,"progression_items":progression}}

def validate_world(world):
    errors, warnings = [], []
    rooms = world["world"]["rooms"]
    ids = {r["room_id"] for r in rooms}
    if len(ids) != len(rooms): errors.append("Duplicate room IDs")
    for r in rooms:
        if len(r["grid"]) != ROOM_H or any(len(row)!=ROOM_W for row in r["grid"]):
            errors.append(f'Room {r["room_id"]}: invalid grid dimensions')
        if not r["exits"]: warnings.append(f'Room {r["room_id"]}: no exits declared')
        for side in r["exits"]:
            if side not in ("left","right","up","down"): errors.append(f'Room {r["room_id"]}: invalid exit {side}')
    for e in world["world"]["connections"]:
        if e["from"] not in ids or e["to"] not in ids: errors.append(f'Invalid connection {e}')
    # Every up/down exit must have a vertical edge behind it, and every
    # vertical edge must connect an up side to a down side.
    rooms_by_id = {r["room_id"]: r for r in rooms}
    up_linked = set()
    down_linked = set()
    for e in world["world"]["connections"]:
        if e.get("kind") == "vertical":
            a, b = e["from"], e["to"]
            if "up" not in rooms_by_id.get(a, {}).get("exits", []):
                errors.append(f"Vertical edge {a}->{b}: room {a} has no up exit")
            if "down" not in rooms_by_id.get(b, {}).get("exits", []):
                errors.append(f"Vertical edge {a}->{b}: room {b} has no down exit")
            up_linked.add(a)
            down_linked.add(b)
    for r in rooms:
        if "up" in r["exits"] and r["room_id"] not in up_linked:
            errors.append(f'Room {r["room_id"]}: up exit has no vertical edge')
        if "down" in r["exits"] and r["room_id"] not in down_linked:
            errors.append(f'Room {r["room_id"]}: down exit has no vertical edge')
    # Verify graph connectivity ignoring ability gates (catches dangling rooms).
    adj = {i:set() for i in ids}
    for e in world["world"]["connections"]:
        adj[e["from"]].add(e["to"]); adj[e["to"]].add(e["from"])
    seen=set()
    if ids:
        q=deque([min(ids)]); seen.add(min(ids))
        while q:
            u=q.popleft()
            for v in adj[u]:
                if v not in seen: seen.add(v); q.append(v)
    if seen != ids: errors.append(f"World graph disconnected: reached {len(seen)}/{len(ids)} rooms")
    # Progression-aware reachability: walk the graph collecting abilities
    # from progression items; gated edges need their ability first.
    known_abilities = {"dash", "double_jump"}
    item_room = {}
    for p in world["world"].get("progression_items", []):
        if p.get("ability") not in known_abilities:
            errors.append(f'Unknown ability {p.get("ability")} in progression')
        if p.get("room_id") not in ids:
            errors.append(f'Progression {p.get("ability")}: invalid room {p.get("room_id")}')
        item_room.setdefault(p.get("room_id"), set()).add(p.get("ability"))
    if ids:
        owned: set = set()
        reach = {min(ids)}
        changed = True
        while changed:
            changed = False
            for rid in list(reach):
                for ab in item_room.get(rid, ()):
                    if ab not in owned:
                        owned.add(ab); changed = True
            for e in world["world"]["connections"]:
                req = e.get("requires") or []
                if all(r in owned for r in req):
                    if e["from"] in reach and e["to"] not in reach:
                        reach.add(e["to"]); changed = True
                    if e["to"] in reach and e["from"] not in reach:
                        reach.add(e["from"]); changed = True
        if reach != ids:
            blocked = sorted(ids - reach)
            errors.append(f"Progression blocked: rooms {blocked} unreachable "
                          f"with collected abilities {sorted(owned)}")
    # v0.2 physics-aware pass: every room must be traversable with the
    # bounded jump model (walk / fall / rise<=MAX_JUMP_RISE, span<=MAX_JUMP_SPAN).
    rooms_unreachable = {}
    rooms_standing = {}
    for r in rooms:
        res = room_reachability(r)
        rooms_standing[r["room_id"]] = res.get("standing_reached", 0)
        if not res["ok"]:
            rooms_unreachable[r["room_id"]] = res["unreachable"]
            errors.append(f'Room {r["room_id"]} unreachable: {", ".join(res["unreachable"])}')
    return {"ok":not errors,"errors":errors,"warnings":warnings,
            "rooms_checked":len(rooms),"connections_checked":len(world["world"]["connections"]),
            "traversal":{"max_jump_rise":MAX_JUMP_RISE,"max_jump_span":MAX_JUMP_SPAN},
            "rooms_reachable":len(rooms)-len(rooms_unreachable),
            "rooms_unreachable":rooms_unreachable,"rooms_standing":rooms_standing}

def render_room(room, biome, out_path, scale=2):
    p=biome["palette"]
    img=Image.new("RGB",(SCREEN_W*scale,SCREEN_H*scale),p["sky"])
    d=ImageDraw.Draw(img)
    # Simple distant silhouettes.
    for x in range(0,SCREEN_W,32*scale):
        d.rectangle((x,120*scale,x+18*scale,SCREEN_H*scale),fill=p["far"])
    colors={SOLID:p["ground"], HAZARD:p["accent"], START:"#f5f2d0", EXIT:"#f4d35e", ITEM:"#7fffd4"}
    for y,row in enumerate(room["grid"]):
        for x,t in enumerate(row):
            if t==EMPTY: continue
            x0,y0=x*TILE*scale,y*TILE*scale
            c=colors.get(t,p["ground"])
            d.rectangle((x0,y0,x0+(TILE*scale)-1,y0+(TILE*scale)-1),fill=c)
            if t==SOLID and (y==0 or room["grid"][y-1][x]!=SOLID):
                d.line((x0,y0,x0+TILE*scale-1,y0),fill=p["top"],width=max(1,scale))
    # Entity markers.
    s=room["entities"]["player_start"]; e=room["entities"]["room_exit"]
    d.ellipse((s["x"]*TILE*scale,s["y"]*TILE*scale-10*scale,(s["x"]+1)*TILE*scale,(s["y"]+1)*TILE*scale),fill="#f5f2d0")
    d.rectangle((e["x"]*TILE*scale,e["y"]*TILE*scale-8*scale,(e["x"]+1)*TILE*scale,(e["y"]+1)*TILE*scale),fill="#f4d35e")
    img.save(out_path)

def main():
    ap=argparse.ArgumentParser(description="Generate SNES-constrained Metroidvania rooms and world maps.")
    ap.add_argument("--seed",type=int,default=12345)
    ap.add_argument("--rooms",type=int,default=16)
    ap.add_argument("--out",type=Path,default=Path("build"))
    args=ap.parse_args()
    args.out.mkdir(parents=True,exist_ok=True)
    world=make_world(args.seed,args.rooms)
    report=validate_world(world)
    (args.out/"world.json").write_text(json.dumps(world,indent=2))
    (args.out/"validation.json").write_text(json.dumps(report,indent=2))
    biome_by_id={b["id"]:b for b in BIOMES}
    for room in world["world"]["rooms"]:
        render_room(room,biome_by_id[room["biome"]],args.out/f'room_{room["room_id"]:03d}.png')
    # Render a compact world topology preview.
    wimg=Image.new("RGB",(900,500),"#101820"); d=ImageDraw.Draw(wimg)
    cols=["#7ba36b","#7c8fca","#65a9a0","#c47a59"]
    rooms=world["world"]["rooms"]
    positions={}
    for bi,b in enumerate(world["world"]["biomes"]):
        ids=b["room_ids"]
        for j,rid in enumerate(ids):
            positions[rid]=(80+j*max(65,700//max(1,len(ids))),70+bi*105)
    for edge in world["world"]["connections"]:
        a=positions[edge["from"]]; b=positions[edge["to"]]
        d.line((a[0],a[1],b[0],b[1]),fill="#82909b",width=3)
    for room in rooms:
        x,y=positions[room["room_id"]]; bi=next(i for i,b in enumerate(BIOMES) if b["id"]==room["biome"])
        d.ellipse((x-13,y-13,x+13,y+13),fill=cols[bi],outline="white",width=2)
        d.text((x-5,y-5),str(room["room_id"]),fill="white")
    for bi,b in enumerate(BIOMES):
        d.text((15,45+bi*105),b["name"],fill=cols[bi])
    wimg.save(args.out/"world_map.png")
    print(json.dumps({"output":str(args.out),"seed":args.seed,**report},indent=2))
    if not report["ok"]: raise SystemExit(2)

if __name__=="__main__": main()
