"""Score a complete, previously validated warm run on one file per family.

The caller checks binary and file hashes, output bytes, timing conditions
and the locked manifest before handing these times to the scorer.
"""

from fractions import Fraction
from math import ceil, exp, factorial, fsum, log, prod, sqrt

from bench.native.panel import ENGINES

N = 64
GRID = (100, 101, 102, 105, 110, 120, 150, 200)  # thresholds in hundredths


def radius(k):
    """Conservative correction in whole wins across k rivals and the joint event."""
    tests = (k + 1) * len(GRID)
    b = ceil(sqrt(N * log(20 * tests) / 2))
    x = Fraction(2 * b * b, N)
    # A rational lower bound on exp(x) certifies the floating-point rounding.
    if sum(x**i / factorial(i) for i in range(64)) <= 20 * tests:
        raise ArithmeticError("uncertified correction")
    return b


def score(files, rivals, samples):
    """files maps each locked family ID to its common batch count.

    Each sample is (zero-based pass, family, engine, calls, elapsed ns).
    The single selected candidate has ID 'rattle'. All other IDs must be
    listed before measurement. Each batch for one file has the same count,
    so counts and raw sizes cancel in the paired throughput ratios.
    """
    # An internally complete run against a subset cannot establish a field win.
    rivals = tuple(rivals)
    if len(rivals) != len(ENGINES) or set(rivals) != ENGINES.keys():
        raise ValueError("bad competitor list")
    return _score_complete(files, rivals, samples)


def _score_complete(files, rivals, samples):
    """Shared arithmetic. Callers supply their fixed, independently checked roster."""
    if len(files) != 11 or any(type(n) is not int or n < 1 for n in files.values()):
        raise ValueError("bad primary inventory")
    engines = set(rivals) | {"rattle"}
    times = {}
    for r, f, engine, calls, ns in samples:
        key = r, f, engine
        if (type(r) is not int or not 0 <= r < N or f not in files or engine not in engines
                or type(calls) is not int or calls != files[f] or type(ns) is not int or ns <= 0):
            raise ValueError("bad observation")
        if key in times:
            raise ValueError("duplicate observation")
        times[key] = ns
    if len(times) != N * len(files) * len(engines):
        raise ValueError("incomplete pass")

    b = radius(len(rivals))
    wins = {e: {t: 0 for t in GRID} for e in (*rivals, "joint")}
    ratios = {e: [] for e in rivals}
    products = {e: 1 for e in engines}
    for r in range(N):
        totals = {e: prod(times[r, f, e] for f in files) for e in engines}
        for e, total in totals.items():
            products[e] *= total
        for e in rivals:
            logs = (log(times[r, f, e] / times[r, f, "rattle"]) for f in files)
            ratios[e].append(exp(fsum(logs) / len(files)))
        # Use integer arithmetic even when a printed ratio rounds to the threshold.
        for t in GRID:
            passed = 0
            for e in rivals:
                if totals[e] * 100**len(files) > totals["rattle"] * t**len(files):
                    wins[e][t] += 1
                    passed += 1
            if passed == len(rivals):
                wins["joint"][t] += 1

    limits = {e: {t: max(0, n - b) / N for t, n in counts.items()} for e, counts in wins.items()}
    # A frequent pass margin can exceed the overall geometric mean. Report a
    # winning margin only if both clear the same threshold, strictly.
    samples_per_engine = N * len(files)
    best = {}
    for e, bounds in limits.items():
        total = min(products[j] for j in rivals) if e == "joint" else products[e]
        numerator = total * 100**samples_per_engine
        best[e] = max((t for t in GRID if bounds[t] > 0.5
                       and numerator > products["rattle"] * t**samples_per_engine), default=None)
    means = {e: exp(fsum(map(log, rows)) / N) for e, rows in ratios.items()}
    return dict(passes=ratios, geometric_mean=means, wins=wins, lower_chance=limits,
                threshold_hundredths=best, correction=b,
                field_win=(best["joint"] or 0) > 100)
