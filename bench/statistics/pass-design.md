# Proposed repeatability check for one fixed corpus

This is a design exercise with artificial scores. It uses no decoder
timings. The speed comparison needs separate review before any held-out
measurements.

A rare category can be absent from all eleven held-out sources. The
earlier simulations show why resampling those eleven files cannot
establish a claim about other sources. Limit the comparison to those
files, the chosen builds and the recorded machine conditions.

## Quantities to publish

For competitor j and full pass r, divide each competitor time by the
Rattle time on that file, after normalizing by the number of decodes.
Use the same total raw bytes per file and the same measured operation
in the two programs. Use exactly one primary file per family and average
the eleven log ratios with equal weights. Converted files and slices
stay out of the score. Exponentiate to get G[r,j]. Above
one favors Rattle. Give every complete pass equal weight for the final
descriptive geometric mean. Publish every loss and the raw times.

Keep a fixed total of 64 complete passes. One pass is one freshly
randomized schedule of all held-out sources, all eligible builds and
one fresh process per file and build, each measuring one batch.
Within a file, the same Rattle result
enters all paired comparisons. A second run on the same input is not
a new source. Record the random order, warming policy, core and host
conditions. Do not stop early, skip a round after seeing its speeds,
choose a faster Rattle build per file or remove a slow competitor.
A wrong byte or failed call blocks the comparison. Abort a broken
experiment under predeclared rules and disclose the failure.

## What repeatability means

Pick thresholds before observing any scores. Use the
fixed ratio grid 1.00, 1.01, 1.02, 1.05, 1.10, 1.20, 1.50 and 2.00.
For a threshold t, count a win only when the entire pass score G[r,j]
exceeds t. Treat ties as losses. For each pass let p[r,j,t] be the
chance of such a win **given the entire history before that pass**,
including the machine state known then. Draw each new random schedule
after recording that history. The target is the average of these
conditional chances over this run. It can vary between experiments.

The descriptive mean answers how large the observed speed difference
was. The count checks whether it occurred consistently. Neither
justifies a statement about files outside the frozen set or another
machine. A large observed loss can affect the mean even if most passes
were wins. At a proposed margin t require both a strict majority after
correction and a descriptive geometric mean strictly above t. Use the
same-pass joint event and the smallest of the individual geometric means
for a field win. The winning threshold must exceed 1.00.

For example, 50 passes at 1.01001 and 14 at 0.968 can pass the count
test for 1.01. Their geometric mean is about 1.000667, so this does
not qualify as a 1.01 win. The [scorer](score.py) compares the exact
integer products of the batch times at both steps. It uses rounded
ratios for display only.

## One finite-sample bound

Write n for the fixed number of passes and H for the number of thresholds.
There are K competitors and one joint event, so m = H times (K + 1).
For each comparison and threshold, a simultaneous lower bound on the
average conditional chance is

    observed wins / n - sqrt(log(m / 0.05) / (2n))

Round the correction up to a whole number of wins before dividing by
n, as in the [scorer](score.py). Truncate the bound at zero.
Report the highest threshold clearing both tests. If none qualifies,
say so. Report the observed ratio and number of full passes with it.
Include the following statement in every final report.

> This comparison covers the fixed 11 files, frozen builds and recorded
> run on this host. The bound describes repeatability during this run.
> It gives no confidence bound on mean speed for other files or future runs.

To check the inequality, condition on all past observations and write
X for the current win indicator and p for its conditional mean. The log
of the exponential moment of X minus p is zero at zero with derivative
zero there. Its second derivative equals q times (1 minus q), where
q is p times exp(lambda) divided by (1 minus p plus p times exp(lambda)).
This derivative is at most one quarter. Integrating twice bounds the log
moment by lambda squared divided by eight. Apply that same conditional
bound in each pass. The exponential moment for the sum is at most
exp(n times lambda squared divided by eight), even if the probabilities
change with the history. Markov's inequality at lambda = 4 times the
desired excess gives exp(-2 times n times excess squared). Sum the
upper bounds over the m fixed tests. This gives the displayed radius.
It requires no independence across contenders or thresholds.

For a sustained order effect, randomize again rather than predict the
next schedule from the last one. A deterministic replay without fresh
randomness gives a different conditional experiment. Report a replay
as descriptive data. The bound cannot fix an unfair adapter, a biased
corpus, or measurement overhead. Keep those checks separate.

## Check the decision on synthetic cases

The [exact calculation](check_repeatability.py) rounds the subtraction
up to a whole number of wins. It verifies the resulting tail factor
with a rational partial sum of the exponential series. For example,
with five competitors and eight thresholds, there are 48 events
including the joint events. Subtract 15 wins in 64, so the observed
count must reach 48 for a strict majority after correction. See
[all 45 cases](repeatability.csv) and [the decision tests](test_score.py).

The constructed example where every later pass copies the very first
bit deserves attention. A fair first bit leads to 64 successes half
the time. On those histories, the average conditional chance is 63.5
out of 64. The bound then covers the target, even though an independent
new experiment starts with a fair bit again. This illustrates why it
would be wrong to claim that most future runs will win. Record thermal
and order diagnostics and limit the claim to the prespecified run.
