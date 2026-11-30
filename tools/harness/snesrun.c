/* Minimal headless libretro frontend for SNES scenario testing.
 *
 * Drives a libretro core (snes9x) with scripted joypad input, no window,
 * no audio. Prints WRAM observations for tools/harness/run.py to assert on.
 *
 * Usage:
 *   snesrun --core CORESO --rom ROM --frames N
 *           [--input INPUT.TXT] [--peek ADDR:SIZE ...] [--track ADDR:SIZE ...]
 *           [--shot PATH.ppm]
 *
 * INPUT.TXT lines: "FROM TO btn,btn,..." (1-based inclusive frame range).
 * Buttons: up down left right a b x y l r start select.
 * ADDR is a full 24-bit CPU bus address (e.g. 0x7E0108); SIZE 1 or 2.
 * --peek prints the final value; --track prints min/max over the run.
 * --shot writes the last frame as binary PPM (P6).
 *
 * Output lines (stdout):
 *   PEEK <addr> <value>
 *   TRACK <addr> <min> <max>
 *   FRAMES <n>
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <dlfcn.h>

#include "libretro.h"

#define MAX_RANGES 64
#define MAX_BUTTONS 12
#define MAX_OBS 32

static const char *btn_names[MAX_BUTTONS] = {
	"b", "y", "select", "start", "up", "down",
	"left", "right", "a", "x", "l", "r"
};
/* libretro joypad IDs match this order: B=0 Y=1 SELECT=2 START=3 UP=4
 * DOWN=5 LEFT=6 RIGHT=7 A=8 X=9 L=10 R=11. */

static struct {
	unsigned from, to;
	uint16_t mask;
} ranges[MAX_RANGES];
static int nranges;
static unsigned cur_frame;

static void *video_buf;
static unsigned video_w, video_h, video_pitch;
static unsigned pixel_fmt; /* RETRO_PIXEL_FORMAT_* */

static bool env_cb(unsigned cmd, void *data)
{
	switch (cmd) {
	case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT:
		pixel_fmt = *(unsigned *)data;
		if (pixel_fmt != RETRO_PIXEL_FORMAT_XRGB8888 &&
		    pixel_fmt != RETRO_PIXEL_FORMAT_RGB565 &&
		    pixel_fmt != RETRO_PIXEL_FORMAT_0RGB1555)
			return false;
		return true;
	case RETRO_ENVIRONMENT_GET_LOG_INTERFACE:
		/* struct retro_log_callback, not a bool: decline so the core
		 * skips logging rather than calling through a bad pointer. */
		return false;
	case RETRO_ENVIRONMENT_GET_CAN_DUPE:
		if (data)
			*(bool *)data = true;
		return true;
	default:
		return false;
	}
}

static void video_cb(const void *data, unsigned w, unsigned h, size_t pitch)
{
	if (!data)
		return;
	if (!video_buf || w != video_w || h != video_h) {
		free(video_buf);
		video_buf = malloc(pitch * h);
		video_w = w;
		video_h = h;
		video_pitch = (unsigned)pitch;
	}
	if (video_buf)
		memcpy(video_buf, data, pitch * h);
}

static void audio_cb(int16_t l, int16_t r) { (void)l; (void)r; }
static size_t audio_batch_cb(const int16_t *d, size_t f) { (void)d; return f; }
static void input_poll_cb(void) {}
static int16_t input_state_cb(unsigned port, unsigned dev, unsigned idx,
			      unsigned id)
{
	unsigned f = cur_frame + 1; /* 1-based, matches scenario frames */
	uint16_t want = 0;
	int r;
	(void)idx;
	if (port != 0 || dev != RETRO_DEVICE_JOYPAD)
		return 0;
	for (r = 0; r < nranges; r++) {
		if (f >= ranges[r].from && f <= ranges[r].to)
			want |= ranges[r].mask;
	}
	return (want >> id) & 1;
}

