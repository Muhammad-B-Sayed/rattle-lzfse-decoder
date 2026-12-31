"""Qualify private comparison builds without changing the development registry."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from bench.development import load, pin
from bench.native.audit import inspect
from bench.native.build import HERE, LOCK, unpack, version
from bench.qualify import qualify
from bench.requests import digest

# These values are the standard zlib status and flush values used by OTEZIP.
OTE = """
#include "src/include/otezip/zstream.h"
enum { Z_OK = 0, Z_STREAM_END = 1, Z_DATA_ERROR = -3, Z_MEM_ERROR = -4, Z_BUF_ERROR = -5, Z_FINISH = 4 };
{readers}
#include "src/lib/lzfse.inc.c"
typedef int Context;
static Context *prepare(void) { static Context dummy; return &dummy; }
static void release(Context *ctx) { (void)ctx; }
static __attribute__((noinline)) size_t decode(Context *ctx, const uint8_t *src,
                                              size_t size, uint8_t *dst, size_t cap) {
    (void)ctx;
    z_stream stream = { .next_in = src, .avail_in = size, .next_out = dst, .avail_out = cap };
    if (otezip_lzfse_decode_init(&stream) != Z_OK) return SIZE_MAX;
    int ret = otezip_lzfse_decode(&stream, Z_FINISH);
    int done = otezip_lzfse_decode_end(&stream);
    return ret == Z_STREAM_END && done == Z_OK && stream.avail_in == 0 ? stream.total_out : SIZE_MAX;
}

"""


def adapter(src, key):
    text = (HERE / "driver.c").read_text()
    if key == "ote":
        upstream = (src / "src/lib/otezip.c").read_text()
        readers = upstream[
            upstream.index("static uint16_t otezip_rd16(") : upstream.index("static void otezip_wr16(")
        ]
        return (
            text[: text.index("#if defined(ZAZZ)")]
            + OTE.replace("{readers}", readers)
            + text[text.index("enum { VERIFY") :]
        )
    if key == "cgo-status":
        call = "return lzfse_decode_buffer(dst, cap, src, size, ctx);"
        if text.count(call) != 1:
            raise ValueError("C driver changed")
        text = text.replace('#include "lzfse.h"', '#include "lzfse.h"\n#include "lzfse_internal.h"')
        text = text.replace(
            call,
            "lzfse_decode_result r = lzfse_decode_buffer_status(dst, cap, src, size, ctx);\n"
            "    return r.status == LZFSE_STATUS_OK ? r.written : SIZE_MAX;",
        )
    return text


def compile_drivers(cache, dest):
    sources = {r["id"]: r for r in load(LOCK)["records"]}
    programs = {}
    builds = {}
    for source, variants in [("cgo", ["cgo", "cgo-status"]), ("ote", ["ote"])]:
        record = sources[source]
        src = unpack(cache, dest, record)
        objects = (
            []
            if source == "ote"
            else ["lzfse_decode.c", "lzfse_decode_base.c", "lzfse_fse.c", "lzvn_decode_base.c"]
        )
        for name in variants:
            driver = dest / (name + ".c")
            driver.write_text(adapter(src, name))
            for cc in ("gcc", "clang"):
                key = name + "-" + cc
                path = dest / key
                cmd = [
                    cc,
                    "-std=gnu11",
                    "-O3",
                    "-march=native",
                    "-DNDEBUG",
                    "-flto",
                    "-fno-strict-aliasing",
                ]
                if cc == "clang":
                    cmd.append("-fuse-ld=lld")
                cmd += ["-I.", str(driver), *objects, "-o", str(path)]
                with (dest / (key + ".log")).open("xb") as log:
                    subprocess.run(cmd, cwd=src, stdout=log, stderr=subprocess.STDOUT, check=True)
                asm = subprocess.check_output(
                    ["objdump", "-Cd", "-Mintel", "--no-show-raw-insn", path], text=True
                )
                (dest / (key + ".asm")).write_text(asm)
                entry = {
                    "compiler": version(cc),
                    "revision": record["revision"],
                    "source": source,
                    "archive": record["sha256"],
                    "command": cmd,
                    "adapter": digest(driver),
                    "binary": digest(path),
                }
                try:
                    entry["audit"] = inspect(key, asm)
                except ValueError as exc:
                    entry["audit_error"] = str(exc)
                builds[key] = entry
                programs[key] = (path, entry["binary"], None)
                print(key, entry.get("audit_error", "loop check passed"), flush=True)
    pin(dest / "builds.json", builds)
    return programs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("cache", "raw", "packets", "dest"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("run under the rattle gate")
    root = args.dest.resolve()
    root.mkdir()
    programs = compile_drivers(args.cache, root)
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        result = qualify(args.raw, args.packets, Path(tmp) / "request", programs)
    for key, (exe, h, _) in programs.items():
        if digest(exe) != h:
            raise ValueError("binary changed")
        row = result["programs"][key]
        print(key, len(row["passed"]), "passed", len(row["errors"]), "failed")
    pin(root / "qualified.json", result)
    if any(v["errors"] for v in result["programs"].values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
