"""Yield the host between predetermined groups of complete passes."""

import argparse
import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace

from bench.calibration import decide
from bench.development import STAGES, pin, replay, run_pass
from bench.measure import Machine
from bench.remaining.field import inventory
from bench.requests import digest
from bench.secondary.extended import resolved


def next_block(root, keys, families, max_raw):
    """Replay completed blocks before admitting the next, including any rejected counts."""
    count = 1
    while (count + 1) * (2 * max_raw + 255) <= 128 << 20:
        directory = root / str(count)
        directory.mkdir(exist_ok=True)
        if any(directory.glob("*.partial")):
            raise ValueError("incomplete pass requires inspection")
        calibration = []
        for stage, n in STAGES.items():
            files = sorted(directory.glob(f"{stage}-*.jsonl"))
            expected = [directory / f"{stage}-{i:03}.jsonl" for i in range(n)]
            if files != expected[: len(files)]:
                raise ValueError("nonconsecutive records")
            if len(files) < n:
                if any(
                    list(directory.glob(f"{s}-*.jsonl"))
                    for s in list(STAGES)[list(STAGES).index(stage) + 1 :]
                ):
                    raise ValueError("future observations")
                step = 100 if stage == "blank" else 5
                if len(files) % step:
                    raise ValueError("interrupted block")
                return (
                    directory,
                    count,
                    stage,
                    range(len(files), min(n, len(files) + step)),
                )
            rows = replay(directory, stage, n, count, families, keys)
            if stage == "development":
                for _ in rows:
                    pass
                return None
            calibration.extend(rows)
            if stage == "calibration":
                decision = decide(calibration, keys, families)
                pin(directory / "calibration.json", decision)
                if not decision["passed"]:
                    if any(directory.glob("development-*")):
                        raise ValueError("uncalibrated observations")
                    break
        count *= 2
    raise ValueError("no common batch size within the buffer cap")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ["base", "field", "out"]:
        parser.add_argument(key, type=Path)
    args = parser.parse_args(namespace=SimpleNamespace())
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("run with the bench gate")
    args.work = args.base / "remaining"
    families, files, records, drivers, meta = inventory(args)
    resolved(args.out, meta)
    machine = Machine(6, args.native / "host")
    if json.loads(json.dumps(machine.identity())) != meta["machine"]:
        raise ValueError("changed machine")
    pin(
        args.out / "batches.json",
        {
            "controller": digest(Path(__file__)),
            "through": 5,
            "blank": 100,
            "ready": digest(args.out / "ready.json"),
        },
    )
    job = next_block(
        args.out, drivers, families, max(x["raw_bytes"] for x in records.values())
    )
    if job is None:
        print("All passes complete")
        return
    directory, count, stage, indices = job
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        for i in indices:
            run_pass(
                args,
                machine,
                drivers,
                families,
                files,
                records,
                directory,
                count,
                stage,
                i,
                Path(tmp) / "request",
            )
    if stage == "development" and indices.stop == STAGES[stage]:
        print("All passes complete")


if __name__ == "__main__":
    main()
