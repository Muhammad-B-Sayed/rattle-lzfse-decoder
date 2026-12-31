"""Build disposable copies of each LBT1 driver with a faulty middle call."""

import argparse
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

from bench.requests import packet, verify

# The byte at source offset 8 is also the selector. All test streams are a
# single 17-byte literal block. Only the second of three outputs is special.
# The validator, warmup and the first and last real calls are unchanged.
RT = """let mut i = 0usize;
        for slot in slots.as_mut_slice() {
            if i == 1 {
                let dst = slot.body()?;
                if source.len() != 29 || dst.len() < 17 { return Err(invalid()); }
                dst[..8].copy_from_slice(&source[8..16]);
                if source[8] != 1 { dst[8] = source[16]; }
                dst[9..17].copy_from_slice(&source[17..25]);
                slot.observed = if source[8] == 2 { 16 } else { 17 };
            } else {
                slot.observed = decode(source, slot.body()?);
            }
            i = if i == 0 { 1 } else { 2 };
        }"""

C = """if (i == 1 && mode == VERIFY && size == 29 && cap >= 17) {
                memcpy(out[i].data, input.data + 8, 8);
                if (input.data[8] != 1) out[i].data[8] = input.data[16];
                memcpy(out[i].data + 9, input.data + 17, 8);
                out[i].observed = input.data[8] == 2 ? 16 : 17;
            } else {
                out[i].observed = decode(ctx, input.data, size, out[i].data, cap);
            }"""

RS = """for (i, slot) in out.iter_mut().enumerate() {
            if i == 1 && mode == VERIFY {
                slot.buf[..8].copy_from_slice(&input[8..16]);
                if input[8] != 1 { slot.buf[8] = input[16]; }
                slot.buf[9..17].copy_from_slice(&input[17..25]);
                slot.buf.truncate(17);
                slot.observed = if input[8] == 2 { 16 } else { 17 };
            } else {
                slot.observed = decode(&mut ctx, input, &mut slot.buf);
            }
        }"""


def inject(src, dst, old, change):
    data = src.read_text()
    if data.count(old) != 1:
        raise ValueError(f"inspect changed call site in {src}")
    dst.write_text(data.replace(old, change))


def build(work, native):
    src = Path("probe/timing")
    shutil.copytree(src, work / "probe")
    target = work / "probe/src/main.rt"
    inject(target, target, """for slot in slots.as_mut_slice() {
            slot.observed = decode(source, slot.body()?);
        }""", RT)
    subprocess.run(["bazel", "build", f"//{work}/probe:scalar"], check=True)
    yield Path("bazel-bin") / work / "probe/scalar"

    driver = Path("bench/native")
    inject(driver / "driver.c", work / "control.c",
           "out[i].observed = decode(ctx, input.data, size, out[i].data, cap);", C)
    for line in (native / "builds.jsonl").read_text().splitlines():
        row = json.loads(line)
        if row["source"] != "apple":
            continue
        # Reconstruct the compiler arguments, never execute a recorded command.
        cc = row["key"].split("-")[-1]
        if cc not in ("gcc", "clang"):
            raise ValueError("unexpected compiler")
        folder = native / "sources/apple/src"
        exe = work / cc
        subprocess.run([cc, "-O3", "-flto", "-march=native", "-fno-strict-aliasing",
                        *(["-fuse-ld=lld"] if cc == "clang" else []),
                        "-I", folder, work / "control.c",
                        *(folder / (name + ".c") for name in
                          ("lzfse_decode", "lzfse_decode_base", "lzvn_decode_base", "lzfse_fse")),
                        "-o", exe], check=True)
        yield exe

    rust = work / "rust"
    rust.mkdir()
    shutil.copy(native / "rust-app/Cargo.toml", rust)
    shutil.copy(native / "rust-app/Cargo.lock", rust)
    (work / "sources").symlink_to((native / "sources").resolve(), target_is_directory=True)
    inject(driver / "driver.rs", rust / "driver.rs", """for slot in &mut out {
            slot.observed = decode(&mut ctx, input, &mut slot.buf);
        }""", RS)
    env = dict(os.environ, CARGO_TARGET_DIR=str((rust / "target").resolve()),
               RUSTFLAGS="-C target-cpu=native -C embed-bitcode=yes")
    subprocess.run(["cargo", "build", "--frozen", "--release", "--features", "rust"],
                   env=env, cwd=rust, check=True)
    yield rust / "target/release/lbt"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("native", type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle profile")
    Path("build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir="build", prefix="control_") as tmp:
        work = Path(tmp).resolve().relative_to(Path.cwd())
        passed = set()
        for exe in build(work, args.native):
            for selector, status in [(0, 0), (1, 4), (2, 4)]:
                raw = bytes([selector]) + bytes(range(1, 17))
                stream = b"bvx-" + struct.pack("<I", len(raw)) + raw + b"bvx$"
                verify(exe, work / "input", packet(stream, raw, 3), status)
            print(exe.name, "passed clean, rejected slot 1 missing byte 8 and length 16", flush=True)
            passed.add(exe.name)
        if passed != {"scalar", "gcc", "clang", "lbt"}:
            raise ValueError("incomplete controls")


if __name__ == "__main__":
    main()
