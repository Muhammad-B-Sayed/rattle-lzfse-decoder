# Draft timing safeguards

This note uses no timing data and does not assign sources to a split.
Review it with the [capacity notes](alternatives/adapter-checks.md) and
[repeatability proposal](statistics/pass-design.md) before a timing run.

## A repeated buffer can conceal a missing store

Suppose that the first decode writes ABC. The second decoder returns
length three and skips the last byte. A check at the end of the batch
can still see ABC. Checking a byte count or folding the length into
a checksum does not close this gap.

## One process per measurement

Start a fresh process for each combination of pass, file and configuration.
Run only one at a time. A process exits after one batch. This limits
the influence of a single address layout. It cannot guarantee independent
cache, memory or processor state. Record actual alignment and working set.
Use this sequence for every warm sample, including calibration.

1. Load and touch the input. Allocate the context, reusable scratch,
   status array, all timed output slots and a separate warmup slot.
   Touch every page. In slot order, fill expected output positions with
   the complement of each expected byte, then fill spare space with a
   known pattern. Initialize the warmup slot last. Set guards where
   supported. For Rust, use a separate Vec per slot and initialize all
   elements up to capacity. Record initial pointers and capacities.
2. Decode the file three times into the warmup slot, reusing the context
   when allowed. Record each status. Leave timed slots untouched.
   Do not refill, verify bytes or sweep memory after warmup.
3. Read the start clock. Decode once per timed slot in order. Include
   every required reset, including Rust Vec clearing, and write each
   status and length. Never supply the expected output as a hint.
   Read the end clock immediately after the last result.
4. Outside the timer check warmup statuses, the last warmup output,
   every timed output and count, guards, source integrity, pointer and
   capacity stability. Check only initialized bytes. Test guards in a
   separate checked build if the public API cannot expose them.
   Report all required scratch allocation. Exit the process.

Collect cold results in separate fresh processes. Use the same preparation
but omit the warmup slot and calls, then time a single decode. Cold
results and allocation-required interfaces stay out of the primary score.
Report allocation and release costs for the allocating group.

## Clocks and compiler checks

The pinned Rattle standard library's Instant::now requests Linux
clock_gettime with clock number 1. The [runtime](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/runtime/src/vdso.rt)
tries the vDSO clock first. The emitted `_clock_gettime` wrapper
falls back to a system call if that lookup fails.
Instant::duration_since saturates to zero on a reversed
clock. Reject zero or reversed intervals and failed reads. Use the
same monotonic clock in the other drivers and record how they reach
it. A system call and a userspace clock read may have different costs.

Inspect each executable and the runtime path to the actual clock read.
Record direct system calls, vDSO dispatch and any language wrapper.
Use the same vDSO-first monotonic clock policy as Rattle where
supported. A shared clock name alone does not establish equal costs.

For each development size class, configuration and batch size, run
100 blank clock pairs and 100 matched blank loops. A blank loop writes
the status and count for every slot without decoding. Confirm those
writes survive optimization. Use 30 nonempty calibration samples per
configuration and development file. Treat the smallest of those file
medians as the baseline for the whole class. Check both blank series
separately against that baseline. Require the maximum driver p95 below
0.5 percent and the difference between the largest and smallest driver
medians below 0.1 percent. Use nearest-rank p95 and the average of the
two middle values for even-sized medians.

For example, a fastest batch median of 1,000,000 ns requires each blank
p95 below 5,000 ns and each median spread below 1,000 ns. Clock medians
of 300 and 1,300 ns fail even if both p95 values pass.

Start at one call. On failure double the common batch count for that
class and repeat for all contenders. Keep the warmup slot within the
128 MiB output cap. Lock the first count meeting both limits. Do not
subtract overhead. If the limits cannot be met, leave the comparison
unresolved and disclose it. Never remove a slow or costly clock driver
after seeing speeds to make the comparison pass.

Read the final executable. Confirm both clock calls enclose the exact
number of real decoder calls. Check that every slot can affect the
checks after the timer. In Rattle's optimizer, the ordinary black_box
path can spill and issue an opaque call. A per-byte barrier can dominate
a fast copy, while a barrier on the length alone cannot establish that
every byte was stored. Use explicit per-slot observations and the
post-timer checks. Audit the corresponding treatment in C, Rust and
other languages. Run a control that drops one middle store in a middle
slot while returning the right length. Require the validator to reject
the exact slot and position.

## Before accepting a score

Record the compiler, flags, source digest, binary digest, CPU features
and actual maximum alignment. Distinguish the first active use of a
fresh process from a warmed decode. A cold file cache is irrelevant to
the in-memory comparison. Include setup that belongs to decoding.
Exclude file reads, compression and validation of the measured results.
Time one physical core. Record the paired logical CPU activity and
frequency and thermal conditions. Never take a release measurement
outside the exclusive bench profile.

Require a fixed split, contender list, metric, schedule and stopping
rule. Use the first accepted warm batch policy for every competitor.
Keep the allocation-required group separate. Report each loss and
unsupported input. A decoder that misses a required class does not
become a loss for that competitor in a speed ratio.
