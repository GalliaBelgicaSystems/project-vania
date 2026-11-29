# Metroidvania SNES Lab — Prototype 001

A development-time procedural generator for a Super Metroid-style exploration game.
The generator runs on a PC. It emits deterministic, SNES-constrained room data;
the eventual game runtime will be written in C with PVSnesLib.

## Requirements
- Python 3.11+
- Pillow

Install:
```bash
python -m pip install -r requirements.txt
```

Generate a world:
```bash
python generator.py --seed 12345 --rooms 16 --out build
```

Outputs:
- `build/world.json` — complete world, room grids, exits, entities and connections
- `build/validation.json` — structural graph validation
- `build/world_map.png` — topology preview
- `build/room_000.png` etc. — room image exports

Repeatability:
```bash
python generator.py --seed 12345 --rooms 16 --out build_a
python generator.py --seed 12345 --rooms 16 --out build_b
```
The JSON data should be identical for identical inputs.

## Prototype scope and known limitations
- One screen per room: 32x28 hardware tiles, each 8x8 pixels (256x224).
- Four biome profiles.
- Procedural platforms, pits, simple hazards and optional collectibles.
- World graph with biome transitions.
- Structural graph connectivity validation.
- The current validator does **not** yet prove that every jump is physically possible.
- Current room geometry is deliberately simple. The next milestone is a fixed-point
  movement simulator shared conceptually with the C runtime, followed by tile-level
  reachability tests and ability-gate progression validation.
- The prototype's room graph and visual layouts are development artifacts, not yet
  a final ROM binary format.

## Design constraints
- Treat the 8x8 tile as the atomic hardware unit.
- Keep gameplay collision separate from visual tile IDs.
- Use integer/fixed-point coordinates in the game runtime.
- Do not use Unity scene or Tilemap serialization as the canonical level format.
- PC-side generation is offline; generated worlds are baked into ROM data.

## Planned next steps
1. Define canonical room/world schema and stable tile/entity IDs.
2. Implement fixed-point player physics in Python and C.
3. Build jump reachability and room route validation.
4. Validate ability-gated world progression.
5. Export compact room data for PVSnesLib.
6. Load generated rooms in an SNES ROM and test in Mesen.
