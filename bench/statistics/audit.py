#!/usr/bin/env python3
"""Recalculate all event summaries from disjoint groups of synthetic trials."""
import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path

root = Path(__file__).resolve().parent


def read(name):
    with (root/name).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


events = ("first", "any_tied", "all_tied", "all_one_tie")
counts = defaultdict(list)
for row in read("blocks.csv"):
    key = tuple(row[k] for k in ["n", "model", "target", "method"])
    assert int(row["block"]) == len(counts[key])
    t = int(row["trials"])
    assert t == (256 if row["method"] == "percentile_bonf" else 1024)
    first, any_tied, all_tied, one_tie = (int(row[e]) for e in events)
    assert 0 <= all_tied <= one_tie <= first <= any_tied <= t
    counts[key].append(row)
assert len(counts) == 3*(6*5+2)
report = {}
for row in read("rates.csv"):
    key = tuple(row[k] for k in ["n", "model", "target", "method"])
    group, event = counts[key], row["event"]
    assert len(group) == 16
    total = sum(int(b["trials"]) for b in group)
    hits = sum(int(b[event]) for b in group)
    se = statistics.stdev(int(b[event])/int(b["trials"]) for b in group)/4
    p = hits/total
    assert int(row["hits"]) == hits and int(row["trials"]) == total
    assert p == float(row["rate"]) and math.isclose(se, float(row["mcse_block"]))
    assert math.isclose(math.sqrt(p*(1-p)/total), float(row["mcse_iid_reference"]))
    pair = key + (event,)
    assert pair not in report
    report[pair] = (p, se)
assert len(report) == len(counts)*len(events)


def within_mc(p, ref, total):
    assert abs(p-ref) <= 5*math.sqrt(ref*(1-ref)/total) + 1/total, (p, ref, total)


thresholds = read("thresholds.csv")
assert len(thresholds) == 6
for r in thresholds:
    n, j = int(r["n"]), int(r["min_strict_wins"])
    a = float(r["tail"])
    tail = 1-sum(math.comb(n, i) for i in range(j))/2**n
    assert tail == float(r["exact_binomial_tail"]) <= a < tail + math.comb(n,j-1)/2**n
    for target, name, q in (("mean","t",a), ("win_probability","sign",tail)):
        method = name + "_" + r["level"]
        for model in ("normal", "serial", "t3", "left", "right", "rare"):
            if name == "t" and model not in ("normal","serial"):
                continue
            def check(event, prob):
                p, se = report[r["n"],model,target,method,event]
                within_mc(p, prob, 16384)
            check("first", q)
            if model == "normal":
                check("any_tied", 1-(1-q)**5)
                check("all_tied", q**5)
    # Without a rare loss all values are in [lo,hi]. The sample SE is
    # <= sqrt((mean-lo)*(hi-mean)/(n-1)). Minimize the t statistic there.
    lo, hi = .014, .046
    assert 2*math.sqrt((n-1)*lo*hi)/(hi-lo) > float(r["t_critical"])
    assert (1 + hi/.60)**n < 1/.05  # The floor test cannot win on a tied column.
    for event in events:
        assert report[r["n"],"rare","mean","floor_"+r["level"],event][0] == 0
    if n == 10:
        # At least one loss forces the empirical mean negative at n=10.
        assert 9*hi + hi-.60 < 0
        for event in events:
            within_mc(report["10","rare","mean","t_"+r["level"],event][0], .95**10, 16384)

output = [
    "# Rejection rates in the synthetic experiment",
    "",
    "Every entry is a percentage plus or minus one Monte Carlo standard error",
    "in percentage points, estimated across 16 independent blocks. A zero means",
    "no observed events. See the summary for uncertainty at zero and the nulls.",
    "",
    "Columns give a single comparison, any win when all five tie, every win",
    "when all five tie, and every win when only the first competitor ties.",
    "The other four log ratios increase by log 1.5 in the last column.",
]
for target in ("mean", "win_probability"):
    output += ["", "## " + ("Mean log ratio" if target == "mean" else "Probability of a strict win"), ""]
    for n in ["10", "20", "40"]:
        output += ["### " + n + " sources", "",
                   "| Model | Rule | First | Any under five ties | All under five ties | All under one tie |",
                   "|---|---|---:|---:|---:|---:|"]
        for model in ("normal", "serial", "t3", "left", "right", "rare"):
            for rule in ("percentile_bonf", "t_bonf", "t_single", "floor_bonf", "floor_single",
                         "sign_bonf", "sign_single"):
                key = (n,model,target,rule)
                if key not in counts:
                    continue
                cells = []
                for event in events:
                    p, se = report[key+(event,)]
                    cells.append(f"{100*p:.3f} ± {100*se:.3f}" if p > 0 else "0")
                output.append(f"| {model} | {rule} | " + " | ".join(cells) + " |")
        output += [""]
(root/"diagnostics.md").write_text("\n".join(output), encoding="utf-8")
print("Verified", len(report), "rates and their Monte Carlo errors, thresholds and analytic checks.")
