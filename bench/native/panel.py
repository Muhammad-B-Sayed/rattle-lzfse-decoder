"""One entry per actual decoder. Compiler, version and wrapper choices stay together."""

RATTLE = frozenset({"scalar", "avx2", "avx512"})
NATIVE = {f"{name}-{cc}" for name in ("apple", "ex", "ex-status", "zazz", "crush")
          for cc in ("gcc", "clang")} | {"rust-rustc", "ferro2-rustc"}
EXTENDED = NATIVE | {"compcol-rustc", "crushhead-gcc", "crushhead-clang"} | {
    f"{name}-{cc}-rustc" for name in ("crush", "crushhead") for cc in ("gcc", "clang")}
FIELD = EXTENDED | {
    "anay-rustc", "verg-rustc", "nabil-comments-rustc", "ferro1-rustc",
    "keramics-rustc", "kerhead-rustc", "seven-gcc", "seven-clang",
}
ENGINES = {
    "apple": ("apple",),
    "compcol": ("compcol",),
    "crush": ("crush", "crushhead"),
    "ex": ("ex",),
    "ferrosys": ("ferro1", "ferro2"),
    "keramics": ("keramics", "kerhead"),
    "lzfse_rust": ("rust", "anay", "verg", "nabil"),
    "seven": ("seven",),
    "zazz": ("zazz",),
}
BY_SOURCE = {src: family for family, sources in ENGINES.items() for src in sources}


def engine(key):
    if key in RATTLE:
        return "rattle"
    if key not in FIELD:
        raise ValueError(f"unregistered configuration {key}")
    return BY_SOURCE[key.split("-", 1)[0]]


def native_set(args):
    if getattr(args, "field", False):
        return FIELD
    return EXTENDED if args.extended else NATIVE


def panel_args(parser):
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--extended", action="store_true")
    group.add_argument("--field", action="store_true", help="all 27 native configurations")
