# Headless Gameplay Harness

Runs deterministic gameplay scenarios against the real ROM, fully
headless (no display needed), via two backends selected per scenario
by its `"backend"` field. The runner (`tools/harness/run.py`) boots
an isolated home/workdir per scenario and reports `SCENARIO / STATUS /
DETAIL` lines plus a totals count and a meaningful exit code.

* `"mesen"` (default): each JSON is translated into a generated Lua
driver executed in Mesen's `--testrunner` mode. Holds/pulses are
per-frame WRAM writes (white-box).
* `"libretro"`: the scenario drives REAL emulated button presses
through `tools/harness/snesrun` (a minimal C frontend around the
snes9x libretro core from the Nix shell: `make harness-tools` builds
`build/snesrun`, the runner locates the core via `--core` /
`$LIBRETRO_CORE` / newest `/nix/store/*libretro-snes9x*` core).
`inputs` lists held-button ranges by real button name
(`b y select start up down left right a x l r`, 1-based inclusive
frames); WRAM is sampled per frame (`--settle N` skips boot frames,
default = max assert `tfrom`) and the runner evaluates the same
assertion ops from the run's `TRACK addr first last min max` lines.
Prefer `libretro` for anything that presses a button (edges included);
keep `mesen` for observational/white-box scenarios.

```bash
make test-harness              # all scenarios, parallel (JOBS defaults to CPU count)
make test-harness JOBS=4       # CI: cap workers so runners stay responsive
make test-scenario SCENARIO=move_right
```

Exit codes: `0` = all passed, `1` = a scenario failed, `2` = harness/infra error.

## Scenario schema

```jsonc
{
  "name": "move_right",
  "frames": 150,            // total emulated frames, then evaluate
  "holds": [                // rewritten every endFrame in [from, to)
    {"from": 5, "to": 150, "addr": "0x7E0100", "size": 1, "value": 1}
  ],
  "pulses": [               // one-shot writes at an exact frame
    {"frame": 40, "addr": "0x7E010C", "size": 2, "value": 64956}
  ],
  "asserts": [
    {"addr": "0x7E0108", "size": 2, "op": "increased", "tfrom": 30, "min": 256},
    {"addr": "0x7E0106", "size": 1, "op": "eq", "value": 0}
  ]
}
```

Assertion ops: `eq ne gt lt gte lte` (final value vs `value`),
`increased` / `decreased` (final vs sample at `tfrom`, net delta at
least `min` — robust to hitting a wall mid-run), `moved` (tracked
min/max range over `[tfrom, tto]` at least `min` — for arcs). On the
libretro backend the range covers `[settle, frames]` (`tto` is
ignored) and `eq`-family ops read the final sample.

```jsonc
{
  "name": "jump_edge",
  "backend": "libretro",
  "frames": 400,
  "inputs": [{"from": 60, "to": 75, "buttons": ["a"]}],
  "asserts": [
    {"addr": "0x7E010A", "size": 2, "op": "moved", "tfrom": 30, "min": 512},
    {"addr": "0x7E0107", "size": 1, "op": "eq", "value": 1}
  ]
}
```

A libretro scenario must not mix `inputs` with `holds`/`pulses`
(the runner rejects that loudly).
All values are unsigned raw bytes/words; addresses are full 24-bit
CPU-bus addresses (`0x7E....`).

## WRAM map (source of truth for scenario authors)

From the `.DEFINE`s at the top of `asm/main.asm` (bank `$7E`):

