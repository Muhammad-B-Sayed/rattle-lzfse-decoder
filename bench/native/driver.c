// One LBT1 request. The decoder sees only source, destination and its context.
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#if defined(ZAZZ)
#include "lzfse_zazzcat.h"
typedef lzfse_zazzcat_decoder Context;
static Context *prepare(void) { return lzfse_zazzcat_decoder_create(); }
static void release(Context *c) { lzfse_zazzcat_decoder_destroy(c); }
#else
#include "lzfse.h"
typedef void Context;
static Context *prepare(void) {
    void *p;
    size_t n = lzfse_decode_scratch_size();
    if (!n || posix_memalign(&p, 64, n)) return NULL;
    memset(p, 0, n);
    return p;
}
static void release(Context *c) { free(c); }
#endif

static __attribute__((noinline)) size_t decode(Context *ctx, const uint8_t *src,
                                              size_t size, uint8_t *dst, size_t cap) {
#if defined(ZAZZ)
    size_t n = 0;
    return lzfse_zazzcat_decoder_decode(ctx, src, size, dst, cap, &n) == 0 ? n : SIZE_MAX;
#elif defined(EX_STATUS)
    size_t n = 0;
    return lzfse_decode_buffer_with_status(dst, cap, src, size, ctx, &n) == 0 ? n : SIZE_MAX;
#else
    return lzfse_decode_buffer(dst, cap, src, size, ctx);
#endif
}

enum { VERIFY, WARM, COLD, CLOCK_PAIR, BLANK };
enum { GUARD = 0xda, FILL = 0xa5, MAX_BYTES = 8 << 20 };
typedef struct {
    uint8_t *base;
    uint8_t *data;
    size_t observed;
} Slot;

static Slot make_slot(size_t n, unsigned offset) {
    void *p;
    if (posix_memalign(&p, 64, n + 191)) exit(3);
    memset(p, GUARD, n + 191);
    return (Slot){p, (uint8_t *)p + 64 + offset, SIZE_MAX};
}

static int intact(Slot slot, size_t size, unsigned offset) {
    if ((uintptr_t)slot.data % 64 != offset) return 0;
    for (size_t i = 0; i < 64 + offset; ++i)
        if (slot.base[i] != GUARD) return 0;
    for (size_t i = 0; i < 127 - offset; ++i)
        if (slot.data[size + i] != GUARD) return 0;
    return 1;
}

static uint64_t stamp(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) exit(5);
    return (uint64_t)t.tv_sec * UINT64_C(1000000000) + (uint64_t)t.tv_nsec;
}

static uint32_t word(const uint8_t *p) {
    uint32_t value;
    memcpy(&value, p, sizeof(value));
    return value;  // The target is little-endian Linux x86-64.
}

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    FILE *f = fopen(argv[1], "rb");
    uint8_t h[24];
    if (!f || fread(h, 1, sizeof h, f) != sizeof h || memcmp(h, "LBT1", 4)) return 3;
    unsigned mode = h[4], src = h[5], dst = h[6];
    size_t size = word(h+8), n = word(h+12), cap = word(h+16), count = word(h+20);
    size_t slots = count + (mode != COLD);
    if (mode > BLANK || src >= 64 || dst >= 64 || h[7] || !size || size > MAX_BYTES ||
        !n || n > MAX_BYTES || cap < n || cap > 2 * MAX_BYTES + 64 ||
        !count || count > 65536 || (mode == COLD && count != 1) ||
        slots * (cap + 191) > (128u << 20)) return 3;

    Slot input = make_slot(size, src);
    uint8_t *raw = malloc(n), *pattern = malloc(n), *original = malloc(size);
    if (!raw || !pattern || !original || fread(input.data, 1, size, f) != size ||
        fread(raw, 1, n, f) != n || fgetc(f) != EOF || ferror(f) || fclose(f)) return 3;
    memcpy(original, input.data, size);
    for (size_t i = 0; i < n; ++i) pattern[i] = (uint8_t)~raw[i];
    Context *ctx = prepare();
    Slot *out = calloc(slots, sizeof(Slot));
    if (!ctx || !out) return 3;
    for (size_t i = 0; i < slots; ++i) {
        out[i] = make_slot(cap, dst);
        memcpy(out[i].data, pattern, n);
        memset(out[i].data + n, FILL, cap - n);
    }
    size_t prior[3];
    if (mode != COLD)
        for (size_t i = 0; i < 3; ++i)
            prior[i] = decode(ctx, input.data, size, out[count].data, cap);

    uint64_t start = mode == VERIFY ? 0 : stamp();
    if (mode == BLANK) {
        for (size_t i = 0; i < count; ++i) {
            size_t value = cap;
            __asm__ volatile("" : "+r"(value) : "r"(out[i].data) : "memory");
            out[i].observed = value;
        }
    } else if (mode != CLOCK_PAIR) {
        for (size_t i = 0; i < count; ++i)
            out[i].observed = decode(ctx, input.data, size, out[i].data, cap);
    }
    uint64_t end = mode == VERIFY ? 0 : stamp();
    if (mode != VERIFY && end <= start) return 5;

    if (!intact(input, size, src) || memcmp(original, input.data, size)) return 4;
    if (mode != COLD)
        for (size_t i = 0; i < 3; ++i)
            if (prior[i] != n) return 4;
    for (size_t i = 0; i < slots; ++i) {
        int blank = i < count && (mode == BLANK || mode == CLOCK_PAIR);
        size_t wanted = blank ? (mode == BLANK ? cap : SIZE_MAX) : n;
        if ((i < count && out[i].observed != wanted) || !intact(out[i], cap, dst) ||
            memcmp(out[i].data, blank ? pattern : raw, n)) return 4;
        if (blank) for (size_t j = n; j < cap; ++j) if (out[i].data[j] != FILL) return 4;
        free(out[i].base);
    }
    release(ctx);
    free(raw);
    free(pattern);
    free(original);
    free(out);
    free(input.base);
    if (printf("OK %llu %u %u %zu %zu\n", (unsigned long long)(end - start),
               src, dst, cap, count) < 0 || fflush(stdout)) return 3;
    return 0;
}
