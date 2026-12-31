"""Check standalone decoder modules against the same C and Rust request loops."""

import argparse
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from bench.development import load, pin
from bench.native.audit import inspect
from bench.native.build import HERE, version
from bench.qualify import qualify
from bench.requests import digest
from bench.secondary.modules import prepare

SIMPLE = """
typedef int Context;
static Context *prepare(void) { static Context value; return &value; }
static void release(Context *ctx) { (void)ctx; }
"""
PRAX = """
#include "pr/lzfse.h"
typedef PrLzfseDecoder Context;
static Context *prepare(void) { return prLzfseDecoderCreate(); }
static void release(Context *ctx) { prLzfseDecoderDestroy(ctx); }
"""
GRAPH = """
#include <apfs/apfs.h>
#include <apfs/lzfse.h>
typedef void Context;
static Context *prepare(void) { return malloc(apfs_lzfse_scratch_size()); }
static void release(Context *ctx) { free(ctx); }
"""
BODIES = {
    "graphyx": """size_t n = 0;
    return apfs_lzfse_decode(src, size, dst, cap, &n, ctx) == APFS_ERR_OK ? n : SIZE_MAX;""",
    "prax": """prLzfseDecoderReset(ctx);
    PrLzfseRead result = {0};
    PrByteView input = {src, size};
    PrStatus status = prLzfseDecoderRead(ctx, input, true, dst, cap, &result);
    return status == PrStatus_Ok && result.progress == PrLzfseProgress_Done &&
        result.consumed == size ? result.written : SIZE_MAX;""",
    "xxfclib": """size_t n = 0;
    return xx_lzfse_decompress_memory(src, size, dst, cap, &n) ? n : SIZE_MAX;""",
    "bitten": "return bn_lzfse_decode(dst, cap, src, size);",
    "scion": "return mw_lzfse_decode(dst, cap, src, size);",
    "cloke": "return cloke_lzfse_decode(dst, cap, src, size);",
    "refract": "return (size_t)lzfse_decode(src, size, dst, cap);",
}
HEADERS = {
    "xxfclib": '#include "xxfclib/algo/lzfse/xx_lzfse.h"',
    "bitten": '#include "lzfse.h"',
    "scion": "size_t mw_lzfse_decode(uint8_t *, size_t, const uint8_t *, size_t);",
    "cloke": '#include "carreader.h"',
    "refract": "int64_t lzfse_decode(const uint8_t *, int64_t, uint8_t *, int64_t);",
}
INCLUDE = [
    "lib",
    "lib/core/include",
    "lib/core/cpp/include",
    "lib/coding/include",
    "lib/lzfse/include",
    "lib/core/backends/libc/include",
    "lib/core/backends/posix/include",
    "lib/core/platform/posix/include",
]
PR_FILES = [
    "lib/lzfse/src/lzfse.cpp",
    "lib/core/src/memory.cpp",
    "lib/core/src/assert.cpp",
    "lib/core/backends/libc/src/core_libc.cpp",
    "lib/core/backends/posix/src/core_posix_fail.cpp",
    "lib/core/backends/posix/src/core_posix_stack_trace.cpp",
]
XX_FILES = [
    "src/algo/lzfse/xx_lzfse.c",
    "src/memory/xx_memory.c",
    "src/memory/xx_memory_rt.c",
    "src/data/xx_data_raw.c",
    "src/global/xx_global.c",
    "src/global/platforms/xx_global_cpu.c",
    "src/global/platforms/xx_global_posix.c",
    "src/memory/platforms/xx_memory_posix.c",
    "src/memory/platforms/xx_memory_avx2.c",
    "src/memory/platforms/xx_memory_sse2.c",
]


def driver(name):
    template = (HERE / "driver.c").read_text()
    if name == "gaster":
        return template
    if name in ("prax", "graphyx"):
        context = PRAX if name == "prax" else GRAPH
    else:
        context = HEADERS[name] + "\n" + SIMPLE
    signature = template[
        template.index("static __attribute__((noinline)) size_t decode") : template.index(
            "#if defined(ZAZZ)", template.index("static __attribute__")
        )
    ]
    return (
        template[: template.index("#if defined(ZAZZ)")]
        + context
        + signature
        + "    "
        + BODIES[name]
        + "\n}\n\n"
        + template[template.index("enum { VERIFY") :]
    )


