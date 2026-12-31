# Phase 4 decoder proof design

This design extends the [scalar file decoder](../decoder/src/lib.rt).
Keep its [strict results](../SPEC.md), [FSE rules](fse-contracts.md) and
[inspection commands](fse-verification.md). The [speed plan](speed-plan.md)
sets the comparison requirements. This proposal changes where the decoder
writes the bytes. It grants no speed claim.

## Public theorem

Expose the same entry point on the scalar, AVX2 and AVX-512 builds.

```text
decode_into(input: &[u8], dst: &mut [u8]) -> Result<usize, (Reason, usize)>
```

For any input x and initial destination d, let a be
`Rattle.format.specs.Stream.decode (length d) x`. For returned result r
and final destination z, prove the following. No caller precondition
beyond the slice types and their ordinary ownership and runtime rules.

| a | Required result and destination |
| --- | --- |
| `Ok y` | `r = Ok (length y)`, `length y ≤ length d`, `z = y ++ drop (length y) d` |
| `Err e` | `r = Err e`. The error contains the identical reason and absolute position. Do not return a count. |
| Either | `length z = length d`. Every physical access fits its slice. Only committed history may influence a match. |

On error the caller must discard the contents. The CLI still writes a file
only after complete success. Keep the existing allocating entry points
and their proofs. In particular, do not allocate a command-line budget
of up to 2^64 minus one bytes. A benchmark supplies initialized, disjoint
buffers. Its compressed span ends exactly at the last input byte. Never
assume readable padding, aligned pointers or spare output capacity.

For a direct caller that supplies a smaller limit, use an initial sub-slice
of the destination. Check output overflow before limit, even if both fail.
Retain the Phase 3 representable maximum of 2^63 minus one. The result
for the end marker alone is zero even with an empty destination.
For example, at n = 2^63 minus two and raw size two, report
`output_overflow` before `limit`. A real user-space slice on this host
cannot reach that cursor. Check the order by proof and the existing
`format::budget` boundary tests. Do not count this as a memory trial.

## Scalar pass and proof boundary

Add small public libraries for slice writes and the decoder. Keep their
math under `specs/` so the other crates can import the same lemmas.
Reuse the existing parser, budget check, LZVN instruction reader, table
admission, four literal lanes and command validation. Do not scan ahead
to calculate a decoded size. No trial decode, second pass or fallback
to an allocating decoder.

At an outer step keep p, the remaining input x, output cursor n and
destination z. Define y as `take n z`. At entry n and p are zero.
Require these facts together in each implementation.

- The destination length is fixed. The suffix `drop n z` still equals
  `drop n d`. The count n fits the slice and the Phase 3 maximum.
- `p + length x = length input`. The outer `Prefix` gives exactly
  y, p and x after a common number of successful frame steps.
  Carry both LZVN and FSE `Connected` facts from this same prefix.
- Finishing the mathematical walk from y, p and x gives the original
  decode answer. Each continuing frame shortens x. Stop on the first
  error, including a missing end marker at an empty suffix.

A data frame first passes `format::budget` with the original capacity,
n, declared raw count and p. Let end be the returned count. A block
may write only inside [n,end). Apply the existing input slicing proof
to exactly this frame. For each block prove the same error or the same
complete history as its Phase 3 block function, an exact successful end
cursor and an unchanged suffix from end onward. Restore the outer
suffix invariant on success. A zero-length FSE block must still validate
the tables, cursors and commands. Keep all four inspectors on the reference
path, including `frames`, `lzvn-ops`, `fse-tables` and `lmd-stream`.

For LZVN carry the same instruction prefix, position and remaining input
as `Lzvn.Prefix`, with the logical output prefix replacing the vector.
For FSE carry `literals.Prefix` and `commands.Prefix` with the same
initial positions, all states, index, remembered distance and remaining
raw count. At an inner boundary the output cursor plus raw bytes owed
equals end. Use the literal index plus the remaining literals to recover
the original literal count. Reset D on each block, preserve the whole
stream history and validate an FSE distance even for a zero-byte match.

Use one inner invariant starting with the scalar implementation.
For each command boundary at cursor t, prove `n ≤ t ≤ end`, the exact
logical prefix `take t z`, and `drop end z = drop end d`. The range
[t,end) is initialized scratch. A successful block has t = end, so
the outer suffix equality follows immediately. On error, writes in
the admitted block remain scratch. No byte from end onward may change.

