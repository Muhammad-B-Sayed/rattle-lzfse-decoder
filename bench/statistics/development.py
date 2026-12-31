"""Replay one complete development run. Never score a partial or held-out set."""

import argparse
from collections import defaultdict
import json
from math import exp, fsum, log, prod
import os
from pathlib import Path

from bench.calibration import decide, median2
from bench.development import SPLIT, load, locked_inputs, replay
from bench.native.panel import EXTENDED, FIELD, NATIVE, RATTLE, engine
from bench.requests import digest
from oracle.framing import inspect


def profile(folder, families, records):
    rows = {}
    for family in families:
        path = folder / (family + ".lzfse")
        entry = records[family]
        if digest(path) != entry["sha256"]:
            raise ValueError("wrong input")
        frames, error = inspect(path.read_bytes())
        if (error or frames[-1].tag != "bvx$" or any(f.tag != "bvx2" for f in frames[:-1])
                or sum(f.raw for f in frames) != entry["raw_bytes"]):
            raise ValueError("unexpected development framing")
        rows[family] = dict(blocks=len(frames)-1, raw=entry["raw_bytes"], encoded=entry["bytes"],
                            literal_symbols=sum(f.fields[3] for f in frames[:-1]),
                            commands=sum(f.fields[4] for f in frames[:-1]))
    return rows


def describe(rows, keys, files, count, selection):
    times = defaultdict(list)
    for mode, key, family, ns in rows:
        if (mode != "WARM" or key not in keys or family not in files
                or type(ns) is not int or ns <= 0):
            raise ValueError("wrong observation")
        times[key, family].append(ns)
    results, products = {}, {}
    for key in sorted(keys):
        costs = []
        per_file = {}
        for family, info in files.items():
            values = sorted(times[key, family])
            if len(values) != 30:
                raise ValueError("expected thirty observations per cell")
            costs.extend(log(ns / (count * info["raw"])) for ns in values)
            median = median2(values) / 2
            per_file[family] = dict(batch_median_ns=median, batch_p95_ns=values[28],
                                    call_median_ns=median / count,
                                    median_MB_per_s=1000 * count * info["raw"] / median)
        # Every candidate uses the same files and call counts. The
        # denominator is common, so an integer product decides exact ties.
        products[key] = prod(ns for family in files for ns in times[key, family])
        results[key] = dict(files=per_file, geometric_ns_per_byte=exp(fsum(costs) / len(costs)))
    result = dict(calls=count, files=files, builds=results)
    if selection:
        result["chosen"] = {
            group: min((k for k in keys if engine(k) == group), key=lambda k: (products[k], k))
            for group in sorted(set(map(engine, keys)))}
    return result


def analyze(root, packets, selection):
    meta = load(root / "run.json")
    families, _, records, raw_hash, packed_hash = locked_inputs()
    keys = sorted(meta["programs"])
    if (meta["families"] != families or meta["split"] != SPLIT or
            (meta["raw"], meta["encoded"]) != (raw_hash, packed_hash) or
            set(keys) not in (RATTLE | NATIVE, RATTLE | EXTENDED, RATTLE | FIELD)):
        raise ValueError("different development pool or panel")
    files = profile(packets, families, records)
    count = 1
    while True:
        folder = root / str(count)
        if not folder.is_dir() or any(folder.glob("*.partial")):
            raise ValueError("incomplete run")
        blanks = list(replay(folder, "blank", 100, count, families, keys))
        samples = list(replay(folder, "calibration", 30, count, families, keys))
        decision = decide(blanks + samples, keys, families)
        if decision != load(folder / "calibration.json"):
            raise ValueError("different calibration decision")
        if decision["passed"]:
            break
        count *= 2
    if selection:
        samples = replay(folder, "development", 30, count, families, keys)
    result = describe(samples, keys, files, count, selection)
    result.update(calibration=decision, stage="development" if selection else "calibration",
                  run_sha256=digest(root / "run.json"))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("packets", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--stage", choices=("calibration", "development"), required=True)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle profile for offline analysis")
    report = analyze(args.run, args.packets, args.stage == "development")
    with args.out.open("x") as f:
        print(json.dumps(report, sort_keys=True, indent=2), file=f)
    print(args.stage, len(report["files"]), "files", len(report["builds"]), "builds")
