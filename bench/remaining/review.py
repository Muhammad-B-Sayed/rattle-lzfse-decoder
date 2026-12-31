"""Read-only evidence checks for the 68 builds, before and after development timing."""

import argparse
import os
from pathlib import Path

from bench.development import load, locked_inputs
from bench.remaining.roster import (
    GROUPS,
    RIVALS,
    check_pool,
    check_roster,
    verify_replay,
)
from bench.requests import digest
from bench.secondary.crosscheck import check
from bench.statistics.score import N, radius


def intake(folder, proof, expected):
    inv = load(folder / "inventory.json")
    check_roster(inv)
    files, pool, _, a, b = locked_inputs()
    if inv["families"] != files:
        raise ValueError("wrong development split")
    ready = load(folder / "ready.json")
    if digest(folder / "ready.json") != expected:
        raise ValueError("different admission record")
    required = {
        "inventory.json",
        "qualified.json",
        "formats.json",
        "cross-block.json",
        "loops.json",
    }
    if set(ready) != required or any(digest(folder / p) != h for p, h in ready.items()):
        raise ValueError("changed admission inputs")
    check_pool(load(folder / "qualified.json"), inv["programs"], pool, a, b)
    original = load(proof)
    if (
        original["formal_records"] != 5
        or len(original["programs"]) != 30
        or any(inv["programs"].get(k) != v for k, v in original["programs"].items())
    ):
        raise ValueError("wrong original programs")
    for filename, h in inv["support_files"].items():
        if digest(folder.parent / filename) != h:
            raise ValueError(f"changed support file {filename}")
    print(
        f"Verified {len(GROUPS)} builds, {len(RIVALS)} rivals and {len(GROUPS) * len(pool)} qualification records"
    )
    print(
        f"Strict joint win count for the proposed review field: {N // 2 + radius(len(RIVALS)) + 1} out of {N}"
    )
    return inv, pool, a, b


def completed(folder, inv, pool, a, b):
    base = folder.parent.parent
    replay = load(folder / "crosscheck.json")
    summary = load(folder / "summary.json")
    if summary["qualification"] != digest(folder / "ready.json"):
        raise ValueError("changed qualification")
    if replay != check(folder, base / "sources", base / "apple-pool"):
        raise ValueError("replay mismatch")
    verify_replay(inv, summary, replay, load(folder / "rechecked.json"), pool, a, b)
    print("All paired development records agree. No release decision made.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("proof", type=Path)
    parser.add_argument("admission_sha256")
    parser.add_argument("--completed", action="store_true")
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the host gate")
    evidence = intake(args.folder, args.proof, args.admission_sha256)
    if args.completed:
        completed(args.folder, *evidence)