The first slice implementation can allocate the bounded Phase 3 table
and literal workspaces. Record these costs. A reusable workspace needs
its own theorem for arbitrary previous contents, the same public answer
and no use of stale rows or states. Include every reset in the timed
interval. Keep allocation-required results in their own comparison.

## Copy laws and vector paths

An exact write of bytes bs at t gives
`take t z ++ bs ++ drop (t + length bs) z`. Prove the length, prefix,
suffix and composition laws for adjacent writes. The scalar loop can
establish this stronger result for each step. All callers use the common
block invariant above, even when the implementation writes exactly.

For a match of m bytes starting at t with distance D, prove for arbitrary
initial z and final z' that

```text
take (t + m) z' = copy m D (take t z)
drop end z' = drop end z
length z' = length z
```

Here [copy](../format/copies/specs/Lib.antt) reads forward from growing
history. A literal copy instead appends the exact input sub-slice to
`take t z`. Check D against the history after this command's literals.
With m = 0 the copy performs no load or store. LZVN may leave D unset
when there is no match. FSE still validates and records the distance.

For each step at cursor u, check room by subtraction. A physical match
load must lie in [0,end). A store must lie in [u,end). A literal load
must fit its actual source slice. All destination bytes are initialized.
A wide operation can touch scratch but must prove its committed prefix
for **every** initial scratch value. Two destinations with identical
history and different remaining bytes must produce identical logical
output, count and status. New history ends at the logical cursor, even
if the store reached farther.

1. The scalar loop reads `cursor - D` before advancing cursor. After k
   bytes the prefix equals `copy k D (take t z)`. There is no per-byte
   remainder operation.
2. For W of 16, 32 or 64 and D ≥ W, load a whole register at u - D,
   store at u, then advance by at most W. At D = W the second load
   must follow the first store. Prove the step by the recurrence or
   period theorem. Use narrower or scalar operations if W exceeds the
   remaining block space.
3. For D = 1 broadcast a committed byte. For 1 < D < W use a fixed
   source at t - D. Start with k = 0 committed bytes and step = D.
   If W ≤ end - (t + k), load all W bytes **before** storing to t + k.
   Commit only `min(step, m - k)` bytes. After a full step double step
   if it is at most W/2, otherwise keep it. If a full store no longer
   fits, finish exactly with forward reads at distance D.
4. Before each fixed-source store, k and step are multiples of D,
   `0 < step ≤ W` and `step ≤ D + k`. Thus every newly committed byte
   lies in the part of the source that was already history when loaded.
   The fixed source starts at phase zero, as does the destination.
   Doubling preserves the bound since the full step just increased k.
   This also handles D that does not divide W. At D = 3 and W = 32,
   advance by 3, 6, 12, 24, 24 and finally 1 for a 70-byte match
   when there is enough block space. Never expose a spare lane as output.
5. A single 16-byte copy at t = D = 10 cannot commit a 12-byte match.
   Its last two needed bytes came from scratch. Check this with distinct
   bytes 0 through 9, two different nonzero fills and a block end of 100.
   Require the ten bytes followed by 0 and 1. Check D = 3, m = 70 with
   both a tight end and space for full stores too.
6. Start with safe fixed-size chunks. Compare a small-distance shuffle
   only if the resulting machine code justifies it. Dynamic `shuffle_by`
   and masked memory accesses can leave Rattle's O3 path. Prefer constant
   swizzles or proved leaf assembly. A repeated seed can advance by
   `W - W % D` for D < W, provided its W lanes and the physical store
   bound are proved. Prove every lane across 128-bit shuffle boundaries.
   Register masks do not give masked memory stores.

## FSE fast reads

The simple path remains the [exact backward reader](../backward/specs/Lib.antt).
A fast group is one dispatch decision at the current cursor. For literal
position i require i divisible by four, at least four declared symbols
and four free positions. A command always begins with three valid states.
The maximum group widths are 40 bits for literals and 54 for L, M and D.

Validate the starting offset, floor and padding as in Phase 3. Use
64-bit `usize` for the cursor c, floor h, end byte and every bit count.
A u32 byte length can give c = 2^35 minus eight. Even c + 7 fits here.
Never multiply an absolute file offset by eight.

