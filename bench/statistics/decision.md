# What the two claims require

## One statement about the whole field

The null says **at least one** competitor is tied or better. The alternative says the candidate beats every competitor on the same population metric. Require every prespecified comparison to pass its own valid one-sided 5% test. If the null holds, pick any true component null. An erroneous all-wins decision requires rejecting that true null, which has probability at most 5%. This argument permits arbitrary dependence between competitors. It does not turn five marginal intervals into five simultaneous intervals.

Equivalently, if each Lⱼ is a valid individual 95% lower bound, their minimum is a 95% lower bound for the smallest true effect. Choose a competitor with the smallest true effect. The minimum of the bounds can exceed that effect only if the chosen competitor's own bound misses. A simulation where all competitors tie can hide a severe problem because passing every test together may be rare. Include a configuration with only one tie. See [Berger and Hsu, theorem 1](https://doi.org/10.1214/ss/1032280304).

## Separate statements about each competitor

The published plan promises simultaneous lower bounds. To keep that promise, use valid individual bounds with tail 0.05/K, where K is the locked comparison count. The probability of any miss is at most the sum of the individual miss probabilities, regardless of dependence. Under simultaneous ties the event to measure is any lower bound above zero. [NIST describes the Bonferroni argument](https://www.itl.nist.gov/div898/handbook/prc/section4/prc473.htm). If an individual procedure misses too often, changing the divisor alone gives no general guarantee.

## A counterexample with an exact answer

Suppose the common source type occurs 95% of the time. All log ratios are then 0.03 plus independent uniform jitter of at most 0.016. On the other 5% of sources subtract 0.60 from every ratio. Each competitor's expected log ratio is exactly zero. The likely outcome in a small sample is misleading.

At ten sources the probability of missing the entire rare class is 0.95¹⁰, or **59.87%**. That event puts all observed log ratios in [0.014, 0.046]. Every percentile resample is then positive for every competitor, regardless of the number of resamples. Both Student cutoffs also pass. For data in [a,b] with sample mean m, averaging (X−a)(b−X) ≥ 0 gives sample standard error squared ≤ (m−a)(b−m)/(n−1). Thus the t statistic is at least 2√[(n−1)ab]/(b−a), by minimizing over m. Here the minimum exceeds 4.75, above 2.821. The continuous jitter makes zero sample variance a probability-zero event.

At ten sources even one rare loss puts the tied column's empirical mean below zero because 10 × 0.046 < 0.60. Thus **59.87% is exact for both Student rules** on either all-wins configuration, and a lower bound for the percentile rule. The same no-loss event alone gives lower bounds of 35.85% at twenty sources and 12.85% at forty. Neither larger samples in this range nor increasing the bootstrap draw count establishes uniform validity. The example has bounded support. The unknown tail, rather than infinite variance, causes the failure.

For unrestricted means there is a deeper difficulty. Given a favorable finite-mean distribution, mix in an arbitrarily rare, sufficiently negative value to bring the mean to zero. With probability arbitrarily close to one a fixed sample will contain no such observations. No finite sample can rule this out without assumptions. See [Bahadur and Savage](https://doi.org/10.1214/aoms/1177728077) and [Hesterberg on percentile-bootstrap accuracy](https://doi.org/10.1080/00031305.2015.1089789).

## Choices to freeze before looking

- For a deliberately assembled corpus, report only the exact observed source-weighted geometric means, individual ratios, losses and conditions on that corpus. Keep repetitions paired. A selection of convenience does not justify a probability claim about unrelated future sources.
- If independent sampling from a stated population is defensible, consider a different question. Does the candidate have a greater than 50% chance of beating each competitor on a new source under the same measurement protocol? Use the exact strict-win counts in [thresholds.csv](thresholds.csv). This targets measured source wins, including measurement noise. It gives no evidence about the size of losses. Keep the descriptive mean alongside it. A majority against each competitor can occur on different sources. To claim a majority of sources beat all competitors together, count one joint indicator per source instead.
- To preserve a population **mean** claim, justify a source model or a genuine a priori lower support limit. With the latter, the conservative product bound in [methods.md](methods.md) provides a finite-sample option. It can have very little power. Clipping losses changes the estimand. A Student sensitivity analysis is useful if Gaussian source averages are plausible, but a normal-looking plot from ten observations cannot exclude rare losses. Without credible assumptions, leave the population mean claim unresolved.

Freeze one claim, field, source definition, weighting, holdout, build, treatment of ties and exclusions, and rule before inspecting held-out outcomes. Switching claims after seeing the results would invalidate these error calculations. None of these experiments measures decoder performance.
