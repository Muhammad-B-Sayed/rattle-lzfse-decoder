"""Recompute the reserved comparison using Python's standard library."""

import csv
import gzip
import hashlib
import json
from collections import defaultdict
from math import ceil, isclose, log, prod, sqrt
from pathlib import Path
from random import Random
from statistics import geometric_mean, median

ROOT = Path(__file__).resolve().parents[1] / "bench/results/reserved"
MARGINS = (100, 101, 102, 105, 110, 120, 150, 200)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def expected_order(seeds, files, keys):
    require(len(set(seeds)) == len(seeds) == 64, "missing or duplicate seed")
    for i, seed in enumerate(seeds, 1):
        require(len(bytes.fromhex(seed)) == 32, "bad seed length")
        rng = Random(bytes.fromhex(seed))
        order = sorted(files)
        rng.shuffle(order)
        for f in order:
            builds = sorted(keys)
            rng.shuffle(builds)
            for key in builds:
                yield i, f, key


def verify(root=ROOT):
    plan = load(root / "manifest.json")
    dev = load(root.parent / "manifest.json")
    sources = root.parent.parent / "sources"
    require(plan["stage"] == "final" and (plan["passes"], plan["calls"]) == (64, 4),
            "wrong stage or sample count")
    require(set(plan["sha256"]) == {"files.csv", "batches.csv.gz", "host.json", "score.json"},
            "incomplete export")
    for name, sha in plan["sha256"].items():
        require(digest(root / name) == sha, f"changed {name}")
    partition = load(sources / "partition.json")
    require(plan["split"] == digest(sources / "partition.json"), "wrong assignment")
    require(partition["encoded_sha256"] == digest(sources / "encoded.json"), "changed files")
    require(partition["manifest_sha256"] == digest(sources / "manifest.json"), "changed sources")
    classes = {item["family"]: item["class"] for item in load(sources / "manifest.json")["inputs"]}
    sources_by_id = load(sources / "encoded.json")["files"]
    splits = partition["splits"]
    files = sorted(splits["final"])
    require(len(set(files)) == plan["files"] == 11 and
            not set(files).intersection(splits["development"] + splits["integration"]),
            "overlap or wrong file count")
    chosen = plan["selected"]
    builds = {k: name for name, k in chosen.items()}
    require(chosen == dev["selected"] and len(builds) == len(chosen) == plan["programs"] == 33,
            "different selected builds")
    times = defaultdict(list)
    memory = defaultdict(int)
    order = expected_order(plan["seeds"], files, builds)
    with gzip.open(root / "batches.csv.gz", "rt", newline="") as stream:
        for row, (i, f, k) in zip(csv.DictReader(stream), order, strict=True):
            require((int(row["pass"]), row["file"], row["build"]) == (i, f, k),
                    "different batch order")
            require({"family": row["family"], "sha256": row["sha256"]} == dev["builds"][k]
                    and row["family"] == builds[k], "different executable")
            n = sources_by_id[f]["raw_bytes"]
            require(int(row["raw_bytes"]) == n and
                    int(row["compressed_bytes"]) == sources_by_id[f]["bytes"],
                    "different input sizes")
            elapsed = int(row["elapsed_ns"])
            require(elapsed > 0 and int(row["calls"]) == 4 and
                    elapsed / 4 == float(row["ns_per_call"]) and
                    n * 4 / elapsed == float(row["decoded_GB_s"]), "bad duration or rate")
            require(int(row["migrations"]) == 0 and int(row["peak_process_KiB"]) > 0,
                    "bad host observation")
            times[k, f].append(elapsed)
            memory[k, f] = max(memory[k, f], int(row["peak_process_KiB"]))

    speeds = defaultdict(list)
    grouped = defaultdict(list)
    remaining = set(times)
    with (root / "files.csv").open(newline="") as stream:
        for row in csv.DictReader(stream):
            f, k = row["file"], row["build"]
            remaining.remove((k, f))
            values = sorted(times[k, f])
            n = sources_by_id[f]["raw_bytes"]
            rate = geometric_mean(n * 4 / t for t in values)
            require(len(values) == 64 and row["family"] == builds[k], "incomplete file")
            require(isclose(rate, float(row["decoded_GB_s"]), rel_tol=1e-12) and
                    isclose(rate * 1000, float(row["decoded_MB_s"]), rel_tol=1e-12) and
                    median(values) / 4 == float(row["median_ns_per_call"]) and
                    values[60] / 4 == float(row["p95_ns_per_call"]) and
                    memory[k, f] == int(row["peak_process_KiB"]), "wrong file summary")
            speeds[k].append(rate)
            grouped[classes[f], k].append(rate)
    require(not remaining, "missing file summaries")
    with (root / "classes.csv").open(newline="") as stream:
        for row in csv.DictReader(stream):
            k = row["build"]
            values = grouped.pop((row["class"], k), [])
            require(values and len(values) == int(row["files"]) and row["family"] == builds[k]
                    and isclose(geometric_mean(values), float(row["decoded_GB_s"]), rel_tol=1e-12),
                    "wrong class summary")
    require(not grouped, "missing class summaries")
    score = load(root / "score.json")
    rates = {k: geometric_mean(v) for k, v in speeds.items()}
    candidate = chosen["rattle"]
    rivals = sorted(set(builds) - {candidate})
    products = {k: [prod(times[k, f][i] for f in files) for i in range(64)] for k in builds}
    baseline = products[candidate]
    correction = ceil(sqrt(64 * log(20 * 33 * 8) / 2))
    require(correction == score["correction"] == 17, "different correction")
    for k in builds:
        require(isclose(rates[k], score["GB_s"][k], rel_tol=1e-12), "wrong speed")
    for k in rivals:
        name = builds[k]
        nonwins = [f for f in files if prod(times[candidate, f]) >= prod(times[k, f])]
        require(score["nonwins"][k] == nonwins, "missing tie or loss")
        require(isclose(score["geometric_mean"][name], rates[candidate] / rates[k],
                        rel_tol=1e-12), "wrong ratio")
        for x, y, ratio in zip(products[k], baseline, score["passes"][name], strict=True):
            require(isclose((x / y) ** (1 / 11), ratio, rel_tol=1e-12), "wrong pass score")

    for k in rivals + [None]:
        name = builds[k] if k else "joint"
        compared = [k] if k else rivals
        best = None
        for margin in MARGINS:
            wins = sum(
                all(products[j][i] * 100**11 > baseline[i] * margin**11 for j in compared)
                for i in range(64)
            )
            require(score["wins"][name][str(margin)] == wins and
                    score["lower_chance"][name][str(margin)] == max(0, wins - correction) / 64,
                    "different win count or bound")
            if wins >= 50 and all(prod(products[j]) * 100**704 > prod(baseline) * margin**704
                                  for j in compared):
                best = margin
        require(score["threshold_hundredths"][name] == best, "wrong decision")
    require(score["field_win"] == ((best or 0) > 100), "wrong field decision")
    return rates, score["wins"]["joint"], best


if __name__ == "__main__":
    rates, wins, best = verify()
    for k in sorted(rates, key=rates.get, reverse=True):
        print(f"{rates[k]:7.4f} GB/s  {k}")
    print("Joint wins in 64 passes", wins)
    print("Highest supported joint margin in hundredths", best)