For each group establish `h ≤ c ≤ 8 * length span`, with h either 0 or
64. Select the four literal rows or the L, M and D rows from their
respective pre-group states. Compute total width from these rows. On
commands save the original anchor before L. Dispatch in this order.

1. **Total width zero.** Read no payload bytes. Advance states, counts
   and values as the zero-width steps require. Validate the command even
   at c = h. The zero-width shortcut precedes the space test.
2. **At least 64 bits above h.** Let `end_byte = (c + 7) / 8` and
   `trim = end_byte * 8 - c`. Load little-endian bytes [end_byte - 8,
   end_byte). The entire load stays within the span and above the command
   prefix. Shift the u64 word left by trim, discarding bits above c.
   The top 64 minus trim bits are valid, at least 57. The high bit now
   represents bit c - 1. A positive width w takes `word >> (64 - w)`
   and advances the word by `word << w`. Use u64 truncation. A zero
   width returns zero without either shift. Subtract w from c. Prove
   each interval and cursor equal to `backward.pull` before composing
   the group. At most 40 or 54 bits are needed, respectively.
3. **Fewer than 64 bits.** Start the exact reader at c. A short window
   alone cannot cause an error. Pull in order, including zero-width
   transitions. Only the first actual failing pull reports an error.
   Keep the saved triple anchor through L, M and D.

Never carry stale window bits across a switch. Any cached reader must
establish the same logical position and remaining bits. After all three
successful command pulls, apply the `steps::check` rule in the Phase 3 order on
every path. Terminate by count, since a group can consume zero bits.
Reading a reserved byte would require a separate design change.

The [wide reader](../grouped/src/lib.rt) proves the three pull results
from one extraction on a full, nonempty command. It splits off the D
and M fields at the low end. For an empty field the remainder modulo
one is zero and the quotient is unchanged. This path never shifts a
word by 64. It checks the same first error as the scalar rule, including
the distance on a zero-length match. See the [proof scope](../PROOF_SCOPE.md).

### Fixed backward-window examples

Use hexadecimal bytes `01 23 45 67 89 ab cd ef a5` in that order.
Start at an already reached cursor, so previously consumed bits can
be nonzero. Pull widths 4, 0, 6 and 10. The independent bit interval
calculation gives the following unsigned values in read order.

| Initial cursor | Values | Final cursor |
| ---: | --- | ---: |
| 64 | 14, 0, 63, 218 | 44 |
| 65 | 15, 0, 31, 621 | 45 |
| 66 | 7, 0, 47, 822 | 46 |
| 67 | 11, 0, 55, 923 | 47 |
| 68 | 5, 0, 59, 973 | 48 |
| 69 | 2, 0, 61, 998 | 49 |
| 70 | 9, 0, 30, 1011 | 50 |
| 71 | 4, 0, 47, 505 | 51 |
| 72 | 10, 0, 23, 764 | 52 |

For cursor 65 the load starts at byte 1 and ends before byte 9.
Discard the top seven bits of the last byte, leaving its low bit as
the next bit. Replacing the final byte by 01 must give the same answer
at 65. At 64 the last byte is outside the loaded window. Also test a
command cursor by prepending eight arbitrary reserved bytes and adding
64 to the cursors. All values must stay the same.

## Executables and correctness checks

