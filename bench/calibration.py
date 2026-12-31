"""Use exact integer comparisons for the 2 through 6 MiB development class."""

from collections import defaultdict


def median2(values):
    """Twice the median, retaining half nanoseconds exactly."""
    v = sorted(values)
    return v[(len(v) - 1) // 2] + v[len(v) // 2]


def decide(rows, keys, families):
    """Require exactly 30 fresh nonempty observations per cell and 100 of each blank."""
    groups = defaultdict(list)
    for mode, key, family, ns in rows:
        if (key not in keys or family not in families or mode not in ("WARM", "BLANK", "CLOCK_PAIR")
                or type(ns) is not int or ns <= 0):
            raise ValueError("invalid observation")
        groups[mode, key, family if mode == "WARM" else None].append(ns)

    def samples(mode, key, family=None):
        data = groups[mode, key, family]
        if len(data) != (30 if family is not None else 100):
            raise ValueError(f"wrong observation count for {mode}, {key}, {family}")
        return sorted(data)

    baseline2 = min(median2(samples("WARM", k, f)) for k in keys for f in families)
    checks = {}
    for mode in ("CLOCK_PAIR", "BLANK"):
        stats = {k: dict(median2=median2(samples(mode, k)), p95=samples(mode, k)[94]) for k in keys}
        medians = [s["median2"] for s in stats.values()]
        spread2 = max(medians) - min(medians)
        largest = max(s["p95"] for s in stats.values())
        checks[mode] = dict(stats=stats, spread2=spread2, max_p95=largest,
                            passed=400 * largest < baseline2 and 1000 * spread2 < baseline2)
    return dict(baseline2=baseline2, checks=checks, passed=all(c["passed"] for c in checks.values()))
