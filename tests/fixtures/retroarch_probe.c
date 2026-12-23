// SPDX-License-Identifier: GPL-3.0-or-later
// Minimal libretro ABI probe. A frame counter is the entire game state.
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

struct info { const char *name, *version, *extensions; bool fullpath, block_extract; };
struct av {
    struct { unsigned w, h, max_w, max_h; float aspect; } geometry;
    struct { double fps, rate; } timing;
};
struct game;
static uint64_t frame;
// Native save memory: the frontend loads it before the first frame and writes it on exit.
static uint64_t sram;
static void (*video)(const void *, unsigned, unsigned, size_t);
static void event(const char *kind) {
    fprintf(stderr, "probe %s %llu\n", kind, (unsigned long long)frame);
    fflush(stderr);
}

unsigned retro_api_version(void) { return 1; }
void retro_get_system_info(struct info *out) {
    *out = (struct info){"Probe", "1", "bin", false, false};
}
void retro_get_system_av_info(struct av *out) {
    *out = (struct av){{64, 64, 64, 64, 1}, {60, 48000}};
}
void retro_set_video_refresh(void (*cb)(const void *, unsigned, unsigned, size_t)) { video = cb; }
void retro_set_environment(bool (*cb)(unsigned, void *)) {}
void retro_set_audio_sample(void (*cb)(int16_t, int16_t)) {}
void retro_set_audio_sample_batch(size_t (*cb)(const int16_t *, size_t)) {}
void retro_set_input_poll(void (*cb)(void)) {}
void retro_set_input_state(int16_t (*cb)(unsigned, unsigned, unsigned, unsigned)) {}
void retro_set_controller_port_device(unsigned port, unsigned device) {}
void retro_init(void) {}
void retro_deinit(void) {}
bool retro_load_game(const struct game *game) { return true; }
bool retro_load_game_special(unsigned id, const struct game *games, size_t n) { return false; }
void retro_unload_game(void) {}
void retro_reset(void) { frame = 0; }
void retro_run(void) {
    static uint16_t pixels[64 * 64];
    if (frame == 0) {
        fprintf(stderr, "probe sram %llu\n", (unsigned long long)sram);
        fflush(stderr);
    }
    ++frame;
    sram = frame;
    event("run");
    video(pixels, 64, 64, 128);
    usleep(16000);
}
size_t retro_serialize_size(void) { return sizeof frame; }
bool retro_serialize(void *data, size_t n) {
    if (n < sizeof frame) return false;
    memcpy(data, &frame, sizeof frame);
    event("save");
    return true;
}
bool retro_unserialize(const void *data, size_t n) {
    if (n < sizeof frame) return false;
    event("before");
    memcpy(&frame, data, sizeof frame);
    event("load");
    return true;
}
void retro_cheat_reset(void) {}
void retro_cheat_set(unsigned index, bool enabled, const char *code) {}
unsigned retro_get_region(void) { return 0; }
void *retro_get_memory_data(unsigned id) { return id == 0 ? &sram : NULL; }
size_t retro_get_memory_size(unsigned id) { return id == 0 ? sizeof sram : 0; }
