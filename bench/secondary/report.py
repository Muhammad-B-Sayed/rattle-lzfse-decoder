"""Validate development-only measurement records and summarize without a release lock."""

import argparse
import json
import os
import random
from collections import Counter, defaultdict
from hashlib import sha256
from math import ceil, exp, fsum, log, prod
from statistics import median

from bench.development import load, pin
from bench.native.panel import ENGINES, engine
from bench.requests import digest, validate
from bench.secondary.panel import PASSES, Pool, arguments, completed, schedule
from bench.statistics.score import score


def read_batch(lines, index, stamp, keys, families, requests, used):
    header = json.loads(next(lines))
    seed = header["seed"]
    order = schedule(seed, families, keys)
    if (
        header["run"] != stamp
        or type(header["index"]) is not int
        or header["index"] != index
        or header["order"] != order
        or seed in used
    ):
        raise ValueError("different run, pass or schedule")
    used.add(seed)
    for family, drivers in order:
        h, request = requests[family]
        for key in drivers:
            raw = next(lines, None)
            if raw is None:
                raise ValueError("missing observation")
            row = json.loads(raw)
            if (row["family"], row["key"], row["binary"], row["request"]) != (family, key, keys[key], h):
                raise ValueError("different program, family, packet or order")
            elapsed = validate((row["reply"] + "\n").encode(), request)
            if (
                type(row["ns"]) is not int
                or row["ns"] != elapsed
                or row["migrations"] != 0
                or row["peak_kib"] <= 0
            ):
                raise ValueError("bad observation or CPU migration")
            yield family, key, row
    if next(lines, None) is not None:
        raise ValueError("extra observation")


def samples(pool):
    n = PASSES[pool.kind]
    if completed(pool.out, n) != n:
        raise ValueError("full experiment required")
    stamp = digest(pool.out / "run.json")
    requests = {}
    for family in pool.families:
        blob = pool.request(family)
        requests[family] = sha256(blob).hexdigest(), blob[:24]
    used = set()
    for index in range(n):
        with (pool.out / f"pass-{index:03}.jsonl").open() as rows:
            for family, key, row in read_batch(
                rows, index, stamp, pool.meta["programs"], pool.families, requests, used
            ):
                yield index, family, key, row


def buffer_report(pool):
    counts = defaultdict(Counter)
    with (pool.out / "cases.jsonl").open() as rows:
        for family in pool.families:
            for spare, src in [(None, 0), (64, 0), (64, 63), (None, 63)]:
                blob = pool.request(family, spare=spare, src=src)
                h = sha256(blob).hexdigest()
                for key in pool.drivers:
                    item = json.loads(next(rows))
                    if (item["family"], item["key"], item["request"], item["spare"], item["src"]) != (
                        family,
                        key,
                        h,
                        spare,
                        src,
                    ):
                        raise ValueError("different buffer request")
                    if item["status"] == 0:
                        validate((item["reply"] + "\n").encode(), blob)
                    elif (
                        spare is None or engine(key) == "rattle" or item["status"] != 4 or item["reply"]
                    ):
                        raise ValueError("unexpected failure")
                    counts[key][f"{'tight' if spare else 'normal'}-{src}-exit{item['status']}"] += 1
        if next(rows, None) is not None:
            raise ValueError("extra buffer observation")
    return {
        "scope": "untimed development checks",
        "counts": counts,
        "cases": digest(pool.out / "cases.jsonl"),
    }


def sensitivity(file_ratios, seed, draws=100000):
    # One draw selects entire files with all their paired passes. Every rival sees
    # the same file indices. This describes dependence on the development mix only.
    rng = random.Random(seed)
    columns = {key: [log(x) for x in values] for key, values in file_ratios.items()}
    n = len(next(iter(columns.values())))
    outcomes = {k: [] for k in columns}
    for _ in range(draws):
        picked = rng.choices(range(n), k=n)
        for key, values in columns.items():
            outcomes[key].append(fsum(values[i] for i in picked) / n)
    report = {}
    for k, values in outcomes.items():
        values.sort()
        report[k] = [exp(values[ceil(q * draws) - 1]) for q in (0.025, 0.5, 0.975)]
    return {
        "draws": draws,
        "seed": seed,
        "generator": "Python Random.choices MT19937",
        "quantiles": [0.025, 0.5, 0.975],
        "file_mix_only": report,
    }


def summarize(pool):
    n = PASSES[pool.kind]
    families = pool.families
    keys = sorted(pool.drivers)
    times = defaultdict(list)
    memory = Counter()
    observations = []
    for index, f, key, row in samples(pool):
        times[key, f].append(row["ns"])
        memory[key] = max(memory[key], row["peak_kib"])
        observations.append((index, f, engine(key), 1, row["ns"]))
    if any(len(times[k, f]) != n for k in keys for f in families):
        raise ValueError("missing cell")
    (candidate,) = [k for k in keys if engine(k) == "rattle"]
    builds = {}
    for k in keys:
        files = {}
        for f in families:
            values = times[k, f]
            raw = pool.records[f]["raw_bytes"]
            files[f] = {
                "raw": raw,
                "median_ns": median(values),
                "p95_ns": sorted(values)[ceil(0.95 * n) - 1],
                "GB_s": exp(fsum(log(raw / x) for x in values) / n),
                "rattle_ratio": exp(
                    fsum(log(v / u) for v, u in zip(values, times[candidate, f], strict=True)) / n
                ),
            }
        passes = [
            exp(fsum(log(times[k, f][i] / times[candidate, f][i]) for f in families) / len(families))
            for i in range(n)
        ]
        wins = sum(
            prod(times[k, f][i] for f in families) > prod(times[candidate, f][i] for f in families)
            for i in range(n)
        )
        builds[k] = {
            "files": files,
            "peak_process_kib": memory[k],
            "pass_ratios": passes,
            "pass_wins": wins,
            "GB_s": exp(fsum(log(x["GB_s"]) for x in files.values()) / len(files)),
            "rattle_ratio": exp(fsum(map(log, passes)) / n),
            "nonwins": [f for f in families if prod(times[k, f]) <= prod(times[candidate, f])],
        }
    joint = [min(b["pass_ratios"][i] for key, b in builds.items() if key != candidate) for i in range(n)]
    result = {
        "scope": "development only",
        "kind": pool.kind,
        "observations": len(observations),
        "passes": n,
        "builds": builds,
        "candidate": candidate,
        "weakest_pass": min(joint),
        "run": digest(pool.out / "run.json"),
    }
    if pool.kind == "practice":
        # Exercise the arithmetic, not the selection or publication of a final result.
        result["practice_only"] = score(dict.fromkeys(families, 1), sorted(ENGINES), observations)
        result["sensitivity"] = sensitivity(
            {
                k: [b["files"][f]["rattle_ratio"] for f in families]
                for k, b in builds.items()
                if k != candidate
            },
            seed=20261230,
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle profile")
    pool = Pool(args)
    if pool.meta != load(pool.out / "run.json"):
        raise ValueError("changed programs or settings")
    result = buffer_report(pool) if pool.kind == "buffers" else summarize(pool)
    pin(pool.out / "summary.json", result)
    for k, b in result.get("builds", {}).items():
        print(k, round(b["GB_s"], 5), round(b["rattle_ratio"], 5), b["pass_wins"], len(b["nonwins"]))
    if "counts" in result:
        for k, v in result["counts"].items():
            print(k, dict(v))


if __name__ == "__main__":
    main()
