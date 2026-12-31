"""Prepare the 33-engine review packet without timing or reading reserved data."""

import argparse
from hashlib import sha256
from itertools import chain
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from types import SimpleNamespace

from bench.calibration import decide
from bench.development import SPLIT, load, pin, replay
from bench.remaining.field import inventory
from bench.remaining.review import completed, intake
from bench.requests import Mode, digest, packet, validate
from bench.reserved import clock
from bench.secondary.extended import resolved
from bench.sources.partition import BASE
from bench.statistics.field import fingerprint
from bench.statistics.score import GRID, N

# Receipts from the original proof, admission and completed selection, kept separately.
PROOF = "5c72c1dd461507beef2fbd6f8e55984e14a6f2982fd2ac151d14a08350db1662"
ADMISSION = "a24cef279f5e01ca5d453f1af44d01dd46e502dce69ff7c39e18f735be8d70c5"
REPLAY = "c77b8dd75fe19f8bb6211566f4924f9f2f756f7fb401ceec1dd4ed8861fc5299"
RECHECK = "e1d8c5458cf835321c22ee0751b960a2ca42b5333d3b0af74d2edeb98444ac1f"
CALLS = 4
PASSES = {"integration": 1, "final": N}


def request(base, files, records, family, mode):
    raw = (base / "sources" / files[family]).read_bytes()
    src = (base / "apple-pool" / (family + ".lzfse")).read_bytes()
    info = records[family]
    if (sha256(raw).hexdigest(), sha256(src).hexdigest()) != (
        info["raw_sha256"], info["sha256"]
    ):
        raise ValueError("input digest changed")
    return packet(src, raw, CALLS if mode == Mode.WARM else 1, mode=mode)


def loaded(drivers, blob):
    """Observe the Linux loader during a separate, untimed development decode."""
    if blob[:5] != b"LBT1\x00":
        raise ValueError("use a verification packet")
    libraries = {}
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        path = Path(tmp) / "request"
        path.write_bytes(blob)
        for key, (exe, expected) in sorted(drivers.items()):
            if digest(exe) != expected:
                raise ValueError("changed driver")
            trace = Path(tmp) / key
            run = subprocess.run(
                [exe, path], stdin=subprocess.DEVNULL, capture_output=True,
                timeout=60, check=True,
                env=dict(os.environ, LD_DEBUG="libs", LD_DEBUG_OUTPUT=str(trace)),
            )
            if run.stderr or digest(path) != sha256(blob).hexdigest():
                raise ValueError(f"failed loader check for {key}")
            validate(run.stdout, blob)
            names = set()
            for log in trace.parent.glob(trace.name + ".*"):
                names.update(re.findall(r"calling init: (\S+)", log.read_text()))
            if not names and key not in {"avx512", "apfs-go", "hfsplus-go"}:
                raise ValueError(f"missing loader trace for {key}")
            libraries[key] = sorted(names)
    return libraries


def dependencies(work, libraries, support):
    """Include the VM launchers, managed code and runtime files outside the ELF trace."""
    dotnet = Path("/usr/bin/dotnet")
    java = work / "deps/jre/usr/lib/jvm/java-21-openjdk-amd64"
    paths = {dotnet, Path("/bin/bash"), java / "bin/java", Path(sys.executable)}
    paths.update(Path(p) for names in libraries.values() for p in names)
    paths.update(work / p for p in support)
    for root in (dotnet.resolve().parent / "shared", dotnet.resolve().parent / "host",
                 java / "lib", java / "conf"):
        if not root.is_dir():
            raise ValueError("missing runtime")
        paths.update(p for p in root.rglob("*") if p.is_file())
    hashes = {str(p): digest(p) for p in sorted(paths)}
    if any(hashes[str(work / p)] != h for p, h in support.items()):
        raise ValueError("changed supporting code")
    return hashes


def controller():
    # Include imported helpers. Do not bind the plan to machine-specific paths.
    return {str(p): digest(p) for p in sorted(Path("bench").rglob("*.py"))}


def calibrations(folder, programs, development):
    result = {}
    for count in (1, 2, CALLS):
        current = folder / str(count)
        samples = chain(replay(current, "blank", 100, count, development, programs),
                        replay(current, "calibration", 30, count, development, programs))
        decision = decide(samples, programs, development)
        path = current / "calibration.json"
        if decision != load(path) or decision["passed"] != (count == CALLS):
            raise ValueError("wrong calibration or batch size")
        result[str(count)] = digest(path)
    return result


def prepare(base, proof_dir):
    clock_policy = clock.isolate()
    work = base / "remaining"
    folder = work / "all"
    proof = proof_dir / "verified.json"
    if (digest(proof), digest(folder / "crosscheck.json"), digest(folder / "rechecked.json")) != (
        PROOF, REPLAY, RECHECK
    ):
        raise ValueError("unexpected proof or development evidence")
    args = SimpleNamespace(base=base, field=proof_dir / "field-90", work=work)
    development, files, records, drivers, meta = inventory(args)
    resolved(folder, meta)
    evidence = intake(folder, proof, ADMISSION)
    completed(folder, *evidence)
    calibration = calibrations(folder, drivers, development)
    chosen = load(folder / "crosscheck.json")["chosen"]
    selected = {key: drivers[key] for key in chosen.values()}
    libraries = loaded(selected, request(base, files, records, development[0], Mode.VERIFY))
    splits = load(BASE / "partition.json")["splits"]
    if splits["development"] != development or digest(BASE / "partition.json") != SPLIT:
        raise ValueError("wrong source partition")
    proposal = {
        "clock_policy": clock_policy,
        "proof": PROOF, "implementation": load(proof)["revision"],
        "admission": ADMISSION, "replay": REPLAY, "recheck": RECHECK,
        "inventory": meta, "chosen": chosen, "split": SPLIT,
        "raw": evidence[2], "encoded": evidence[3],
        "integration": splits["integration"],
        "files": {f: CALLS for f in splits["final"]},
        "passes": PASSES, "thresholds": list(GRID), "calibration": calibration,
        "program_paths": {k: str(p) for k, (p, _) in selected.items()},
        "libraries": libraries,
        "dependencies": dependencies(work, libraries, meta["support_files"]),
        "controller": controller(), "python": sys.version,
    }
    return proposal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("base", "proof_dir", "out"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle profile")
    result = prepare(args.base.resolve(), args.proof_dir)
    pin(args.out, result)
    print("Review proposal only", fingerprint(result))


if __name__ == "__main__":
    main()