| Bus address | Name      | Size | Meaning                              |
|-------------|-----------|------|--------------------------------------|
| `$7E0100`   | JOY1      | 1    | Held d-pad byte = `$4219`: bit1 Left, bit0 Right |
| `$7E0101`   | JOY2      | 1    | Held AXLR byte = `$4218`: bit7 A, bit5 L, bit4 R |
| `$7E0102`   | PREV1     | 1    | Previous-frame JOY1 (edge detect)    |
| `$7E0103`   | PREV2     | 1    | Previous-frame JOY2                  |
| `$7E0104`   | EDGE2     | 1    | Rising edges of JOY2 (jump/room keys)|
| `$7E0119`   | EDGE1     | 1    | Rising edges of JOY1 (Up/Down travel)|
| `$7E0105`   | NMIFLAG   | 1    | Set by VBlank NMI, cleared by MainLoop |
| `$7E0106`   | ROOMIDX   | 1    | Current room 0-15                    |
| `$7E0107`   | ONGROUND  | 1    | 1 when standing on solid ground      |
| `$7E0108`   | PLAYER_X  | 2    | Q8.8 fixed point (pixel in high byte)|
| `$7E010A`   | PLAYER_Y  | 2    | Q8.8 (pixel in high byte)            |
| `$7E010C`   | PLAYER_VY | 2    | Q8.8 signed vertical velocity        |
| `$7E010E`   | NPC0_X    | 2    | Q8.8 patrol position, NPC 0          |
| `$7E0118`   | NPC_Y     | 1    | Shared NPC ground pixel row          |

Keep this table in sync with `asm/main.asm` by hand; the runner has no
symbol reader. (A future improvement is generating it from the `.sym`.)

## Timing facts scenarios must respect

* Boot takes ~20 frames (bulk VRAM clear) before the first MainLoop
  iteration. Holds may start at frame 1 (writes persist until the game
  runs); baseline samples (`tfrom`) and end-state asserts must allow
  for it — `tfrom: 30` is the current convention.
* `UpdatePlayer` reads held JOY1/JOY2 *before* `ReadJoy` refreshes them
  from hardware each frame, so per-frame rewrites faithfully model held
  buttons. Real button *edges* (A-press jump, L/R room step, Up/Down
  exit travel) cannot go
  through this path — they are covered by the `libretro` backend
  (`jump_edge`, `room_cycle`), which drives the actual joypad latch.
  `jump_physics` (mesen) additionally covers the gravity/landing arc
  itself via a direct `PLAYER_VY` impulse.

## Mesen quirks (verified Nov 2026, Mesen 2.1.1 via Nix)

* Headless works with **no display at all** (`--testrunner` bypasses GUI
  init) — but only when a config dir already exists. A fresh `HOME`
  crashes in GUI init, so the runner always generates an isolated home
  with `~/.config/Mesen2/settings.json` (SnesController on port 1,
  deterministic RAM). Never point `HOME` at your real home from the
  harness; parallel workers each get their own.
* Lua API: use `emu.memType.snesMemory` with full bus addresses.
  `snesWorkRam` reads return 0 in this build. `print()` reaches stdout;
  `emu.log()` does not. `emu.stop(code)` sets the process exit code.
* `emu.setInput` does not reach the SNES auto-joypad latch here (it is
  visible in `emu.getInput` but `$4218` stays 0) — hence white-box JOY
  pokes instead of emulated button presses.
* `emu.getState()` and 3-arg `emu.addMemoryCallback()` crash the
  emulator (core dump). Do not use them in drivers.
* `print()` inside callbacks is the only output channel; the runner
  parses `HARNESS RESULT ...` lines and treats anything else (exit code
  without a result line, timeout) as `ERROR`, not `FAIL`.

## Adding a scenario

1. Copy the closest existing JSON, keep `tfrom >= 30` for post-boot
   sampling, keep runs short (≤600 frames).
2. Prefer net-displacement (`increased`/`decreased`) or range (`moved`)
   assertions over exact end positions — they survive wall stops.
3. If the scenario presses/holds a button, use `"backend":
   "libretro"` with real button names — never fake joypad state with
   WRAM pokes when the point under test is the input path itself.
3. Run it: `make test-scenario SCENARIO=<name>`, then the full
   `make test-harness` before pushing.
4. If the scenario needs a new gameplay observable, expose it in WRAM
   first and document it in the table above — never assert on pixels
   when semantic state can provide the answer.
