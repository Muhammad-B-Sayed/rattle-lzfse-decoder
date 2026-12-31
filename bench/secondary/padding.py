"""Separate match behavior from an extra check on eight unused input bytes."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path

from bench.development import load, pin
from bench.requests import digest, packet, validate
from bench.secondary.history import fixtures
from oracle.apple import load_lib, ref_decode
from oracle.phase4.windows import PREFIX


def variants(stream):
    parts = stream.split(PREFIX)
    if len(parts) != 3:
        raise ValueError("expected exactly one command prefix in each block")
    for first in (True, False):
        for last in (True, False):
            yield (
                f"{int(first)}{int(last)}",
                (
                    parts[0]
                    + (PREFIX if first else bytes(8))
                    + parts[1]
                    + (PREFIX if last else bytes(8))
                    + parts[2]
                ),
            )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("field", type=Path)
    parser.add_argument("native", type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle profile")
    answers = load(args.field / "cross-block.json")
    hashes = load(args.field / "inventory.json")["programs"]
    paths = {
        k: args.native / k for k in ("seven-gcc", "seven-clang", "apple-clang", "crush-clang-rustc")
    }
    paths["avx2"] = Path("bazel-bin/probe/timing/avx2")
    apple = load_lib()
    report = {}
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        path = Path(tmp) / "request"
        for name, stream, want in fixtures():
            row = {}
            for label, src in variants(stream):
                if ref_decode(apple, src, len(want)) != want:
                    raise ValueError("Apple disagrees")
                blob = packet(src, want, 3)
                path.write_bytes(blob)
                h = digest(path)
                result = {}
                for key, exe in paths.items():
                    if digest(exe) != hashes[key]:
                        raise ValueError("program changed")
                    proc = subprocess.run(
                        [exe, path],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        timeout=15,
                        check=False,
                    )
                    if (
                        digest(path) != h
                        or proc.stderr
                        or proc.returncode not in (0, 4)
                        or (proc.returncode and proc.stdout)
                    ):
                        raise ValueError("different input or unexpected driver failure")
                    if proc.returncode == 0:
                        validate(proc.stdout, blob)
                    if key == "avx2" and proc.returncode:
                        raise ValueError("Rattle mismatch")
                    result[key] = proc.returncode
                if label == "11" and (
                    h != answers[name]["request"]
                    or any(status != answers[name]["status"][key] for key, status in result.items())
                ):
                    raise ValueError("different original check")
                row[label] = {"request": h, "status": result}
            report[name] = row
    pin(args.field / "padding.json", report)
    for prefix in ("v1", "v2"):
        for label in ("11", "10", "01", "00"):
            print(
                prefix,
                label,
                {
                    k: sum(
                        row[label]["status"][k] == 0
                        for case, row in report.items()
                        if case.startswith(prefix)
                    )
                    for k in paths
                },
            )


if __name__ == "__main__":
    main()
