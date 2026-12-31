"""Recreate every input and calculate exact pass margins after the expanded run."""

import argparse
import json
import os
from collections import Counter
from hashlib import sha256
from math import isclose, prod
from pathlib import Path
from statistics import geometric_mean

from bench.development import STAGES, check_pass, load, locked_inputs, pin, plan
from bench.requests import Mode, digest, packet, validate
from bench.statistics.score import GRID


def strict_wins(competitors, baseline, width):
    # Compare the exact geometric ratio with each threshold without rounding.
    pairs = list(zip(competitors, baseline, strict=True))
    return {str(t): sum(a * 100**width > b * t**width for a, b in pairs) for t in GRID}


def check(root, sources, packets):
    families, files, info, a, b = locked_inputs()
    meta = load(root / "inventory.json")
    summary = load(root / "summary.json")
    chosen = summary["chosen"]
    if meta["families"] != families or len(families) != 33:
        raise ValueError("wrong split")
    keys = sorted(meta["programs"])
    for filename, expected in [("qualified", set(keys)), ("rechecked", set(chosen.values()))]:
        record = load(root / (filename + ".json"))
        if (
            set(record["programs"]) != expected
            or record["raw"] != a
            or record["encoded"] != b
            or record["mode"] != "untimed"
        ):
            raise ValueError("different qualification pool")
        for k, v in record["programs"].items():
            if v["errors"] or v["binary"] != meta["programs"][k] or sorted(v["passed"]) != sorted(files):
                raise ValueError(f"invalid qualification for {k}")
    times = {k: {f: [] for f in families} for k in keys}
    seen = set()
    observations = Counter()
    current = 1
    while current <= summary["calls"]:
        folder = root / str(current)
        selected = current == summary["calls"]
        stages = {s: n for s, n in STAGES.items() if selected or s != "development"}
        required = {f"{stage}-{i:03}.jsonl" for stage, n in stages.items() for i in range(n)}
        if {p.name for p in folder.iterdir()} != required | {
            name[:-6] + ".sha256" for name in required
        } | {"calibration.json"} or load(folder / "calibration.json")["passed"] != selected:
            raise ValueError("incomplete, unexpected, or uncalibrated files")
        requests = {}
        for f in families:
            raw = (sources / files[f]).read_bytes()
            src = (packets / (f + ".lzfse")).read_bytes()
            if (
                sha256(raw).hexdigest() != info[f]["raw_sha256"]
                or sha256(src).hexdigest() != info[f]["sha256"]
            ):
                raise ValueError("different input")
            for mode in (Mode.BLANK, Mode.CLOCK_PAIR, Mode.WARM):
                blob = packet(src, raw, current, mode=mode)
                requests[f, mode] = sha256(blob).hexdigest(), blob[:24]
        for stage, n in stages.items():
            for i in range(n):
                path = folder / f"{stage}-{i:03}.jsonl"
                check_pass(path)
                with path.open() as stream:
                    header = json.loads(next(stream))
                    seed = header["seed"]
                    if seed in seen or (header["index"], header["stage"], header["count"]) != (
                        i,
                        stage,
                        current,
                    ):
                        raise ValueError("invalid pass header")
                    seen.add(seed)
                    for f, mode, order in plan(stage, i, seed, families, keys):
                        h, packet_header = requests[f, mode]
                        for key in order:
                            row = json.loads(next(stream))
                            if (
                                row["key"],
                                row["family"],
                                row["request"],
                                row["mode"],
                                row["migrations"],
                            ) != (key, f, h, mode.name, 0):
                                raise ValueError("different driver, order, packet or processor")
                            elapsed = validate((row["reply"] + "\n").encode(), packet_header)
                            if elapsed != row["ns"] or not elapsed:
                                raise ValueError("time mismatch")
                            observations[f"{current}/{stage}"] += 1
                            if stage == "development":
                                times[key][f].append(elapsed)
                    if stream.read():
                        raise ValueError("extra data")
        current *= 2
    totals = {k: [prod(column) for column in zip(*v.values(), strict=True)] for k, v in times.items()}
    if any(len(v) != 30 for v in totals.values()):
        raise ValueError("missing pass")
    groups = meta["groups"]
    expected = {
        g: min((k for k in keys if groups[k] == g), key=lambda k: (prod(totals[k]), k))
        for g in set(groups.values())
    }
    if expected != chosen:
        raise ValueError("different selection")
    candidate = chosen["rattle"]
    rivals = sorted(k for k in keys if groups[k] != "rattle")
    raw_product = prod(info[f]["raw_bytes"] * summary["calls"] for f in families)
    speeds = {
        k: geometric_mean(raw_product / x for x in p) ** (1 / len(families)) for k, p in totals.items()
    }
    for k, v in speeds.items():
        if not isclose(v, 1 / summary["builds"][k]["geometric_ns_per_byte"], rel_tol=1e-12):
            raise ValueError("different throughput")
    minimum = [min(totals[k][i] for k in rivals) for i in range(30)]
    worst = min((v / u) ** (1 / len(families)) for v, u in zip(minimum, totals[candidate], strict=True))
    wins = strict_wins(minimum, totals[candidate], len(families))
    if not isclose(summary["worst"], worst, rel_tol=1e-12) or wins["100"] != summary["joint_wins"]:
        raise ValueError("different margin")
    return {
        "scope": "development only",
        "observations": dict(observations),
        "programs": len(keys),
        "chosen": chosen,
        "GB_s": speeds,
        "worst_ratio": worst,
        "wins_at_percent": wins,
        "summary": digest(root / "summary.json"),
        "inventory": digest(root / "inventory.json"),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "sources", "packets"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle gate")
    result = check(args.root, args.sources, args.packets)
    pin(args.root / "crosscheck.json", result)
    print(result["observations"], result["wins_at_percent"])