static int btn_id(const char *name)
{
	int i;
	for (i = 0; i < MAX_BUTTONS; i++) {
		if (!strcmp(name, btn_names[i]))
			return i;
	}
	return -1;
}

static int parse_input(const char *path)
{
	FILE *f = fopen(path, "r");
	char line[256];
	if (!f) {
		fprintf(stderr, "cannot open input file %s\n", path);
		return -1;
	}
	while (fgets(line, sizeof(line), f)) {
		char *save = NULL, *tok;
		unsigned from, to;
		uint16_t mask = 0;
		if (line[0] == '#' || line[0] == '\n')
			continue;
		tok = strtok_r(line, " \t\n", &save);
		if (!tok)
			continue;
		from = (unsigned)strtoul(tok, NULL, 0);
		tok = strtok_r(NULL, " \t\n", &save);
		if (!tok)
			continue;
		to = (unsigned)strtoul(tok, NULL, 0);
		tok = strtok_r(NULL, " \t\n", &save);
		while (tok) {
			char *sub = NULL, *b;
			/* allow comma-separated lists in one token */
			for (b = strtok_r(tok, ",", &sub); b;
			     b = strtok_r(NULL, ",", &sub)) {
				int id = btn_id(b);
				if (id < 0) {
					fprintf(stderr, "unknown button %s\n", b);
					fclose(f);
					return -1;
				}
				mask |= (uint16_t)(1u << id);
			}
			tok = strtok_r(NULL, " \t\n", &save);
		}
		if (nranges >= MAX_RANGES) {
			fprintf(stderr, "too many input ranges\n");
			fclose(f);
			return -1;
		}
		ranges[nranges].from = from;
		ranges[nranges].to = to;
		ranges[nranges].mask = mask;
		nranges++;
	}
	fclose(f);
	return 0;
}

struct obs {
	uint32_t addr;
	int size;
	uint32_t first, last, mn, mx;
	int has;
	unsigned tfrom; /* ignore samples before this frame (boot settle) */
};

static uint32_t bus_addr(const char *s) { return (uint32_t)strtoul(s, NULL, 0); }

static unsigned opt_settle;

static int parse_obs(char **argv, int n, struct obs *out)
{
	int i;
	if (n > MAX_OBS)
		return -1;
	for (i = 0; i < n; i++) {
		char *colon = strchr(argv[i], ':');
		if (!colon)
			return -1;
		*colon = '\0';
		out[i].addr = bus_addr(argv[i]);
		out[i].size = atoi(colon + 1);
		if (out[i].size != 1 && out[i].size != 2)
			return -1;
		out[i].has = 0;
		out[i].tfrom = 0;
	}
	return n;
}

/* ---- libretro core bindings ---- */
static void (*p_retro_set_environment)(retro_environment_t);
static void (*p_retro_set_video_refresh)(retro_video_refresh_t);
static void (*p_retro_set_audio_sample)(retro_audio_sample_t);
static void (*p_retro_set_audio_sample_batch)(retro_audio_sample_batch_t);
static void (*p_retro_set_input_poll)(retro_input_poll_t);
static void (*p_retro_set_input_state)(retro_input_state_t);
static void (*p_retro_init)(void);
static void (*p_retro_deinit)(void);
static unsigned (*p_retro_api_version)(void);
static void (*p_retro_get_system_info)(struct retro_system_info *);
static bool (*p_retro_load_game)(const struct retro_game_info *);
static void (*p_retro_run)(void);
static void *(*p_retro_get_memory_data)(unsigned);
static size_t (*p_retro_get_memory_size)(unsigned);

