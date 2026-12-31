"""Untimed explanation for a Rust slot failure. Never use this binary for a speed."""

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from bench.development import load, pin
from bench.native.build import HERE
from bench.requests import digest
from bench.secondary.panel import Pool

MARKER = "    if let Some(slot) = &warmup {"
TRACE = """    if mode != VERIFY {return Err(3);}
    for slot in warmup.iter().chain(out.iter()) {
        eprintln!("{} {} {} {}", slot.buf.capacity(), slot.buf.as_ptr().addr()!=slot.address,
                   slot.buf.as_slice()==raw, slot.buf.len());
    }
"""


def build(root, native):
    original = native / "rust-app"
    (row,) = [
        json.loads(line)
        for line in (native / "builds.jsonl").read_text().splitlines()
        if json.loads(line)["key"] == "rust-rustc"
    ]
    if digest(original / "driver.rs") != row["adapter"] or digest(HERE / "driver.rs") != row["adapter"]:
        raise ValueError("different Rust driver")
    work = root / "rust-app"
    work.mkdir()
    for name, key in (("Cargo.lock", "lock"), ("Cargo.toml", "config")):
        if digest(original / name) != row[key]:
            raise ValueError("different Rust build manifest")
        shutil.copyfile(original / name, work / name)
    (root / "sources").symlink_to((native / "sources").resolve(), target_is_directory=True)
    code = (original / "driver.rs").read_text()
    if code.count(MARKER) != 1:
        raise ValueError("changed driver layout")
    (work / "driver.rs").write_text(code.replace(MARKER, TRACE + MARKER))
    env = os.environ.copy()
    for var in ("CARGO_ENCODED_RUSTFLAGS", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER"):
        env.pop(var, None)
    env.update(CARGO_TARGET_DIR=str(work / "target"), RUSTFLAGS=row["flags"])
    with (root / "diagnostic.log").open("xb") as log:
        subprocess.run(
            ["cargo", "build", "--frozen", "--release", "--features", "rust"],
            cwd=work,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    return work / "target/release/lbt"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("field", "raw", "packets", "native", "out", "dest"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle profile")
    args.kind = "buffers"
    pool = Pool(args)
    if load(args.out / "run.json") != pool.meta:
        raise ValueError("buffer evidence changed")
    dest = args.dest.resolve()
    dest.mkdir()
    exe = build(dest, args.native)
    observations = []
    with (pool.out / "cases.jsonl").open() as rows, tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        path = Path(tmp) / "request"
        for original in map(json.loads, rows):
            if original["key"] != "rust-rustc":
                continue
            family = original["family"]
            spare = original["spare"]
            blob = pool.request(family, spare=spare, src=original["src"])
            path.write_bytes(blob)
            if digest(path) != original["request"]:
                raise ValueError("different request")
            child = subprocess.run(
                [exe, path], stdin=subprocess.DEVNULL, capture_output=True, timeout=45, check=False
            )
            if child.returncode != original["status"] or digest(path) != original["request"]:
                raise ValueError("diagnostic does not reproduce the original outcome")
            n = pool.records[family]["raw_bytes"]
            cap = 2 * n + 64 if spare is None else n + spare
            slots = []
            for row in child.stderr.decode().splitlines():
                actual, moved, exact, length = row.split()
                if exact != "true" or int(length) != n or moved not in ("true", "false"):
                    raise ValueError("different output")
                slots.append({"capacity": int(actual), "moved": moved == "true"})
            if len(slots) != 2 or (
                any(r["moved"] or r["capacity"] != cap for r in slots) != (child.returncode == 4)
            ):
                raise ValueError("unexplained slot failure")
            observations.append(
                {
                    "family": family,
                    "spare": spare,
                    "src": original["src"],
                    "n": n,
                    "original": cap,
                    "slots": slots,
                }
            )
    if len(observations) != 132:
        raise ValueError("missing buffer cases")
    pin(
        dest / "growth.json",
        {"binary": digest(exe), "source": digest(Path(__file__)), "cases": observations},
    )
    for spare in (None, 64):
        trials = [r for r in observations if r["spare"] == spare]
        print(
            "spare",
            spare,
            len(trials),
            "requests, timed-slot growth",
            sum(t["slots"][1]["capacity"] > t["original"] for t in trials),
        )


if __name__ == "__main__":
    main()
