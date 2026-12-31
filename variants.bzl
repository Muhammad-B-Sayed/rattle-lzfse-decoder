"""Each wide program has a fixed processor and a separate proof graph."""

VARIANTS = [
    struct(tag = "avx2", processor = "x86-64-v3"),
    struct(tag = "avx512", processor = "x86-64-v4+vbmi2+vnni+vpopcntdq"),
]