Rattle's empty processor setting and `x86-64-v3` mean the same thing.
Both the scalar slice kernel and the explicit AVX2 kernel require a
v3 host. Build three distinct targets by wiring each executable to its
own kernel implementation. The third uses
`x86-64-v4+vbmi2+vnni+vpopcntdq` on its AVX-512 assembly providers and
calling binaries. Check the pinned compiler's
[processor options](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/cli/src/arguments.rt#L826-L833)
and [O3 exclusions](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/compiler/backend/codegen/optimizing/README.md#L30-L42).

Before executing, require x86-64-v3 including the earlier levels, AVX,
AVX2, BMI1, BMI2, F16C, FMA, LZCNT, MOVBE, POPCNT and enabled OS vector
state. Check CPUID XSAVE and OSXSAVE before XGETBV. Require XCR0 bits
1 and 2. The wider build additionally requires AVX-512F, CD, BW, DQ,
VL, VBMI, VBMI2, VNNI and VPOPCNTDQ and XCR0 bits 5, 6 and 7 for masks
and ZMM state. Record the evidence. A missing feature prevents that run
and the corresponding release claim.

Require separately named library dependencies, whole-program verdicts
with fallback disabled, and an audit of the actual reachable decode
instructions. Check the wide copy sites for 256-bit YMM or 512-bit ZMM
loads and stores, respectively. Include a test that wires the scalar
kernel to a wide label and require the audit to reject it, even if the
bytes match. Break just the selected copy path and require a proof
failure. A vector instruction elsewhere in the executable proves nothing
about the copy site.

Keep the [Phase 3 programs](fse-verification.md) as allocating controls.
Use a separate validity driver for each new `decode_into` entry point.
Its decode mode calls the same entry point as the timing loop once.
It gets no expected bytes, expected decoded length, fixture ID or hints
about the frame kinds. Keep its arguments, status, diagnostic format and
output publication rules the same as the existing CLI. Use the existing
proved reference inspectors in every driver. Check the dependency graph,
disassembly and a control that breaks only the new path. A passing legacy
binary cannot substitute for a new decoder.

Run the unchanged complete Phase 3 comparison against each driver and
both original programs. The validity driver is test equipment for
bounded inputs, separate from the end-user CLI. Its destination capacity
is min(requested budget, 2^32) bytes, using zeroed virtual pages. No
allocation from an input header. Check this cap against the entire scored
inventory before each run. Reject the suite if it would change a required
result or the first error, even if an exit code coincides. Specifically:

- For budgets through 2^32 use the exact requested capacity. This includes
  the undefined LZVN opcode with a declared size of 2^32 minus one.
  Its error at a large enough budget must be `undefined` at byte 12.
- For budgets above 2^32, prove that the answer cannot change on each
  affected decode. Eleven decode trials on six distinct streams meet
  this condition in the Phase 3 report. Sixteen further inspection
  trials use the original, full budget and no output slice.
- The cap concerns an untimed validity adapter only. A production call
  uses the actual supplied slice length. The benchmark must use
  preallocated caller buffers with the same advertised capacity.

### Large-budget certificate for the validity driver

The independent preflight must enumerate every trial and compare exact
stream hashes, trial keys and budgets with the frozen inventory. Report
the requested and actual capacities separately. Never alter the scored
expected bytes, status, position or records. Keep the original full-range
CLI runs. Do not inspect fixture identity or special-case a budget in the
decoder. Reject a new large-budget case until it has its own certificate.

| Fixed stream | Data frames | Declared raw bytes | Direct trials above 2^32 |
| --- | ---: | ---: | ---: |
| `one` | 1 | 1 | 1 |
| `constant` | 1 | 4 | 2 |
| `batches` | 5 | 20 | 2 |
| `batches-ok` | 5 | 19 | 2 |
| `paired.1.96.2.80` | 3 | 14 | 2 |
| `pair.vn.v2` | 2 | 7 | 2 |

Replace per-stream proofs with one budget theorem. For arbitrary input
x and cap ≤ b, prove in AnTT

```text
(∀ p, decode cap x ≠ Err (Limit, p)) → decode b x = decode cap x
```

Use the same initial history and suffix on each side of the fold.
At every step only `budget` sees the limit. If it returned `output_overflow`
or an admitted count, increasing the budget leaves that result unchanged.
Structural failures do not consult it. A limit failure stops immediately,
contrary to the hypothesis. Thus each continuation has identical bytes
and next offset, and induction on the common fold bound preserves both
the final bytes and any other error. Keep the public decoder fuel-free.

Before scoring each large-budget decode, require the independent model
at the cap to give a non-limit result and match its answer at the full
budget byte for byte, including reason and position on failure. Compare
the candidate at its real capacity to that same answer. A passing
candidate with the public theorem thus supplies the non-limit premise
for the actual spec. Reject a capped `limit` even if the full-budget
model also says `limit`. In particular, `batches` must give `raw_count`
at byte 952. Do not infer budget equivalence from successful cases alone.

Before scoring the real adapters on this host, test `Vec::zeroed(1 << 32)`
under the 20 GiB Rattle gate with an empty result, a tiny write and
`vn.undefined`. Record peak resident memory and minor and major faults.
Check the ends of the mapping in a separate smoke test. Compare with
a small allocation and verify lazy pages, no eager 4 GiB sweep, no
allocation failure, no process kill and correct answers. Some page faults
are expected on first access. Never reduce the capacity silently.

### Memory and boundary cases

Freeze the [direct test protocol](slice-protocol.md) in the verification
change. The mandatory Rattle test executable has its own whole-program
verdict and calls the real decoder on slices between in-buffer guards.
The Python double exercises the runner only. A separate optional OS
guard-page experiment through `rattle_exports` and `rattle_join` has no
verdict and cannot replace the Rattle executable. The release decoder
must never link that experiment. Report its coverage separately.

| Boundary | Mandatory cases |
| --- | --- |
| Capacity | Zero, one short, exact, one extra and spare above W, also on later blocks |
| Full destination | Append a zero-raw frame at n = capacity for each tag. Raw and legal FSE empty blocks succeed. A zero-raw LZVN block fails framing with `empty_lzvn`. No destination access for a zero-length copy. |
| Literal and raw | Every length through 129, including all tails at W of 16, 32 and 64 |
| Match | D = 1 through 129, LZVN 65,535, FSE 65,536 and 262,139. Lengths around D, W and 2W where encodable. Include D = W with m ≥ 2W, D = 10 with m = 12 and D = 3 with m = 70. |
| History | Each ordered block pair, first byte from the preceding block, overlap, only a new literal available, m = 0 with valid D, unset D on LZVN literals and on a rejected FSE command |
| Alignment | All 64 matched input/output residues, plus input i with output (i + 1) mod 64 and (i + 31) mod 64 on representative copy cases. Check each residue in both roles. |
| FSE | Exact path at 39/40/41 and 53/54/55 above the floor, plus 63. All eight fast residues 64 through 71 with maximum-width groups, all-zero groups, uneven lane failures and nonzero reserved bytes. |
| Failure | Before a copy, after a committed prefix, a malformed last command and an error in the following frame |

Pair each of 64 through 71 usable bits with a 40-bit literal quartet
and separately a 54-bit command. The tightest window starts at 65,
where trim is seven and 57 bits remain. Require an immediate switch
to exact reads, both successful and short, and pin each actual failing
pull. Exercise all four literal failure positions and all three command
positions across the matrix. Include narrow, successful exact groups.

Respect what widths permit. After a maximum quartet there are 24 to
31 bits left. A failure on the next first or second literal is impossible
since each needs at most ten bits. Test those failures at smaller initial
cursors or after additional exact steps. Test third and fourth failures
where reachable. After a maximum command there are 10 to 17 bits left,
so a next L can fail only below 14. Require at least one feasible immediate
failure at each reachable position across the residues. A case with a
second maximum quartet or triple necessarily fails on that second group.
For the transition tests make the first command legal, including enough
history for a high D, so a distance error cannot hide the second read.

Prove each intermediate position, state and emitted prefix against the
same mathematical steps. Pin the independent model's intermediate
expectations. The probe compares the actual public result and memory.
Use fixed claims and instrumented test builds for inner transitions.
A reference inspector alone cannot establish which fast path executed.

## Order of work and evidence

1. Review this design. In an isolated verification change freeze the
   validity driver, boundary cases and all negative controls in the
   [memory protocol](slice-protocol.md). Include a known good double.
   Review the verification change independently of the implementations.
2. Implement and prove the exact scalar slice writer, all block kinds,
   the public theorem and the direct caller. Run the full suite with
   the real binary. Break both the implementation and output before
   trusting the checks. Keep the signed Phase 3 programs as controls.
3. Introduce the proved wide literal and match copies and the windowed
   FSE reads in separately buildable libraries. Verify each variant.
   Break a boundary, a shuffle or period, a refill and a lane update in
   separate copies. Require genuine proof failures. Change both a shared
   rule and the implementations together in a disposable revision, and
   require the unchanged comparison to catch the wrong bytes.
4. Run proof audits and the full comparison on the exact release revision.
   Record claims separately from executable dependencies. Require a code
   and proof review before accepting the implementation.
5. The [benchmark protocol](speed-plan.md) has its own review. Settle the
   small-sample inference method, freeze corpus, competitors, adapters,
   compilation policy and primary measures before opening held-out runs.
   Use only development data for tuning. Use only the exclusive benchmark
   profile for speed comparisons. Review the audit before publishing any
   ranking or entering Phase 5.

No timing, machine-code or release claim follows from approval of this
design. If the destination API proves correct but a competitor is faster,
keep that loss in the report.
