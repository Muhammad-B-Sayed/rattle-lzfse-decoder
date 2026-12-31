"""Export only verified development results. Never export private paths or host logs."""

import argparse
import csv
import json
import os
import struct
from collections import defaultdict
from math import isclose
from pathlib import Path
from statistics import geometric_mean, median

from bench.development import load, locked_inputs, pin, replay
from bench.remaining.field import NAMES
from bench.remaining.screen import ANCHORS, COUNT, PASSES
from bench.requests import digest, validate
from bench.sources.partition import BASE


def context(root, mode):
    combined = root / "all"
    links = load(combined / "ready.json")
    required = {
        "inventory.json",
        "qualified.json",
        "formats.json",
        "cross-block.json",
        "loops.json",
    }
    if set(links) != required or any(
        digest(combined / k) != v for k, v in links.items()
    ):
        raise ValueError("different qualification material")
    inventory = load(combined / "inventory.json")
    if mode == "screen":
        folder = root / "screen"
        p = load(folder / "plan.json")
        result = load(folder / "diagnostic.json")
        keys = set(NAMES) | set(ANCHORS)
        if (p["passes"], p["count"]) != (PASSES, COUNT) or set(p["programs"]) != keys:
            raise ValueError("different screen")
        if result["run"] != digest(folder / "plan.json") or p["ready"] != digest(
            root / "all/ready.json"
        ):
            raise ValueError("different qualification")
        if any(inventory["programs"][k] != p["programs"][k] for k in keys):
            raise ValueError("different screen binary")
        rates = {k: r["GB_s"] for k, r in result["builds"].items()}
        return folder, inventory, keys, PASSES, COUNT, rates
    if mode != "combined":
        raise ValueError("unknown experiment")
    folder = combined
    result = load(folder / "summary.json")
    cross = load(folder / "crosscheck.json")
    if (
        result["qualification"] != digest(combined / "ready.json")
        or cross["summary"] != digest(folder / "summary.json")
        or cross["inventory"] != digest(folder / "inventory.json")
        or cross["chosen"] != result["chosen"]
        or result["observations"] != 30 * 33 * len(inventory["programs"])
    ):
        raise ValueError("different replay")
    return (
        folder / str(result["calls"]),
        inventory,
        set(inventory["programs"]),
        30,
        result["calls"],
        cross["GB_s"],
    )


def aggregate(rows, n, count, size):
    if len(rows) != n or {r[0] for r in rows} != set(range(1, n + 1)):
        raise ValueError("missing or duplicate pass")
    if any(type(v) is not int or v <= 0 for v in (n, count, size)) or any(
        type(ns) is not int or ns <= 0 or type(kib) is not int or kib < 0
        for _, ns, kib in rows
    ):
        raise ValueError("invalid measurement")
    rates = [count * size / ns for _, ns, _ in rows]
    times = sorted(ns for _, ns, _ in rows)
    return (
        geometric_mean(rates),
        median(times) / count,
        times[(95 * n + 99) // 100 - 1] / count,
        max(kib for _, _, kib in rows),
    )


def export(root, mode, out):
    folder, inv, keys, n, count, expected = context(root, mode)
    files, _, sizes, *_ = locked_inputs()
    if inv["families"] != files or set(expected) != keys:
        raise ValueError("file or program set mismatch")
    classes = {
        item["family"]: item["class"] for item in load(BASE / "manifest.json")["inputs"]
    }
    verified = iter(replay(folder, "development", n, count, files, keys))
    results = defaultdict(list)
    if out.exists():
        raise ValueError("use a new export directory")
    out.mkdir()
    with (out / "batches.csv").open("x", newline="") as target:
        w = csv.writer(target)
        w.writerow(
            [
                "pass",
                "class",
                "file",
                "family",
                "build",
                "sha256",
                "raw_bytes",
                "compressed_bytes",
                "calls",
                "elapsed_ns",
                "ns_per_call",
                "decoded_GB_s",
                "peak_process_KiB",
            ]
        )
        for i in range(n):
            with (folder / f"development-{i:03}.jsonl").open() as source:
                next(source)
                for line in source:
                    row = json.loads(line)
                    key, f, ns = row["key"], row["family"], row["ns"]
                    if row["migrations"] or ("WARM", key, f, ns) != next(verified):
                        raise ValueError("invalid sample")
                    size = sizes[f]["raw_bytes"]
                    header = struct.pack(
                        "<4s4B4I",
                        b"LBT1",
                        1,
                        0,
                        0,
                        0,
                        sizes[f]["bytes"],
                        size,
                        2 * size + 64,
                        count,
                    )
                    if validate((row["reply"] + "\n").encode(), header) != ns:
                        raise ValueError("driver response mismatch")
                    results[key, f].append((i + 1, ns, row["peak_kib"]))
                    w.writerow(
                        [
                            i + 1,
                            classes[f],
                            f,
                            inv["groups"][key],
                            key,
                            inv["programs"][key],
                            size,
                            sizes[f]["bytes"],
                            count,
                            ns,
                            ns / count,
                            size * count / ns,
                            row["peak_kib"],
                        ]
                    )
    if next(verified, None) is not None:
        raise ValueError("extra samples")
    with (out / "files.csv").open("x", newline="") as target:
        w = csv.writer(target)
        w.writerow(
            [
                "class",
                "file",
                "family",
                "build",
                "decoded_GB_s",
                "median_ns_per_call",
                "p95_ns_per_call",
                "peak_process_KiB",
            ]
        )
        for key in sorted(keys):
            rates = []
            for f in files:
                summary = aggregate(results[key, f], n, count, sizes[f]["raw_bytes"])
                w.writerow([classes[f], f, inv["groups"][key], key, *summary])
                rates.append(summary[0])
            if not isclose(geometric_mean(rates), expected[key], rel_tol=1e-12):
                raise ValueError("different speed")
    pin(
        out / "manifest.json",
        {
            "stage": mode,
            "passes": n,
            "calls": count,
            "files": len(files),
            "builds": len(keys),
            "rows": n * len(files) * len(keys),
            "sha256": {k: digest(out / k) for k in ["files.csv", "batches.csv"]},
        },
    )
    print(
        "Checked",
        n * len(files) * len(keys),
        "batches and",
        len(files) * len(keys),
        "file rates",
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    p.add_argument("mode", choices=["screen", "combined"])
    p.add_argument("output", type=Path)
    args = p.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        p.error("use the rattle profile")
    export(args.root, args.mode, args.output)
