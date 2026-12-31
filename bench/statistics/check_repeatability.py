"""Artificial full-pass win indicators. No project inputs, adapters, clocks or random draws."""
import csv
import math
import sys
from collections import defaultdict
from fractions import Fraction

N = 64
GRID = (1, 1.01, 1.02, 1.05, 1.10, 1.20, 1.50, 2.00)
PROCESSES = {
    "iid50": lambda r, prev: 50,
    "iid65": lambda r, prev: 65,
    "iid75": lambda r, prev: 75,
    "iid85": lambda r, prev: 85,
    "drift": lambda r, prev: 10 if r < N // 2 else 90,
    "alternating": lambda r, prev: 5 if r % 2 == 0 else 95,
    "stay": lambda r, prev: 50 if not r else (95 if prev else 5),
    "reverse": lambda r, prev: 50 if not r else (5 if prev else 95),
    "same_bit": lambda r, prev: 50 if not r else 100 * prev,
}


def mass(policy):
    # Exact joint law of wins and the sum of conditional chances, in hundredths.
    states = {(0, 0, 0): 1}
    for r in range(N):
        following = defaultdict(int)
        for (wins, total, prev), count in states.items():
            p = policy(r, prev)
            if p:
                following[wins + 1, total + p, 1] += p * count
            if p < 100:
                following[wins, total + p, 0] += (100 - p) * count
        states = following
    assert sum(states.values()) == 100 ** N
    return states


def radius(k):
    # b whole wins, rounded up conservatively. Verify exp(2 b^2 / N)
    # > 20m using a lower bound computed entirely with rational numbers.
    m = (k + 1) * len(GRID)
    b = math.ceil(math.sqrt(N * math.log(20*m) / 2))
    x = Fraction(2*b*b, N)
    assert sum(x**i / math.factorial(i) for i in range(64)) > 20*m
    return b


def main():
    out = csv.writer(sys.stdout, lineterminator="\n")
    out.writerow(["process", "competitors", "passes", "thresholds", "minimum_wins",
                  "undercoverage", "majority_claim", "false_majority_claim"])
    for name, policy in PROCESSES.items():
        data = mass(policy)
        for k in (1, 5, 10, 20, 40):
            b = radius(k)
            under = claimed = false = 0
            for (wins, total, _), count in data.items():
                if 100 * (wins - b) > total:
                    under += count
                if 2 * (wins - b) > N:
                    claimed += count
                    if 2 * total <= 100*N:
                        false += count
            assert false <= under
            assert under * 20 * ((k + 1) * len(GRID)) <= 100**N
            out.writerow([name, k, N, len(GRID), N//2 + 1 + b,
                          *(f"{v / 100**N:.12g}" for v in (under, claimed, false))])


if __name__ == "__main__":
    main()
