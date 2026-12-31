"""Check the archived measurements and recompute the development ranking."""

import csv
import gzip
import hashlib
import json
from collections import defaultdict
from math import isclose
from pathlib import Path
from statistics import geometric_mean, median

ROOT = Path(__file__).resolve().parent


def read(name):
    return json.loads((ROOT / name).read_bytes())


def require(ok, message):
    if not ok:
        raise ValueError(message)


def verify():
    manifest = read("manifest.json")
    builds = manifest["builds"]
    files = set(read("../sources/partition.json")["splits"]["development"])
    sizes = read("../sources/encoded.json")["files"]
    passes, calls = manifest["passes"], manifest["calls"]
    require(manifest["stage"] == "development", "wrong experiment")
    require((len(builds), len(files), passes, calls) == (68, 33, 30, 4), "wrong panel")
    require(manifest["files"] == len(files), "wrong input count")
    for name in (
        "batches.csv.gz",
        "files.csv",
        "host.json",
        "identical.json",
        "sensitivity.json",
    ):
        with (ROOT / name).open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        require(digest == manifest["sha256"][name], f"changed {name}")

    cells = defaultdict(dict)
    peak = defaultdict(int)
    totals = defaultdict(lambda: 1)
    by_pass = defaultdict(lambda: 1)
    with gzip.open(ROOT / "batches.csv.gz", "rt", newline="") as stream:
        for row in csv.DictReader(stream):
            key, f, i = row["build"], row["file"], int(row["pass"])
            require(
                key in builds and f in files and 1 <= i <= passes, "unknown observation"
            )
            require(builds[key]["sha256"] == row["sha256"], f"changed build {key}")
            require(builds[key]["family"] == row["family"], f"wrong family for {key}")
            require(
                int(row["compressed_bytes"]) == sizes[f]["bytes"], "wrong input size"
            )
            size = sizes[f]["raw_bytes"]
            require(
                int(row["raw_bytes"]) == size and int(row["calls"]) == calls,
                "wrong batch",
            )
            ns = int(row["elapsed_ns"])
            require(ns > 0 and i not in cells[key, f], "invalid or duplicate sample")
            require(ns / calls == float(row["ns_per_call"]), "wrong per-call time")
            require(size * calls / ns == float(row["decoded_GB_s"]), "wrong rate")
            cells[key, f][i] = ns
            peak[key, f] = max(peak[key, f], int(row["peak_process_KiB"]))
            # All builds see the same inputs and call counts. Durations alone
            # suffice for exact ranking, including the per-pass comparison.
            totals[key] *= ns
            by_pass[key, i] *= ns

    rates = defaultdict(list)
    with (ROOT / "files.csv").open(newline="") as stream:
        for row in csv.DictReader(stream):
            key, f = row["build"], row["file"]
            values = sorted(cells.pop((key, f), {}).values())
            require(len(values) == passes, f"missing or repeated cell {key} / {f}")
            rate = geometric_mean(sizes[f]["raw_bytes"] * calls / ns for ns in values)
            require(row["family"] == builds[key]["family"], "wrong summary family")
            require(
                isclose(rate, float(row["decoded_GB_s"]), rel_tol=1e-12),
                "wrong file rate",
            )
            require(
                median(values) / calls == float(row["median_ns_per_call"]),
                "wrong median",
            )
            require(values[28] / calls == float(row["p95_ns_per_call"]), "wrong p95")
            require(peak[key, f] == int(row["peak_process_KiB"]), "wrong peak memory")
            rates[key].append(rate)
    require(
        not cells and all(len(rates[k]) == len(files) for k in builds),
        "incomplete results",
    )
    selected = {}
    for k in sorted(builds, key=lambda k: (totals[k], k)):
        selected.setdefault(builds[k]["family"], k)
    require(
        len(selected) == 33 and selected == manifest["selected"], "different winners"
    )
    rattle = selected["rattle"]
    rivals = [k for k in builds if builds[k]["family"] != "rattle"]
    wins = sum(
        by_pass[rattle, i] < min(by_pass[k, i] for k in rivals)
        for i in range(1, passes + 1)
    )
    speeds = {name: geometric_mean(rates[k]) for name, k in selected.items()}
    for name, k in selected.items():
        print(f"{speeds[name]:7.3f} GB/s  {name:22} {k}")
    print(
        f"Rattle won {wins}/{passes} passes against all {len(rivals)} external builds."
    )
    for name in ("crush", "apple"):
        print(
            f"Rattle throughput advantage over {name}: {speeds['rattle'] / speeds[name] - 1:.1%}"
        )


if __name__ == "__main__":
    verify()
