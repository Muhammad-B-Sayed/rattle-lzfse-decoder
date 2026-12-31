#!/usr/bin/env python3
"""Synthetic source-level inference. No files, decoder data or clocks as inputs."""
import os
for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
            "BLIS_NUM_THREADS", "VECLIB_MAXIMUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[key] = "1"

import csv
import math
import sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
SEED = 87943123
K, ALPHA = 5, .05
SIZES = (10, 20, 40)
BLOCKS, TRIALS, BOOT_TRIALS = 16, 1024, 256
DRAWS = 100_000
GAIN = math.log(1.50)
MODELS = ("normal", "serial", "t3", "left", "right", "rare")
EVENTS = ("first", "any_tied", "all_tied", "all_one_tie")
# Critical values for df 9,19,39 at .95 and .99 from NIST's table.
CHECK = {10: (1.833, 2.821), 20: (1.729, 2.539), 40: (1.685, 2.426)}


def generator(*key):
    return np.random.Generator(np.random.PCG64([SEED, *key]))


def integral(p, theta):
    # Integral of cos(x)^p from zero to theta, by reduction in steps of two.
    sn, cs = math.sin(theta), math.cos(theta)
    value = sn if p % 2 else theta
    for i in range(2 + p % 2, p + 1, 2):
        value = (sn * cs**(i-1) + (i-1)*value) / i
    return value


def tcrit(n, tail):
    # Substitute t = sqrt(df)*tan(theta) in the Student density.
    df = n - 1
    target = (1 - 2*tail)*integral(df-1, math.pi/2)
    low, high = 0., math.pi/2
    for _ in range(60):
        mid = (low+high)/2
        if integral(df-1, mid) < target:
            low = mid
        else:
            high = mid
    return math.sqrt(df)*math.tan(high)


def bin_tail(n, j):
    return sum(math.comb(n, k) for k in range(j, n+1)) / 2**n


def cutoff(n, tail):
    # Each sign is the indicator of a strict win. Equalities count as nonwins.
    return next(j for j in range(n+2) if bin_tail(n, j) <= tail)


def serial(rng, n):
    # 2 files/source x 30 rounds. Same candidate measurement for all K pairs.
    # Scene/file/round effects shared identically across processes cancel.
    dims = (TRIALS, n, K)
    stable = .1*(math.sqrt(.75)*rng.normal(size=(TRIALS, n, 1)) +
                 .5*rng.normal(size=dims))
    total = np.zeros(dims)
    # Simulate all 30 serial rounds. Average the two independent Gaussian file
    # processes analytically (variance divided by two, AR coefficient unchanged).
    state = rng.normal(size=(TRIALS, n, K+1))
    for j in range(30):
        if j:
            state *= .8
            state += .6*rng.normal(size=state.shape)
        total += state[:, :, :1] - state[:, :, 1:]
    return stable + (.04/(30*math.sqrt(2)))*total


def dataset(n, block, model):
    # Return mean-null observations, then the known population median.
    # Shape after transposition is trial, comparison, source.
    rng = generator(n, block, 1, MODELS.index(model))
    shape = (TRIALS, n, K)
    median = 0.
    if model == "normal":
        x = .10*rng.normal(size=shape)
    elif model == "serial":
        x = serial(rng, n)
    elif model == "t3":
        z = (rng.normal(size=(TRIALS, n, 1)) + rng.normal(size=shape))/math.sqrt(2)
        x = .10*z/np.sqrt(rng.chisquare(3, size=(TRIALS, n, 1)))
    elif model in ("left", "right"):
        # Each exponential has mean one. The common component in each normal
        # induces cross-comparison dependence without mixing source clusters.
        def correlated():
            return math.sqrt(.8)*rng.normal(size=(TRIALS, n, 1)) + math.sqrt(.2)*rng.normal(size=shape)
        e = (correlated()**2 + correlated()**2)/2
        scale = .10 if model == "right" else -.10
        x = scale*(e-1)
        median = scale*(math.log(2)-1)
    elif model == "rare":
        # Common loss indicator, independent jitter. E[X] = 0, P(X>0) = .95.
        loss = rng.random((TRIALS, n, 1)) < .05
        x = .03 - .60*loss + rng.uniform(-.016, .016, size=shape)
        median = .03 - .016/19
    else:
        raise ValueError(model)
    return np.ascontiguousarray(x.transpose(0, 2, 1)), median


def bank(n, block, draws=DRAWS):
    # Source multiplicities for IID resampling. Same rows for all K.
    rng = generator(n, block, 2)
    weights = np.empty((draws, n), dtype=np.float64)
    for a in range(0, draws, 4096):
        m = min(draws-a, 4096)
        indices = rng.integers(n, size=(m, n))
        indices += np.arange(m)[:, None]*n
        weights[a:a+m] = np.bincount(indices.ravel(), minlength=m*n).reshape(m, n)
    assert np.all(weights.sum(axis=1) == n)
    return weights


