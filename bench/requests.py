"""Common LBT1 packet and response checks for separate decoder processes."""

from contextlib import contextmanager
from enum import IntEnum
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile


class Mode(IntEnum):
    VERIFY = 0
    WARM = 1
    COLD = 2
    CLOCK_PAIR = 3
    BLANK = 4


def packet(stream, raw, count=1, *, mode=Mode.VERIFY, src=0, dst=0, capacity=None):
    mode = Mode(mode)
    cap = 2 * len(raw) + 64 if capacity is None else capacity
    slots = count + int(mode != Mode.COLD)
    if not (0 < len(stream) <= 8 << 20 and 0 < len(raw) <= 8 << 20
            and len(raw) <= cap <= (16 << 20) + 64 and 0 < count <= 65536
            and slots * (cap + 191) <= 128 << 20 and 0 <= src < 64 and 0 <= dst < 64
            and (mode != Mode.COLD or count == 1)):
        raise ValueError("request out of range")
    header = struct.pack("<4s4B4I", b"LBT1", mode, src, dst, 0, len(stream), len(raw), cap, count)
    return header + stream + raw


def digest(path):
    with Path(path).open("rb") as f:
        import hashlib
        return hashlib.file_digest(f, "sha256").hexdigest()


def validate(reply, request):
    _, mode, src, dst, _, _, _, cap, count = struct.unpack_from("<4s4B4I", request)
    match = re.fullmatch(rb"OK (0|[1-9][0-9]{0,19}) ([0-9]+) ([0-9]+) ([0-9]+) ([0-9]+)\n", reply)
    if not match:
        raise ValueError(f"bad reply {reply[:100]!r}")
    elapsed, *actual = map(int, match.groups())
    if actual != [src, dst, cap, count] or (elapsed == 0) != (mode == Mode.VERIFY):
        raise ValueError("different layout, call count or clock mode")
    return elapsed


def verify(exe, file, request, expected_exit=0):
    if request[:5] != b"LBT1\x00":
        raise ValueError("only untimed verification requests allowed")
    file.write_bytes(request)
    original = sha256(request).hexdigest()
    run = subprocess.run([exe, file], capture_output=True, timeout=45, stdin=subprocess.DEVNULL)
    if digest(file) != original:
        raise ValueError("changed request file")
    if run.returncode != expected_exit or run.stderr or (expected_exit and run.stdout):
        raise ValueError(f"{exe}: exit {run.returncode}, expected {expected_exit}, "
                         f"stdout {run.stdout[:80]!r}, stderr {run.stderr[:120]!r}")
    if not expected_exit:
        validate(run.stdout, request)


@contextmanager
def drivers(parser):
    """Resolve the explicit build inventory and verify CPU support before launching."""
    parser.add_argument("--rattle", action="store_true")
    parser.add_argument("--native", type=Path)
    parser.add_argument("--only", nargs="+")
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1" or not (args.rattle or args.native):
        parser.error("choose drivers and use the rattle gate")
    chosen = {}
    with tempfile.TemporaryDirectory() as directory:
        temp = Path(directory)
        host = temp / "host"
        subprocess.run(["gcc", "-O2", "-march=x86-64", "checks/host.c", "-o", host], check=True)
        subprocess.run([host, "wide"], check=True, stdout=subprocess.DEVNULL)
        if args.rattle:
            for name in ("scalar", "avx2", "avx512"):
                driver = Path("bazel-bin/probe/timing") / name
                chosen[name] = driver.resolve(), digest(f"{driver}.verdict"), None
        if args.native:
            records = json.loads(Path("bench/alternatives/decoders.json").read_text())["records"]
            sources = {r["id"]: r for r in records}
            for line in (args.native / "builds.jsonl").read_text().splitlines():
                row = json.loads(line)
                key = row["key"]
                source = sources[row["source"]]
                if key in chosen or not re.fullmatch("[a-z0-9-]+", key):
                    raise ValueError("duplicate or invalid build")
                if row["archive"] != source["sha256"] or row["revision"] != source["revision"]:
                    raise ValueError("unrecognized source " + key)
                chosen[key] = (args.native / key).resolve(), row["binary"], set(source["source_tags"])
        if args.only:
            if not set(args.only) <= chosen.keys() or len(set(args.only)) != len(args.only):
                raise ValueError("missing or repeated selection")
            chosen = {key: chosen[key] for key in args.only}
        if not chosen:
            raise ValueError("no programs")
        for key, (exe, expected, _) in chosen.items():
            if digest(exe) != expected:
                raise ValueError("changed executable " + key)
        yield args, temp / "request", chosen
        for key, (exe, expected, _) in chosen.items():
            if digest(exe) != expected:
                raise ValueError("changed executable " + key)
