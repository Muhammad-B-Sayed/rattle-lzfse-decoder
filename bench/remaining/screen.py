"""Separate diagnostic comparison against the earlier winners. Never selects a build."""

import argparse
import json
import os
import tempfile
from collections import defaultdict
from hashlib import sha256
from math import prod
from pathlib import Path
from statistics import geometric_mean

from bench.development import pin, replay, run_pass
from bench.measure import Machine
from bench.remaining.field import NAMES, inventory
from bench.requests import Mode, digest, packet, validate
from bench.secondary.extended import resolved

PASSES = 5
COUNT = 2
ANCHORS = ("avx2", "crush-clang-rustc", "apple-clang")


def report(args, folder, drivers, families, files, records):
    replies = {}
    for family in families:
        data = (args.packets / (family + ".lzfse")).read_bytes()
        raw = (args.raw / files[family]).read_bytes()
        if (sha256(data).hexdigest(), sha256(raw).hexdigest()) != (
            records[family]["sha256"],
            records[family]["raw_sha256"],
        ):
            raise ValueError("different inputs")
        blob = packet(data, raw, COUNT, mode=Mode.WARM)
        replies[family] = sha256(blob).hexdigest(), blob[:24]
    seen = set()
    for i in range(PASSES):
        with (folder / f"development-{i:03}.jsonl").open() as stream:
            seed = json.loads(next(stream))["seed"]
            if seed in seen:
                raise ValueError("duplicate schedule")
            seen.add(seed)
            for line in stream:
                row = json.loads(line)
                h, header = replies[row["family"]]
                if (
                    row["request"] != h
                    or row["migrations"]
                    or validate((row["reply"] + "\n").encode(), header) != row["ns"]
                ):
                    raise ValueError("invalid time or input")
    cells = defaultdict(list)
    for mode, k, f, ns in replay(
        folder, "development", PASSES, COUNT, families, drivers
    ):
        if mode != "WARM":
            raise ValueError(mode)
        cells[k, f].append(ns)
    results = {}
    for k in drivers:
        rates = [
            records[f]["raw_bytes"] * COUNT / ns for f in families for ns in cells[k, f]
        ]
        ratios = [
            geometric_mean(cells[k, f][i] / cells["avx2", f][i] for f in families)
            for i in range(PASSES)
        ]
        losses = [f for f in families if prod(cells[k, f]) < prod(cells["avx2", f])]
        results[k] = {"GB_s": geometric_mean(rates), "ratios": ratios, "losses": losses}
    pin(
        folder / "diagnostic.json",
        {
            "builds": results,
            "scope": "development screen only",
            "run": digest(folder / "plan.json"),
        },
    )
    for key, row in sorted(results.items(), key=lambda v: -v[1]["GB_s"]):
        print(key, round(row["GB_s"], 5), round(min(row["ratios"]), 4), row["losses"])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("step", choices=["collect", "report"])
    for a in ("base", "field", "out", "folder"):
        p.add_argument(a, type=Path)
    args = p.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        p.error("use the gate")
    args.work = args.base / "remaining"
    families, files, records, drivers, meta = inventory(args)
    resolved(args.out, meta)
    selected = {k: drivers[k] for k in (*ANCHORS, *NAMES)}
    if (
        args.folder.exists()
        and (args.folder / "diagnostic.json").exists()
        and args.step == "collect"
    ):
        raise ValueError("finished screen")
    args.folder.mkdir(exist_ok=True)
    pin(
        args.folder / "plan.json",
        {
            "controller": digest(Path(__file__)),
            "passes": PASSES,
            "count": COUNT,
            "families": families,
            "programs": {k: h for k, (_, h) in selected.items()},
            "ready": digest(args.out / "ready.json"),
        },
    )
    if args.step == "report":
        report(args, args.folder, selected, families, files, records)
        return
    machine = Machine(6, args.native / "host")
    if json.loads(json.dumps(machine.identity())) != meta["machine"]:
        raise ValueError("changed machine")
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        for i in range(PASSES):
            run_pass(
                args,
                machine,
                selected,
                families,
                files,
                records,
                args.folder,
                COUNT,
                "development",
                i,
                Path(tmp) / "request",
            )


if __name__ == "__main__":
    main()
