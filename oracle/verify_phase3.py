#!/usr/bin/env python3
"""Reproduce the verification driver review. Run under one rattle coordination gate."""

import argparse
import filecmp
import json
from pathlib import Path
import subprocess
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oracle.apple import HERE
from oracle.checks import run_trial
from oracle.fse_cases import frame, samples
from oracle.fse_model import evaluate
from oracle.framing import EOS
from oracle.phase3 import extra_checks
from oracle.test_controls import FAULTS, CONFLICTS
from oracle.verify_driver import flipped

DOUBLE = HERE / "test_fse_candidate.py"
ROOT = HERE.parent


def run(binary, status, *options):
    proc = subprocess.run(
        [sys.executable, "-B", HERE / "run_diff.py", "--candidate", binary, "--timeout", "40", *options],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    if proc.returncode != status or proc.stderr:
        raise RuntimeError(f"exit={proc.returncode}: {proc.stderr[-600:]} {proc.stdout[-1300:]}")
    head, *failures, result = map(json.loads, proc.stdout.splitlines())
    if head["phase"] != "3" or len(failures) != result["summary"]["mismatches"]:
        raise RuntimeError("invalid verification report")
    return failures, result


def check_failure(binary, key, expected):
    failures, _ = run(binary, 1)
    if len(failures) != 1 or failures[0]["trial"] != key or failures[0]["failure"] != expected:
        raise RuntimeError(f"wrong control result, expected {key} {expected}, got {failures}")
    print("Rejected", key, expected, flush=True)


def corrupt_record(binary, folder, mode, stream, index):
    wrapper = folder / "record"
    wrapper.write_text(f"""#!{sys.executable}
import sys, subprocess
from pathlib import Path
args = sys.argv[1:]
target = (len(args)>=2 and args[0] == {mode!r} and Path(args[1]).is_file()
          and Path(args[1]).read_bytes() == {stream!r})
# A capped write must reach the candidate as an I/O error, even through this wrapper.
proc = subprocess.run([{str(binary)!r}, *args], stdout=subprocess.PIPE if target else None,
                      restore_signals=False)
if target and proc.stdout:
    data = bytearray(proc.stdout)
    starts = [i+1 for i in range(len(data)-2) if data[i:i+3]==b"\\nF "]
    pos = starts[{index}-1]+2 if {index} else len(data)-2
    data[pos] ^= 1
    sys.stdout.buffer.write(data)
sys.exit(proc.returncode)
""")
    wrapper.chmod(0o700)
    return wrapper


def check_late_writes(binary, folder, data):
    """An unrelated mutation must preserve the native program's failed-write behavior."""
    trials = [t for t in extra_checks("batches", data, evaluate(data)) if t.layout == "later-write"]
    if {t.label for t in trials} != {"fse-tables.later-write", "lmd-stream.later-write"}:
        raise RuntimeError("missing late-write control")
    other = frame() + EOS
    wrappers = flipped(binary, folder, other, 3), corrupt_record(binary, folder, "lmd-stream", other, 0)
    for trial in trials:
        run_trial(binary, data, trial, 40)
        for wrapper in wrappers:
            run_trial(wrapper, data, trial, 40)
    for wrapper in wrappers:
        wrapper.unlink()
    print("Both mutation wrappers preserved both late-write errors", flush=True)


def negative(binary, folder, starter):
    check_failure(starter, "end/decode", "missing-output")
    packets = {key: data for key, data, _, _ in samples() if key in ("batches", "batches-ok")}
    check_late_writes(binary, folder, packets["batches"])
    for data, pos, label in [
        (b"bvx-\x01\0\0\0Abvx$", 0, "one"),
        (bytes.fromhex("6276786e 08000000 0c000000 98026162 0600000000000000 62767824"), 7, "vn.overlap"),
        (frame() + EOS, 3, "constant"),
        (packets["batches-ok"], 11, "batches-ok"),
    ]:
        wrapper = flipped(binary, folder, data, pos)
        check_failure(wrapper, label + "/decode", "bytes byte=" + str(pos))
        wrapper.unlink()
    for mode in ("fse-tables", "lmd-stream"):
        for label, stream, index in (("constant", frame() + EOS, 0), ("batches", packets["batches"], 1)):
            wrapper = corrupt_record(binary, folder, mode, stream, index)
            check_failure(wrapper, label + "/" + mode, f"record batch={index}")
            wrapper.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, default=DOUBLE)
    parser.add_argument("--starter", type=Path, required=True)
    args = parser.parse_args()
    binary = args.candidate.resolve(strict=True)
    print("Subject:", "test double" if binary.samefile(DOUBLE) else "external binary", flush=True)
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        subprocess.run(["bash", "oracle/check_fse_tables.sh"], cwd=ROOT, check=True)
        subprocess.run(
            [sys.executable, "-B", "-m", "unittest", "-v", "oracle.test_controls", "oracle.test_phase3"],
            cwd=ROOT,
            check=True,
        )
        print(f"Retained {len(FAULTS)} isolated faults and {len(CONFLICTS)} order controls", flush=True)
        negative(binary, folder, args.starter.resolve(strict=True))
        _, clean = run(binary, 0, "--report", folder / "first")
        print("Full first pass", json.dumps(clean, sort_keys=True), flush=True)
        _, repeat = run(binary, 0, "--phase", "3", "--report", folder / "second")
        if repeat != clean or not filecmp.cmp(folder / "first", folder / "second", shallow=False):
            raise RuntimeError("full evidence changed on repeat")
        print("Default and explicit Phase 3 evidence match byte for byte.", flush=True)


if __name__ == "__main__":
    main()