#define LOAD(sym) \
	p_##sym = dlsym(handle, #sym); \
	if (!p_##sym) { \
		fprintf(stderr, "missing symbol %s\n", #sym); \
		return 1; \
	}

static uint32_t wram_read(const uint8_t *ram, size_t ramlen, uint32_t addr,
			  int size)
{
	uint32_t off = addr - 0x7E0000u;
	if (off + 1 >= ramlen)
		return 0;
	if (size == 2)
		return (uint32_t)ram[off] | ((uint32_t)ram[off + 1] << 8);
	return ram[off];
}

int main(int argc, char **argv)
{
	const char *core = NULL, *rom = NULL, *input = NULL, *shot = NULL;
	unsigned frames = 0;
	struct obs peeks[MAX_OBS], tracks[MAX_OBS];
	int npeek = 0, ntrack = 0, i, o;
	void *handle;
	uint8_t *romdata;
	long romlen;
	FILE *f;
	struct retro_game_info game;
	size_t ramlen;
	uint8_t *ram;

	for (i = 1; i < argc; i++) {
		if (!strcmp(argv[i], "--core") && i + 1 < argc)
			core = argv[++i];
		else if (!strcmp(argv[i], "--rom") && i + 1 < argc)
			rom = argv[++i];
		else if (!strcmp(argv[i], "--frames") && i + 1 < argc)
			frames = (unsigned)strtoul(argv[++i], NULL, 0);
		else if (!strcmp(argv[i], "--input") && i + 1 < argc)
			input = argv[++i];
		else if (!strcmp(argv[i], "--peek") && i + 1 < argc) {
			char *a[1] = { argv[++i] };
			if (parse_obs(a, 1, &peeks[npeek]) < 0)
				return 2;
			npeek++;
		} else if (!strcmp(argv[i], "--track") && i + 1 < argc) {
			char *a[1] = { argv[++i] };
			if (parse_obs(a, 1, &tracks[ntrack]) < 0)
				return 2;
			ntrack++;
		} else if (!strcmp(argv[i], "--shot") && i + 1 < argc)
			shot = argv[++i];
		else if (!strcmp(argv[i], "--settle") && i + 1 < argc)
			opt_settle = (unsigned)strtoul(argv[++i], NULL, 0);
		else {
			fprintf(stderr, "unknown arg %s\n", argv[i]);
			return 2;
		}
	}
	if (!core || !rom || !frames) {
		fprintf(stderr, "need --core, --rom, --frames\n");
		return 2;
	}
	if (input && parse_input(input) < 0)
		return 2;
	for (i = 0; i < ntrack; i++)
		tracks[i].tfrom = opt_settle;

	handle = dlopen(core, RTLD_NOW | RTLD_LOCAL);
	if (!handle) {
		fprintf(stderr, "dlopen failed: %s\n", dlerror());
		return 2;
	}
	LOAD(retro_set_environment);
	LOAD(retro_set_video_refresh);
	LOAD(retro_set_audio_sample);
	LOAD(retro_set_audio_sample_batch);
	LOAD(retro_set_input_poll);
	LOAD(retro_set_input_state);
	LOAD(retro_init);
	LOAD(retro_api_version);
	LOAD(retro_get_system_info);
	LOAD(retro_load_game);
	LOAD(retro_run);
	LOAD(retro_get_memory_data);
	LOAD(retro_get_memory_size);
	p_retro_deinit = dlsym(handle, "retro_deinit");

	f = fopen(rom, "rb");
	if (!f) {
		fprintf(stderr, "cannot open rom %s\n", rom);
		return 2;
	}
	fseek(f, 0, SEEK_END);
	romlen = ftell(f);
	fseek(f, 0, SEEK_SET);
	romdata = malloc((size_t)romlen);
	if (fread(romdata, 1, (size_t)romlen, f) != (size_t)romlen)
		return 2;
	fclose(f);

	p_retro_set_environment(env_cb);
	p_retro_set_video_refresh(video_cb);
	p_retro_set_audio_sample(audio_cb);
	p_retro_set_audio_sample_batch(audio_batch_cb);
	p_retro_set_input_poll(input_poll_cb);
	p_retro_set_input_state(input_state_cb);
	p_retro_init();
	if (p_retro_api_version() != RETRO_API_VERSION) {
		fprintf(stderr, "api version mismatch\n");
		return 2;
	}
	memset(&game, 0, sizeof(game));
	game.path = rom;
	game.data = romdata;
	game.size = (size_t)romlen;
	if (!p_retro_load_game(&game)) {
		fprintf(stderr, "load_game failed\n");
		return 2;
	}
	ramlen = p_retro_get_memory_size(RETRO_MEMORY_SYSTEM_RAM);
	ram = p_retro_get_memory_data(RETRO_MEMORY_SYSTEM_RAM);
	if (!ram || !ramlen) {
		fprintf(stderr, "no system RAM exposed\n");
		return 2;
	}

	for (o = 0; o < frames; o++) {
		int t;
		cur_frame = (unsigned)o;
		p_retro_run();
		for (t = 0; t < ntrack; t++) {
			uint32_t v;
		if ((unsigned)o + 1 < tracks[t].tfrom)
			continue;
		v = wram_read(ram, ramlen, tracks[t].addr,
				    tracks[t].size);
		if (!tracks[t].has) {
				tracks[t].first = tracks[t].mn =
					tracks[t].mx = v;
				tracks[t].has = 1;
			} else {
				if (v < tracks[t].mn)
					tracks[t].mn = v;
				if (v > tracks[t].mx)
					tracks[t].mx = v;
				tracks[t].last = v;
			}
		}
	}
	for (i = 0; i < npeek; i++) {
		uint32_t v = wram_read(ram, ramlen, peeks[i].addr,
				       peeks[i].size);
		printf("PEEK %u %u\n", peeks[i].addr, v);
	}
	for (i = 0; i < ntrack; i++) {
		if (!tracks[i].has) {
			tracks[i].first = tracks[i].mn =
				tracks[i].mx = tracks[i].last = 0;
		}
		printf("TRACK %u %u %u %u %u\n", tracks[i].addr,
		       tracks[i].first, tracks[i].last, tracks[i].mn,
		       tracks[i].mx);
	}
	printf("FRAMES %u\n", frames);

	if (shot && video_buf) {
		FILE *s = fopen(shot, "wb");
		if (s) {
			unsigned x, y;
			fprintf(s, "P6\n%u %u\n255\n", video_w, video_h);
			for (y = 0; y < video_h; y++) {
				for (x = 0; x < video_w; x++) {
					uint8_t rgb[3];
					if (pixel_fmt ==
					    RETRO_PIXEL_FORMAT_XRGB8888) {
						uint32_t p;
						memcpy(&p,
						       (uint8_t *)video_buf +
							       y * video_pitch +
							       x * 4,
						       4);
						rgb[0] = (p >> 16) & 0xff;
						rgb[1] = (p >> 8) & 0xff;
						rgb[2] = p & 0xff;
					} else if (pixel_fmt ==
						   RETRO_PIXEL_FORMAT_RGB565) {
						uint16_t p;
						memcpy(&p,
						       (uint8_t *)video_buf +
							       y * video_pitch +
							       x * 2,
						       2);
						rgb[0] =
							((p >> 11) & 0x1f)
							<< 3;
						rgb[1] =
							((p >> 5) & 0x3f)
							<< 2;
						rgb[2] = (p & 0x1f) << 3;
					} else {
						uint16_t p;
						memcpy(&p,
						       (uint8_t *)video_buf +
							       y * video_pitch +
							       x * 2,
						       2);
						rgb[0] =
							((p >> 10) & 0x1f)
							<< 3;
						rgb[1] =
							((p >> 5) & 0x1f)
							<< 3;
						rgb[2] = (p & 0x1f) << 3;
					}
					fwrite(rgb, 1, 3, s);
				}
			}
			fclose(s);
			printf("SHOT %s %u %u\n", shot, video_w, video_h);
		}
	}

	free(video_buf);
	free(romdata);
	if (p_retro_deinit)
		p_retro_deinit();
	dlclose(handle);
	return 0;
}
