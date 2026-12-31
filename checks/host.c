// Standalone Linux host qualification. Never linked to a codec.
// Build for baseline x86-64. A wide binary cannot safely qualify itself.
#define _GNU_SOURCE
#include <cpuid.h>
#include <inttypes.h>
#include <sched.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

struct features {
    unsigned c1, d1, b7, c7, cx, dx;
    uint64_t xcr;
};

static bool contains(unsigned bits, unsigned required) {
    return (bits & required) == required;
}

static bool can_read_xcr(unsigned c1) {
    return contains(c1, bit_XSAVE | bit_OSXSAVE);
}

static bool v3(struct features f) {
    // Long mode, FPU, CX8, CMOV, MMX, FXSR, SSE, SSE2, then v2 and v3.
    return contains(f.dx, bit_LM | (1u << 11)) &&
           contains(f.d1, 1u | bit_CMPXCHG8B | bit_CMOV | bit_MMX |
                          bit_FXSAVE | bit_SSE | bit_SSE2) &&
           contains(f.cx, bit_LAHF_LM | bit_LZCNT) &&
           contains(f.c1, bit_SSE3 | bit_SSSE3 | bit_CMPXCHG16B | bit_SSE4_1 |
                          bit_SSE4_2 | bit_POPCNT | bit_AVX | bit_FMA | bit_MOVBE | bit_F16C) &&
           contains(f.b7, bit_BMI | bit_BMI2 | bit_AVX2) &&
           can_read_xcr(f.c1) && (f.xcr & 6) == 6;
}

static bool wide(struct features f) {
    return v3(f) && (f.xcr & 0xe6) == 0xe6 &&
           contains(f.b7, bit_AVX512F | bit_AVX512DQ | bit_AVX512CD |
                          bit_AVX512BW | bit_AVX512VL) &&
           contains(f.c7, bit_AVX512VBMI | bit_AVX512VBMI2 |
                          bit_AVX512VNNI | bit_AVX512VPOPCNTDQ);
}

static bool controls(void) {
    struct features full = {~0u, ~0u, ~0u, ~0u, ~0u, ~0u, 0xe7};
    if (!wide(full) || can_read_xcr(bit_XSAVE) || can_read_xcr(bit_OSXSAVE))
        return false;
    struct features test = full;
    test.xcr &= ~4u;
    if (v3(test) || wide(test)) return false;
    test = full;
    test.xcr &= ~0x40u;
    if (!v3(test) || wide(test)) return false;
    test = full;
    test.b7 &= ~bit_AVX2;
    if (v3(test) || wide(test)) return false;
    test = full;
    test.c7 &= ~bit_AVX512VBMI2;
    return v3(test) && !wide(test);
}

static bool read_cpu(struct features *f) {
    unsigned a, b, c, d;
    if (!__get_cpuid(1, &a, &b, &f->c1, &f->d1) ||
        !__get_cpuid_count(7, 0, &a, &f->b7, &f->c7, &d) ||
        !__get_cpuid(0x80000001u, &a, &b, &f->cx, &f->dx) ||
        !can_read_xcr(f->c1)) return false;
    c = 0;
    __asm__ volatile ("xgetbv" : "=a"(a), "=d"(d) : "c"(c));
    f->xcr = ((uint64_t)d << 32) | a;
    return true;
}

int main(int argc, char **argv) {
    if (argc != 2 || (strcmp(argv[1], "v3") && strcmp(argv[1], "wide"))) return 2;
    if (!controls()) return 3;
    const bool need_wide = !strcmp(argv[1], "wide");
    cpu_set_t allowed;
    if (sched_getaffinity(0, sizeof allowed, &allowed)) return 4;
    int count = 0;
    for (int cpu = 0; cpu < CPU_SETSIZE; ++cpu) {
        if (!CPU_ISSET(cpu, &allowed)) continue;
        cpu_set_t one;
        CPU_ZERO(&one);
        CPU_SET(cpu, &one);
        struct features f = {0};
        if (sched_setaffinity(0, sizeof one, &one) || !read_cpu(&f)) return 5;
        printf("cpu=%d 1.ecx=%08x 1.edx=%08x 7.ebx=%08x 7.ecx=%08x "
               "80000001.ecx=%08x 80000001.edx=%08x xcr0=%" PRIx64 " v3=%d wide=%d\n",
               cpu, f.c1, f.d1, f.b7, f.c7, f.cx, f.dx, f.xcr, v3(f), wide(f));
        if (!v3(f) || (need_wide && !wide(f))) return 6;
        ++count;
    }
    return count && !fflush(stdout) ? 0 : 7;
}