def percentile_positive(x, weights):
    # The empirical inverse CDF at .01 is the 1,000th smallest of 100,000.
    # It exceeds zero iff <1,000 bootstrap sums are nonpositive.
    # Stop calculating a column once even the best remaining draws cannot help.
    draws, n = weights.shape
    assert draws % (20*K) == 0 and x.shape[-1] == n
    rank = draws//(20*K)
    rows = x.reshape(-1, n)
    success = rows.min(axis=1) > 0
    live = np.flatnonzero(~success & (rows.max(axis=1) > 0))
    counts = np.zeros(len(rows), dtype=np.int64)
    for start in range(0, draws, 2048):
        if not len(live):
            break
        w = weights[start:start+2048]
        for i in range(0, len(live), 256):
            ids = live[i:i+256]
            sums = np.einsum('dn,jn->dj', w, rows[ids], optimize=False)
            counts[ids] += np.count_nonzero(sums <= 0, axis=0)
        live = live[counts[live] < rank]
    success[live] = True
    return success.reshape(x.shape[:-1])


def events(tied, strong):
    # First competitor tied, others shifted. Strong need only be calculated
    # on the rows where the first passes.
    one = np.zeros(len(tied), dtype=bool)
    one[tied[:, 0]] = strong.all(axis=1)
    return np.stack((tied[:, 0], tied.any(axis=1), tied.all(axis=1), one), axis=1)


def evaluate(x, check):
    tied = check(x)
    return events(tied, check(x[tied[:, 0], 1:] + GAIN))


def summarize(x, median, weights, critical, model):
    n = x.shape[-1]
    yield "mean", "percentile_bonf", evaluate(
        x[:BOOT_TRIALS], lambda y: percentile_positive(y, weights))
    for name, tail, c, j in critical:
        def student(y):
            sd = y.std(axis=-1, ddof=1)
            return (sd > 0) & (y.mean(axis=-1) > c*sd/math.sqrt(n))
        yield "mean", "t_"+name, evaluate(x, student)
        # Recenter ONLY for the strict-win-probability null, never for the mean.
        def signs(y):
            return (y > 0).sum(axis=-1) >= j
        yield "win_probability", "sign_"+name, evaluate(x-median, signs)
        if model == "rare":
            def product(y):
                # A genuine lower support limit of -.60 is known for this law.
                # L = -.60 + tail^(1/n) * geometric_mean(.60 + X).
                assert np.all(y > -.60)
                return np.log1p(y/.60).sum(axis=-1) > -math.log(tail)
            yield "mean", "floor_"+name, evaluate(x, product)


def check_logic():
    assert cutoff(10, .05) == 9 and cutoff(10, .01) == 10
    assert bin_tail(10, 9) == 11/1024
    for n in SIZES:
        assert tuple(round(tcrit(n, a), 3) for a in (.05, .01)) == CHECK[n]
    # Exercise the rank rule, zero ties, pruning and paired resampling
    # against a literal sort, including an empty subset.
    w = bank(10, BLOCKS, 5000)
    x = generator(0).normal(size=(6, K, 10)) + .7
    x[0, :3] = np.array([-1., 0., 1.])[:, None]
    slow = np.stack([np.sort((w*v).sum(axis=1))[49] > 0
                     for v in x.reshape(-1, 10)]).reshape(6, K)
    assert np.array_equal(percentile_positive(x, w), slow)
    assert percentile_positive(x[:0, 1:], w).shape == (0, K-1)
    assert np.array_equal(events(np.array([[1, 0], [0, 1], [1, 1]], bool),
                                 np.array([[1], [0]], bool)),
                          [[1, 1, 0, 1], [0, 1, 0, 0], [1, 1, 1, 0]])


def write(name, header, rows):
    with (HERE/name).open('w', encoding='utf-8', newline='') as f:
        out = csv.writer(f, lineterminator='\n')
        out.writerow(header)
        out.writerows(rows)


def main():
    check_logic()
    print("Python", sys.version.split()[0], "NumPy", np.__version__, "PCG64", SEED, flush=True)
    blocks, rates, thresholds = [], [], []
    for n in SIZES:
        critical = [(name, a, tcrit(n, a), cutoff(n, a))
                    for name, a in (("single", ALPHA), ("bonf", ALPHA/K))]
        for name, a, c, j in critical:
            thresholds.append([n, name, a, c, j, bin_tail(n, j)])
        for block in range(BLOCKS):
            weights = bank(n, block)
            for model in MODELS:
                x, med = dataset(n, block, model)
                for target, method, obs in summarize(x, med, weights, critical, model):
                    blocks.append([n, model, target, method, block, len(obs), *obs.sum(axis=0)])
            del weights
        print("Checked", n, "sources", flush=True)

    for key in sorted(set(tuple(b[:4]) for b in blocks)):
        group = np.array([b[5:] for b in blocks if tuple(b[:4]) == key])
        assert len(group) == BLOCKS and np.all(group[:, 0] == group[0, 0])
        total = int(group[:, 0].sum())
        for col, event in enumerate(EVENTS, 1):
            k = int(group[:, col].sum())
            p = k/total
            block_se = (group[:, col]/group[:, 0]).std(ddof=1)/math.sqrt(BLOCKS)
            # IID reference only. Use block SE for the shared bootstrap banks.
            iid_se = math.sqrt(p*(1-p)/total)
            rates.append([*key, event, k, total, p, block_se, iid_se])
    write('thresholds.csv', ['n','level','tail','t_critical','min_strict_wins','exact_binomial_tail'], thresholds)
    write('blocks.csv', ['n','model','target','method','block','trials',*EVENTS], blocks)
    write('rates.csv', ['n','model','target','method','event','hits','trials','rate',
                        'mcse_block','mcse_iid_reference'], rates)


if __name__ == '__main__':
    main()
