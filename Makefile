# Metroidvania SNES slice: generated rooms + player + NPCs (WLA-DX LoROM)
.DELETE_ON_ERROR:

BUILD_DIR = build
DATA_DIR = snes_data
ASM_DIR = asm
WORLD_JSON = sample_build/world.json

ROM = $(BUILD_DIR)/metroidvania.sfc
LINKFILE = $(BUILD_DIR)/linkfile
OBJ = $(BUILD_DIR)/main.o
SNESRUN = $(BUILD_DIR)/snesrun

DATA_STAMP = $(DATA_DIR)/.stamp

JOBS ?= $(shell nproc 2>/dev/null || echo 4)

# Canonical world: `make world` regenerates sample_build/ deterministically.
# SEED=1337 won the Nov 2026 sweep (8 seeds): most balanced room-type mix
# with the highest worst-room navigability (min 44 standing tiles).
SEED ?= 1337
ROOMS ?= 16

.PHONY: generate rom test run screenshot clean validate test-harness test-scenario harness-tools world

world:
	python3 generator.py --seed $(SEED) --rooms $(ROOMS) --out sample_build/

generate: $(DATA_STAMP)

$(DATA_STAMP): generator.py tools/export_snes.py tools/make_sprites.py $(WORLD_JSON)
	python3 tools/export_snes.py --world $(WORLD_JSON) --out $(DATA_DIR)
	python3 tools/make_sprites.py --out $(DATA_DIR)
	touch $(DATA_STAMP)

rom: $(ROM)

$(ROM): $(ASM_DIR)/main.asm $(DATA_STAMP) $(LINKFILE)
	mkdir -p $(BUILD_DIR)
	wla-65816 -o $(OBJ) $(ASM_DIR)/main.asm
	wlalink -S $(LINKFILE) $(ROM)

$(LINKFILE):
	mkdir -p $(BUILD_DIR)
	printf '[objects]\n%s\n' "$(OBJ)" > $(LINKFILE)

test: $(ROM)
	python3 tools/check_rom.py $(ROM)

run: $(ROM)
	Mesen $(ROM)

harness-tools: $(SNESRUN)

$(SNESRUN): tools/harness/snesrun.c tools/harness/libretro.h
	mkdir -p $(BUILD_DIR)
	cc -O2 -o $(SNESRUN) tools/harness/snesrun.c

test-harness: $(ROM) $(SNESRUN)
	python3 tools/harness/run.py --jobs $(JOBS) --snesrun $(SNESRUN)

test-scenario: $(ROM) $(SNESRUN)
	python3 tools/harness/run.py --jobs 1 --scenario $(SCENARIO) --snesrun $(SNESRUN)

validate: generate rom test test-harness

clean:
	rm -rf $(BUILD_DIR) $(DATA_DIR)
