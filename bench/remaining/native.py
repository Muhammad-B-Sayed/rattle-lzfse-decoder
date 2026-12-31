"""Emit the ordinary timed loop, changing only the API and caller allocation."""

import sys
from pathlib import Path

HEADERS = {
    "granny": '#include "codec.h"',
    "pascal": "extern size_t unpack_stream(const uint8_t *, size_t, uint8_t *, size_t);",
    "orbis": "extern size_t unpack_stream(const uint8_t *, size_t, uint8_t *, size_t);",
    "ios": """
extern void *make_vector(size_t, uint8_t **);
extern size_t fill_vector(void *, const uint8_t *, size_t, uint8_t *, size_t);
extern int valid_vector(void *, uint8_t *, size_t, size_t);
extern void release_vector(void *);
""",
}
CALLS = {
    "granny": "codec_decode(CODEC_LZFSE, src, size, dst, cap)",
    "pascal": "unpack_stream(src, size, dst, cap)",
    "orbis": "unpack_stream(src, size, dst, cap)",
    "ios": "fill_vector(ctx, src, size, dst, cap)",
}


def driver(name):
    original = Path("bench/native/driver.c").read_text()
    source = (
        original[: original.index("#if defined(ZAZZ)")]
        + HEADERS[name]
        + """
typedef void Context;
static __attribute__((noinline)) size_t decode(Context *ctx, const uint8_t *src,
                                              size_t size, uint8_t *dst, size_t cap) {
    return """
        + CALLS[name]
        + ";\n}\n\n"
        + original[original.index("enum { VERIFY") :]
    )
    source = source.replace("    Context *ctx = prepare();", "").replace(
        "    release(ctx);", ""
    )
    source = source.replace("!ctx || !out", "!out")
    if name != "ios":
        return source.replace("decode(ctx,", "decode(NULL,")
    for old, new in [
        (
            "out[i] = make_slot(cap, dst);",
            """out[i].base = make_vector(cap, &out[i].data);
        out[i].observed = SIZE_MAX;
        if (dst || (uintptr_t)out[i].data % 64) return 3;""",
        ),
        (
            "decode(ctx, input.data, size, out[count]",
            "decode(out[count].base, input.data, size, out[count]",
        ),
        (
            "decode(ctx, input.data, size, out[i]",
            "decode(out[i].base, input.data, size, out[i]",
        ),
        (
            "intact(out[i], cap, dst)",
            "valid_vector(out[i].base, out[i].data, cap, blank ? cap : n)",
        ),
        ("free(out[i].base)", "release_vector(out[i].base)"),
    ]:
        if source.count(old) != 1:
            raise ValueError(old)
        source = source.replace(old, new)
    return source


if __name__ == "__main__":
    print(driver(sys.argv[1]))
