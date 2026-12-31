"""A separate A/A experiment. One executable per pair, two labels, alternating order."""

import argparse
import json
import os
import random
import tempfile
from collections import defaultdict
from hashlib import sha256
from math import ceil
from pathlib import Path
from statistics import geometric_mean, median

from bench.development import emit, load, pin
from bench.measure import Machine
from bench.remaining.field import inventory
from bench.requests import Mode, digest, packet, validate
from bench.secondary.extended import resolved

PAIRS = 24
LIMITS = {"median": 1.02, "p95": 1.05}


def schedule(files, keys, seed):
    # Each program and file has twelve AB and twelve BA pairs.
    rng = random.Random(bytes.fromhex(seed))
    cases = [(f, k) for f in sorted(files) for k in sorted(keys)]
    first = {case: rng.randrange(2) for case in cases}
    for i in range(PAIRS):
        rng.shuffle(cases)
        for f, k in cases:
            yield i, f, k, ("BA" if (i + first[f, k]) % 2 else "AB")


def summary(pairs):
    def quantiles(values):
        seq = sorted(values)
        if len(seq) != PAIRS or any(type(t) is not int or t <= 0 for t in seq):
            raise ValueError("bad samples")
        return {"median": median(seq), "p95": seq[ceil(0.95 * PAIRS) - 1]}

    times = {
        f: {side: quantiles(data[side]) for side in ("A", "B", "first", "second")}
        for f, data in pairs.items()
    }
    results = {}
    for title, a, b in [("label", "A", "B"), ("order", "first", "second")]:
        ratios = {
            kind: geometric_mean(row[a][kind] / row[b][kind] for row in times.values())
            for kind in LIMITS
        }
        results[title] = {
            kind: {"ratio": v, "pass": max(v, 1 / v) <= LIMITS[kind]}
            for kind, v in ratios.items()
        }
    return {"comparisons": results, "files": times}


def compare(args, files, inputs, records, keys, plan, folder):
    with (
        tempfile.TemporaryDirectory(dir="/dev/shm") as tmp,
        (folder / "observations.jsonl").open("x") as out,
    ):
        path = Path(tmp) / "request"
        for i, f, k, order in schedule(files, keys, plan["seed"]):
            source = (args.packets / (f + ".lzfse")).read_bytes()
            raw = (args.raw / inputs[f]).read_bytes()
            if (sha256(raw).hexdigest(), sha256(source).hexdigest()) != (
                records[f]["raw_sha256"],
                records[f]["sha256"],
            ):
                raise ValueError("different file")
            blob = packet(source, raw, plan["calls"], mode=Mode.WARM)
            h = sha256(blob).hexdigest()
            path.write_bytes(blob)
            if digest(path) != h:
                raise ValueError("wrong request")
            for label in order:
                sample = args.machine.run(*keys[k], path, blob, h)
                emit(out, {"pass": i, "file": f, "key": k, "label": label, **sample})
        os.fsync(out.fileno())
    pin(
        folder / "receipt.json",
        {
            "measurements": digest(folder / "observations.jsonl"),
            "plan": digest(folder / "plan.json"),
        },
    )


def replay(args, files, inputs, records, keys, plan, folder):
    p = folder / "observations.jsonl"
    if load(folder / "receipt.json") != {
        "measurements": digest(p),
        "plan": digest(folder / "plan.json"),
    }:
        raise ValueError("different experiment")
    expected = {}
    for f in files:
        raw = (args.raw / inputs[f]).read_bytes()
        source = (args.packets / (f + ".lzfse")).read_bytes()
        if (
            sha256(raw).hexdigest() != records[f]["raw_sha256"]
            or sha256(source).hexdigest() != records[f]["sha256"]
        ):
            raise ValueError("different input")
        blob = packet(source, raw, plan["calls"], mode=Mode.WARM)
        expected[f] = sha256(blob).hexdigest(), blob[:24]
    values = {k: {f: defaultdict(list) for f in files} for k in keys}
    with p.open() as stream:
        for i, f, k, order in schedule(files, keys, plan["seed"]):
            h, header = expected[f]
            for position, label in zip(("first", "second"), order, strict=True):
                row = json.loads(next(stream))
                if (
                    row["pass"],
                    row["file"],
                    row["key"],
                    row["label"],
                    row["request"],
                    row["migrations"],
                ) != (i, f, k, label, h, 0):
                    raise ValueError("changed order or request")
                ns = validate((row["reply"] + "\n").encode(), header)
                if row["ns"] != ns:
                    raise ValueError("changed measurement")
                values[k][f][label].append(ns)
                values[k][f][position].append(ns)
        if stream.read():
            raise ValueError("extra observations")
    results = {k: summary(data) for k, data in values.items()}
    pin(folder / "summary.json", results)
    for k, record in results.items():
        print(k, record["comparisons"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["collect", "report"])
    for name in ("base", "field", "out"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the project gate")
    args.work = args.base / "remaining"
    files, inputs, records, drivers, meta = inventory(args)
    resolved(args.out, meta)
    cross = load(args.out / "crosscheck.json")
    result = load(args.out / "summary.json")
    if (
        cross["summary"] != digest(args.out / "summary.json")
        or cross["chosen"] != result["chosen"]
        or cross["inventory"] != digest(args.out / "inventory.json")
    ):
        raise ValueError("unverified selection")
    selected = cross["chosen"]
    nearest = max(
        (k for name, k in selected.items() if name != "rattle"), key=cross["GB_s"].get
    )
    keys = {k: drivers[k] for k in (selected["rattle"], nearest)}
    folder = args.work / "noise"
    collecting = args.phase == "collect"
    if collecting:
        args.machine = Machine(6, args.native / "host")
        if json.loads(json.dumps(args.machine.identity())) != meta["machine"]:
            raise ValueError("different machine")
        folder.mkdir()
    plan = {
        "keys": {k: v for k, (_, v) in keys.items()},
        "seed": os.urandom(32).hex()
        if collecting
        else load(folder / "plan.json")["seed"],
        "limit": LIMITS,
        "pairs": PAIRS,
        "files": files,
        "calls": result["calls"],
        "controller": digest(Path(__file__)),
        "original": digest(args.out / "crosscheck.json"),
    }
    pin(folder / "plan.json", plan)
    if collecting:
        compare(args, files, inputs, records, keys, plan, folder)
    else:
        replay(args, files, inputs, records, keys, plan, folder)


if __name__ == "__main__":
    main()
