#!/usr/bin/env python3
"""Reproducible Phase 2 controls. Call inside one coordinator run."""
import argparse
import filecmp
import json
from pathlib import Path
import subprocess
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oracle.apple import HERE, MANIFEST
from oracle.test_controls import CONFLICTS, DOUBLE, FAULTS

ROOT = HERE.parent


def run(binary, expected_status, *args):
    if "--phase" not in args:
        args = ("--phase", "2", *args)
    proc = subprocess.run([sys.executable, "-B", HERE / "run_diff.py", "--candidate", binary, *args],
                          cwd=ROOT, capture_output=True, text=True)
    if proc.returncode != expected_status or proc.stderr:
        raise RuntimeError(f"exit={proc.returncode} {proc.stderr[-500:]} {proc.stdout[-1200:]}")
    header, *failures, summary = [json.loads(line) for line in proc.stdout.splitlines()]
    if header["inventory"] != MANIFEST["inventory"]:
        raise RuntimeError("unexpected inventory")
    return failures, summary


def require_failure(binary, case, reason):
    failures, summary = run(binary, 1)
    if len(failures) != 1 or failures[0]["trial"] != case or failures[0]["failure"] != reason:
        raise RuntimeError(f"wrong failure for {case}: {failures}")
    print(f"Correctly rejected {case} for {reason}", flush=True)


def flipped(binary, folder, target, position):
    """Preserve the target's successful exit, length and all diagnostics."""
    wrapper = folder / "flip"
    wrapper.write_text(f"""#!{sys.executable}
import subprocess, sys
from pathlib import Path
# Preserve the driver's ignored SIGXFSZ on file-size-limited trials.
code = subprocess.run([{str(binary)!r}, *sys.argv[1:]], restore_signals=False).returncode
if not code and sys.argv[1] == "decode":
    path = Path(sys.argv[3])
    if Path(sys.argv[2]).read_bytes() == {target!r}:
        with path.open("r+b") as f:
            f.seek({position})
            byte = f.read(1)[0]
            f.seek({position})
            f.write(bytes([byte ^ 1]))
sys.exit(code)
""")
    wrapper.chmod(0o700)
    return wrapper


def check_full_run(errors, full):
    actual = {entry["trial"]: entry["failure"] for entry in errors}
    expected = MANIFEST["full_rejections"]
    if (not actual or not full["full_only_unsupported"]
            or full["executed"] != MANIFEST["executions"]["full"]
            or actual != expected or len(actual) != len(errors)
            or len(errors) != full["summary"]["unsupported"]
            or len(errors) + full["summary"]["decoded"] != MANIFEST["counts"]["valid"]):
        raise RuntimeError(f"unexpected full-format result {full}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--starter", required=True, type=Path, help="Unmodified Day-0 executable")
    parser.add_argument("--candidate", type=Path, default=DOUBLE, help="Defaults to the Python test double")
    args = parser.parse_args()
    binary = args.candidate.resolve(strict=True)
    print("Subject:", "test double" if binary.samefile(DOUBLE) else "external binary", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        before, after = folder / "before", folder / "after"
        failures, clean = run(binary, 0, "--report", before)
        if failures or clean["summary"]["mismatches"]:
            raise RuntimeError("first run not clean")
        print("First clean pass", json.dumps(clean, sort_keys=True), flush=True)
        subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", "oracle.test_controls"],
                       cwd=ROOT, check=True)
        print(f"Checked {len(FAULTS)} isolated faults and {len(CONFLICTS)} order faults", flush=True)
        require_failure(args.starter.resolve(strict=True), "end/decode", "missing-output")
        # The last byte of the 8-byte result refers to a previous match byte.
        for target, position, trial in [
            (b"bvx-\x01\0\0\0Abvx$", 0, "one/decode"),
            (bytes.fromhex("6276786e 08000000 0c000000 98026162 0600000000000000 62767824"),
             7, "vn.overlap/decode"),
        ]:
            wrapper = flipped(binary, folder, target, position)
            require_failure(wrapper, trial, f"bytes byte={position}")
            wrapper.unlink()

        errors, full = run(binary, 1, "--phase", "2-full")
        check_full_run(errors, full)
        print(f"Full run rejected exactly {len(errors)} unsupported streams", flush=True)
        failures, repeat = run(binary, 0, "--phase", "2", "--report", after)
        if failures or repeat != clean or not filecmp.cmp(before, after, shallow=False):
            raise RuntimeError("clean run did not reproduce the complete evidence")
        print("Repeated Phase 2 reports match byte for byte.", flush=True)


if __name__ == "__main__":
    main()