def commands(src, folder, name, cc):
    path = folder / (name + "-" + cc)
    wrapper = path.with_suffix(".c")
    wrapper.write_text(driver(name))
    flags = [
        "-march=native",
        "-O3",
        "-DNDEBUG",
        "-flto",
        "-fno-strict-aliasing",
        "-ffunction-sections",
        "-fdata-sections",
    ]
    linker = ["-Wl,--gc-sections"] + (["-fuse-ld=lld"] if cc == "clang" else [])
    if name == "prax":
        includes = ["-I" + x for x in INCLUDE]
        obj = path.with_suffix(".o")
        return [
            [cc, *flags, *includes, "-std=gnu11", "-c", str(wrapper), "-o", str(obj)],
            [
                "clang++" if cc == "clang" else "g++",
                *flags,
                *includes,
                "-std=c++23",
                *PR_FILES,
                str(obj),
                *linker,
                "-o",
                str(path),
            ],
        ]
    objects = {"xxfclib": XX_FILES, "graphyx": ["lzfse.c", "lzvn.c"]}.get(name, ["lzfse.c"])
    return [
        [
            cc,
            *flags,
            "-std=gnu11",
            "-I.",
            "-Iinclude",
            str(wrapper),
            *objects,
            *linker,
            "-pthread",
            "-o",
            str(path),
        ]
    ]


def rust_commands(src, folder):
    wrapper = folder / "ruvm-rustc.rs"
    # Same caller allocation, count and buffer checks as the other Rust slice decoders.
    original = (HERE / "driver.rs").read_text()
    call = original.index('#[cfg(feature = "rust")]\ntype Context')
    wrapper.write_text(
        original[:call]
        + """
mod lzfse;
type Context = ();
#[inline(never)]
fn decode(_: &mut Context, input: &[u8], out: &mut Vec<u8>) -> usize {
    lzfse::decode_buffer(input, out)
}
"""
        + original[original.index("fn stamp()") :]
    )
    shutil.copyfile(src / "lzfse.rs", folder / "lzfse.rs")
    return [
        [
            "rustc",
            "--edition=2024",
            "--crate-name=lbt",
            "-Copt-level=3",
            "-Ctarget-cpu=native",
            "-Clto=fat",
            "-Cembed-bitcode=yes",
            "-Ccodegen-units=1",
            str(wrapper),
            "-o",
            str(folder / "ruvm-rustc"),
        ]
    ]


def build(src, folder, selected):
    records = {}
    for name in selected:
        root = src / name
        for cc in ["rustc"] if name == "ruvm" else ["gcc", "clang"]:
            key = name + "-" + cc
            exe = folder / key
            steps = rust_commands(root, folder) if name == "ruvm" else commands(root, folder, name, cc)
            info = {"commands": steps, "compiler": version(steps[-1][0])}
            records[key] = info
            with (folder / (key + ".log")).open("xb") as log:
                for cmd in steps:
                    run = subprocess.run(
                        cmd, cwd=root, stdout=log, stderr=subprocess.STDOUT, check=False
                    )
                    if run.returncode:
                        info["build_error"] = run.returncode
                        break
            if "build_error" in info:
                print(key, "build failed", flush=True)
                continue
            info["binary"] = digest(exe)
            asm = subprocess.check_output(
                ["objdump", "-Cd", "-Mintel", "--no-show-raw-insn", exe], text=True
            )
            (folder / (key + ".asm")).write_text(asm)
            try:
                info["audit"] = inspect(key, asm)
            except (ValueError, IndexError) as exc:
                info["audit_error"] = str(exc)
            print(key, info.get("audit_error", "loop check passed"), flush=True)
    pin(folder / "builds.json", records)
    return {k: (folder / k, entry["binary"], None) for k, entry in records.items() if "binary" in entry}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("sources", "raw", "packets", "dest"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--only", nargs="+", choices=(*BODIES, "ruvm", "gaster"))
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle profile")
    selected = args.only or [*BODIES, "ruvm", "gaster"]
    src = args.sources.resolve()
    folder = args.dest.resolve()
    folder.mkdir()
    prepared = folder / "modules"
    prepare(src, prepared, selected, True)
    programs = build(prepared, folder, selected)
    if not programs:
        raise SystemExit(1)
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        result = qualify(args.raw, args.packets, Path(tmp) / "request", programs)
    for key, (path, h, _) in programs.items():
        if digest(path) != h:
            raise ValueError("binary changed")
        row = result["programs"][key]
        print(key, len(row["passed"]), "passed", len(row["errors"]), "failed")
    pin(folder / "qualified.json", result)
    if any(r["errors"] for r in result["programs"].values()) or any(
        "build_error" in e for e in load(folder / "builds.json").values()
    ):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
