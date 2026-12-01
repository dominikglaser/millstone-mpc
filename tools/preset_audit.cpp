// Developer check for the preset review: renders every factory preset the way the MPC plays it and measures what a
// listener notices first. Two takes per preset, song clock 120 BPM, velocity 100:
//   HELD  one note (basses C2, the rest C3) held 2 s, released, 2 s more:
//         t12   seconds from the peak until the level is 12 dB down while the key is still held (how long it "sounds")
//         rel   seconds from the release until 40 dB below the held level (the tail)
//   LINE  a sequenced line of eighth notes with half-length gates (what a step sequencer sends):
//         body  level in the second half of each eighth relative to its first half, dB (very negative = clicks)
//   low   share of energy below 150 Hz in HELD, % (a bass wants plenty)
// Usage: [BASS_INDEXES=,1,2,] [KEY=48] preset_audit [WAVDIR]   -> index, t12, rel, body, low, peak dB per preset on
// stdout; basses play C2 unless KEY is given; with WAVDIR, the LINE takes are written as WAVs.
extern "C" {
#include "engine.h"
}
#include "params.h"
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vector>

static const int kSr = 44100, kBlock = 128;

static void *load(const mpc_engine_t *E, int p, bool *mono) {
    void *d = E->create(0);
    *mono = false;
    for (int i = 0; i < PRESETS[p].n; i++) {
        const char *key = PARAMS[PRESETS[p].values[i].param].key;
        const char *val = PRESETS[p].values[i].value;
        if (!strcmp(key, "voice_mode") && atoi(val) != 0) *mono = true;
        E->set_param(d, key, val);
    }
    return d;
}
static void note(const mpc_engine_t *E, void *d, int n, bool on) {
    uint8_t m[3] = {(uint8_t)(on ? 0x90 : 0x80), (uint8_t)n, (uint8_t)(on ? 100 : 0)};
    E->midi(d, m, 3);
}
// renders `frames` mono samples (L+R)/2 as floats
static void render(const mpc_engine_t *E, void *d, std::vector<float> &out, long frames) {
    int16_t buf[kBlock * 2];
    for (long f = 0; f < frames; f += kBlock) {
        E->render(d, buf, kBlock);
        for (int i = 0; i < kBlock; i++) out.push_back((buf[2 * i] + buf[2 * i + 1]) * (0.5f / 32768.0f));
    }
}
static double rms_db(const std::vector<float> &x, long a, long b) {
    double s = 0; if (b > (long)x.size()) b = x.size(); if (b <= a) return -120;
    for (long i = a; i < b; i++) s += (double)x[i] * x[i];
    return 10 * log10(s / (b - a) + 1e-14);
}
static void write_wav(const char *path, const std::vector<float> &x) {
    FILE *f = fopen(path, "wb"); if (!f) return;
    uint32_t n = x.size(), bytes = n * 2, r = kSr, br = kSr * 2, sz = 36 + bytes; uint16_t fmt = 1, ch = 1, ba = 2, bits = 16;
    fwrite("RIFF", 1, 4, f); fwrite(&sz, 4, 1, f); fwrite("WAVEfmt ", 1, 8, f); uint32_t c16 = 16; fwrite(&c16, 4, 1, f);
    fwrite(&fmt, 2, 1, f); fwrite(&ch, 2, 1, f); fwrite(&r, 4, 1, f); fwrite(&br, 4, 1, f); fwrite(&ba, 2, 1, f); fwrite(&bits, 2, 1, f);
    fwrite("data", 1, 4, f); fwrite(&bytes, 4, 1, f);
    for (float v : x) { int s = (int)lrintf(fmaxf(-1, fminf(1, v)) * 32767); int16_t t = s; fwrite(&t, 2, 1, f); }
    fclose(f);
}
int main(int argc, char **argv) {
    const char *wavdir = argc > 1 ? argv[1] : 0;
    const mpc_engine_t *E = mpc_engine();
    const int win = kSr / 100;   // 10 ms
    for (int p = 0; p < NPRESETS; p++) {
        const char *low_note = getenv("BASS_INDEXES");
        bool bass = false;
        if (low_note) { char k[16]; snprintf(k, sizeof k, ",%d,", p); bass = strstr(low_note, k) != 0; }
        const int key = getenv("KEY") ? atoi(getenv("KEY")) : (bass ? 36 : 48);
        bool mono;
        // HELD
        void *d = load(E, p, &mono);
        std::vector<float> h;
        render(E, d, h, kSr / 10);   // settle
        h.clear();
        note(E, d, key, true); render(E, d, h, 2 * kSr);
        note(E, d, key, false); render(E, d, h, 2 * kSr);
        E->destroy(d);
        // envelope in 10 ms windows
        std::vector<double> env;
        for (long i = 0; i + win <= (long)h.size(); i += win) env.push_back(rms_db(h, i, i + win));
        const int held_w = 2 * kSr / win;
        int pk = 0; for (int i = 0; i < held_w; i++) if (env[i] > env[pk]) pk = i;
        int t12 = held_w; for (int i = pk; i < held_w; i++) if (env[i] < env[pk] - 12) { t12 = i; break; }
        const double held_lvl = env[held_w - 3];
        const double ref = fmax(held_lvl, env[pk] - 60);
        int rel = (int)env.size(); for (int i = held_w; i < (int)env.size(); i++) if (env[i] < ref - 40 || env[i] < -90) { rel = i; break; }
        // low-frequency share: a one-pole split at 150 Hz over the first second of HELD
        double lo = 0, all = 0, y = 0; const double a = 1 - exp(-2 * M_PI * 150.0 / kSr);
        for (long i = 0; i < kSr; i++) { y += a * (h[i] - y); lo += y * y; all += (double)h[i] * h[i]; }
        // LINE: 16 eighths at 120 BPM (0.25 s), gates 0.125 s, a simple up-down line
        d = load(E, p, &mono);
        std::vector<float> l;
        render(E, d, l, kSr / 10); l.clear();
        const int line[16] = {0, 0, 12, 0, 7, 0, 10, 12, 0, 0, 3, 5, 7, 5, 3, 0};
        const long eighth = kSr / 4, gate = kSr / 8;
        for (int s = 0; s < 16; s++) {
            note(E, d, key + line[s], true); render(E, d, l, gate);
            note(E, d, key + line[s], false); render(E, d, l, eighth - gate);
        }
        render(E, d, l, kSr);
        E->destroy(d);
        double body = 0;
        for (int s = 0; s < 16; s++) { long b = s * eighth; body += rms_db(l, b + eighth / 2, b + eighth) - rms_db(l, b, b + eighth / 2); }
        body /= 16;
        printf("%d\t%.2f\t%.2f\t%.1f\t%.0f\t%.1f\n", p, (t12 - pk) * 0.01, (rel - held_w) * 0.01, body, 100 * lo / (all + 1e-20), env[pk]);
        if (wavdir) { char path[512]; snprintf(path, sizeof path, "%s/%03d.wav", wavdir, p); write_wav(path, l); }
    }
    return 0;
}
