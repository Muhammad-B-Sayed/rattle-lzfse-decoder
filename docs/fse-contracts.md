# Phase 3 specification and proof design

This is a proposal for review. Review changes to [SPEC.md](../SPEC.md)
and the [proof scope](../PROOF_SCOPE.md) with the implementation.
Require a passing comparison on both binaries at that exact revision
before accepting the changes. The [plan](fse-plan.md)
and [comparison cases](fse-cases.md) explain the interoperability choices.
The rules below supersede the Phase 2 unsupported result only when Phase 3
is enabled. There is no runtime choice of phase.

## Public result

For every byte slice `input` and u64 budget `limit`, both `format::decode` and
`decoder::decode` prove `result ≡ specs.decode limit input`, without preconditions.
Return all bytes or `Err(reason, absolute_position)`. Keep the existing
[CLI](decoder-contracts.md#what-the-cli-exposes), `frames`, raw and LZVN
rules, including malformed frame priority, limits and trailing bytes.
No output file opens on codec failure. No unsupported success or exit 10.
Carry this rule into SPEC and the CLI guide in the implementation change.
`--max-output` limits decoded bytes only. It does not limit time, the
number of instructions, memory for input or the size of inspection text.

At the current frame use P for its tag start, [F,G) for frequencies,
[H,S) for literal bytes and [S,E) for command bytes. All ranges are absolute.
Use the existing frame parser once. Its structural checks precede everything
below. For a complete data frame, check representable output and then the
caller limit before reading any body. A later frame cannot preempt this
one. An FSE failure leaves no output result. On success advance to E.

## First failure within an FSE block

Use `ERR reason position` with the existing final LF. Exits 12, 14 and
19 retain their meanings of truncated field, inconsistent data and invalid
distance. The ordering below applies even when an earlier error would
hide a weight, a span or a state that is never used.

| Order | First failing condition | Exit and label | Absolute position |
| --- | --- | --- | --- |
| 1 | Literal count above 40,000, then not divisible by four | 14 `literal_count`, 14 `literal_group` | P |
| 2 | Command count above 10,000 | 14 `command_count` | P |
| 3 | Initial states X0, X1, X2, X3, L, M, D, in order, outside own table | 14 `literal_state`, `l_state`, `m_state`, `d_state` | P |
| 4 | V2 with F = G | 14 `missing_weights` | F |
| 5 | V2 ends before a whole code is available | 12 `short_weight` | F + floor(start bit of this code / 8), possibly G |
| 6 | At least eight bits left after all 360 v2 weights | 14 `extra_weights` | F + ceil(consumed bits / 8) |
| 7 | Wrong sum in L, M, D, X order | 14 `l_sum`, `m_sum`, `d_sum`, `literal_sum` | F |
| 8 | Literal offset out of range, cursor below zero, nonzero high padding, in order | 14 `literal_offset`, `literal_cursor`, `literal_padding` | H for offset or cursor, S - 1 for padding |
| 9 | Literal step needs more bits than available | 12 `literal_bits` | Literal step anchor |
| 10 | Command span shorter than eight bytes | 12 `command_prefix` | S |
| 11 | Command offset out of range, cursor below 64, nonzero high padding, in order | 14 `command_offset`, `command_cursor`, `command_padding` | S for offset or cursor, E - 1 for padding |
| 12 | Insufficient command bits for L, then M, then D | 12 `l_bits`, `m_bits`, `d_bits` | Triple anchor |
| 13 | L exceeds remaining decoded literals | 14 `literal_overdraw` | Triple anchor |
| 14 | L exceeds raw bytes left, then M exceeds the rest after L | 14 `literal_overrun`, `match_overrun` | Triple anchor |
| 15 | Coded zero with no saved D, then effective D beyond history after L | 19 `unset_distance`, `far_distance` | Triple anchor |
| 16 | Bytes still owed after all commands | 14 `raw_count` | P |

Steps 1 through 7 admit the tables. Run the entire literal reader before
step 10. Repeat steps 12 through 15 in command order. Check step 16 even
when there are no commands. Never check an unused terminal bit or state
for canonicality. A zero-width transition is a real step.

For a span beginning at A, the anchor before a step at relative cursor c
is A if c = 0 and A + floor((c - 1) / 8) otherwise. Use H for literal
steps and S for command triples. Save the triple anchor before L and
reuse it even when D fails. At c = 64 this gives S + 7, a position only.
Never read a reserved bit. Consecutive steps can share an anchor. The
inspection index distinguishes them.

### Exact math and loop bounds

1. For v1 read 360 little-endian words of two bytes each, without the
   two tail bytes. For v2 start at bit zero of F and move forward with
   low bit first. Let z be up to 14 remaining bits as a little-endian
   number, zero-extended for classification. Use the first matching row
   below, then require its entire width. Stop after 360 codes. Test
   residual width before any sum, even if the first alphabet is wrong.
   Read no more than 630 bytes for codes. Compare the remaining byte
   count before multiplying a potentially large range by eight.
2. Require sums of 64, 64, 256 and 1,024 for the four consecutive groups
   of 20, 20, 64 and 256 weights. A sum over v1's largest group cannot
   exceed 256 times 65,535. Widen before addition. Build no rows until
   all sums pass. Keep the old [v1 and v2 frame fields](decoder-contracts.md#frame-records).
3. For each reader independently, first validate the signed offset s.
   Allow -8 through 0 for v1 and -7 through 0 for v2. Do not negate
   an unchecked i32. Compute c = 8B + s for the span's B bytes and
   require c ≥ floor, where floor is 0 for literals and 64 for commands.
   Then require the top -s bits of the final byte to be zero if s < 0.
   This includes the whole final byte for -8. No last-byte access for
   s = 0. All checks apply before iteration, even at count zero.
4. For n ≤ c - floor take bits [c-n,c) and decrease c by n. The bit
   at c-n has weight one. For n = 0 return zero without a load.
   Each cursor is relative to its own span. It fits in u64 since each
   byte length is at most a u32. Never form 8 times an absolute file
   position in a machine word.
5. For each literal i, select lane i mod 4. Read k transition bits, emit
   the selected symbol byte and replace that lane with base + bits.
   For L, M, D decode k + e bits at once for e extra value bits. The
   upper k bits add to the row's next-state base. The low e bits add
   to its value base. Use the [pinned arrays](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_internal.h#L588-L614)
   by symbol, and prove bounds of 315, 2,359 and 262,139. At most 10
   bits per literal and 14, 17 and 23 per value. A transition must
   always select another state in its own table.
6. Track raw bytes remaining and the next unused literal index. Validate
   the whole triple before committing. Resolve coded zero to the previous
   explicit D in this block only. Validate even for M = 0. Append exactly
   L literals, then the forward copy of M bytes from effective D, using
   total prior stream history. Commit the new D even for M = 0. Check
   output space by subtraction. A raw count of zero does not bypass
   commands. Accept unconsumed literals and unused low bits. The final
   literal index must be in range and the remaining raw count zero.

| Low-bit test, first match | Width | Weight |
| --- | ---: | --- |
| z mod 2 = 0 | 2 | floor(z / 2) mod 2 |
| z mod 4 = 1 | 3 | 2 + floor(z / 4) mod 2 |
| z mod 8 = 3 | 5 | 4 + floor(z / 8) mod 4 |
| z mod 16 = 7 | 8 | 8 + floor(z / 16) mod 16 |
| Otherwise | 14 | 24 + floor(z / 16) mod 1,024 |

### Table theorem

For alphabet count N and symbol of frequency f > 0, let o be the sum
of earlier frequencies. At row o + j with j < f, start u = f + j.
Use the least k with u times 2^k ≥ N, and base u times 2^k - N.
Prove each output row equals this tuple, in order, with no holes.
For a scalar run choose K as the least shift taking f to N or above.
Set J = (2N / 2^K) - f. Before J use K. At and after J use K - 1.
Prove the second case unreachable when K = 0. Prove equivalence from
the inequalities at J, including f = N. Use natural-number math in
the definition, bounded shifts in code.

For each symbol the possible next states partition [0,N). In the first
run they fill [f times 2^K - N,N). In the second they fill the remaining
lower interval. Prove the endpoint and disjointness facts by induction
on runs. The encoder can later invert this mapping. A row with f = N
uses zero bits and next-state base j. Never evaluate a logarithm at
zero. A zero frequency appends no rows.

### Reachability from one input

Retain the byte fold for the outer stream and the existing raw and LZVN
proofs. The scalar and reference FSE routines must prove equality to one
block definition, including early failures. Inner recursion is structural
on remaining code, literal or command count. No exposed fuel or precondition.

For every inner state in either program, including before an error,
exhibit a count n such that `Stream.after n limit input` gives exactly
history y, offset P and suffix rest. The frame step on P and rest gives
f of FSE kind and the budget step on y and f succeeds. Derive every slice
from rest with the offsets of f relative to P. Require these witnesses.

- A weight prefix with count i is the first i successful extractions
  from [F,G). It determines the remaining bits and normalized values.
  A table prefix is exactly the completed runs and current partial run
  of those weights, at the stated output row count.
- A literal state after i steps starts with exactly those four tables,
  empty literal buffer, the four initial states from f and the validated
  cursor on [H,S). The witness includes all emitted symbols, current
  lane states, cursor and remaining count. For each cached reader let
  q be the next refill boundary in relative bits and v the valid cache
  width. Require floor ≤ q ≤ c, q + v = c and v within register width.
  The low v cache bits represent exactly [q,c), with bit q at position
  zero. Higher bits are zero or masked before use. The next load ends
  at q and cannot start below floor. Track its byte position and
  intra-byte remainder as q div 8 and q mod 8. A refill decreases q
  by the number of bits added, preserves c and strictly increases v.
  An empty cache alone is no evidence of the reader's position.
- A command state after j steps requires success of the entire literal
  pass above. Start with the resulting buffer, y, raw count, index zero,
  unset D, the three states from f and the validated cursor on [S,E).
  The witness includes current output, index, remaining raw count,
  distance, states, cursor and remaining commands together. The output
  length plus raw bytes left equals length(y) + f.raw. The index plus
  unused literals equals the declared literal count.

As with [the existing connection](../format/specs/Stream.antt), require
an outer lemma connecting those exact inner starts and successful step
counts to the original stream. Prove both inner prefixes against the
function's initial arguments, then check the passed arguments at each
call. A final answer alone cannot establish those intermediate states.

## Inspector protocol

Add `fse-tables INPUT [--max-output N]` and
`lmd-stream INPUT [--max-output N]`. These are the `fse_tables` and
`lmd_stream` checkpoints. Use the existing grammar for `lzvn-ops`,
including path handling, default limit, u64 parsing, errors and file I/O.
Prove the argument modes, exact formatting and error mapping. Both
commands use the reference code in both binaries. Neither accepts an
output path. The existing `lzvn-ops` continues past successful FSE blocks.

Each inspector proves equality to its own observation of the same
stream steps. Discarding the records gives exactly the decoded status.
Emit every committed record before an error. Write one line at a time
with single ASCII spaces and LF. Use unsigned decimal except for the
signed offsets in F. No header line, empty lines or end marker. Do not
build or retain records in either normal decode path. Include dense traces
in memory tests. Report resource limits separately from codec errors.

The two new inspectors must process one frame at a time. Keep at most
one F plus 360 W and 1,408 T records, or one F plus 40,000 X and
10,000 C records. Release or reuse that storage after printing the
frame, including on partial failure. Never accumulate the entire
stream's records or formatted bytes. The full input and decoded history
still occupy memory. There is no CLI trace cutoff. The existing
`frames` and `lzvn-ops` retain their original memory rules.

Expose a total reference step that returns a frame's records, next
state or stop status, and the successful history or error. Prove it
equal to a single observed transition. Prove by induction over the
outer fold that concatenating these batches starting at byte zero gives
the exact mathematical trace and status. Every continuation consumes
a whole frame. An error can return a final partial batch but never a
continuation. Audit the unconfined shell for initial arguments, passing
the returned state unchanged, writing each batch once in order and
reporting the final status after the last write. Keep file operations
outside the theorem. A failed write takes precedence over a codec error.

For each admitted FSE frame, once and only once steps 1 through 7
succeed, both new inspectors emit the existing complete F record for
that frame. No other frames produce F here. A later body error keeps it.
The table inspector then emits all W followed by all T for this block.
Use A in L, M, D, X order, zero-based local symbol and row indices, and
increasing index within each alphabet. P is the absolute frame start.

```text
W P A symbol weight
T P A row symbol k base e value_base
```

Include zero weights. Emit 360 W and 1,408 T records per complete table
set. For X use e = 0 and value_base = symbol. For the other three use
the actual value arrays. No partial table appears if a sum fails.

The command inspector instead emits a literal record per successful
symbol and one command record per committed triple. The records below
show names, not literal headers.

```text
X P index lane byte H before after s0 s1 s2 s3
C P index S before after_L after_M after_D L M coded_D D Lstate Mstate Dstate used written
```

Use zero-based block-local indices, independent for X and C. The reader
positions are pairs of an absolute byte origin H or S and the specified
relative bit cursor. This representation also works near the address
limit. Cursors decrease, including the reserved bits in the command count.
The state fields are after this step. D is the resolved distance. Used
counts literals consumed in this block. Written counts total stream bytes
after the command. A failed triple emits no C record, including when
only the distance fails. A final raw count error retains all C records.

### Fixed claims and controls

State these against the mathematical definitions using fixed inputs
independent of the executable. Use the [basic example](fse-cases.md#reproduce-the-basic-examples)
and change the specified fields only. For each v1 example recompute
payload lengths and use the full 772-byte header.

1. The v2 constant example gives `Ok XXXX`. All widths are zero. Its
   table rows have base equal to row index. The command inspector emits
   exactly the following lines.

```text
F bvx2 0 128 136 4 32 128 128 4 1 0 0 0 0 0 0 0 0 0
X 0 0 0 88 128 0 0 0 0 0 0
X 0 1 1 88 128 0 0 0 0 0 0
X 0 2 2 88 128 0 0 0 0 0 0
X 0 3 3 88 128 0 0 0 0 0 0
C 0 0 128 64 64 64 64 4 0 1 1 0 0 0 4 4
```

2. In v1 set L[4] = 3 and L[5] = 61. The first three rows select
   symbol 4 with (width, base) equal to (5,32), (4,0), (4,16).
   With nine zero command bytes, use initial L state 0 and offset -3,
   then states 1 and 2 with offset -4. Each produces XXXX. The command
   cursor ends at 64. The final L states are respectively 32, 0 and 16.
3. For the v1 M0-reuse example prove `Ok XXXXXXXX`, emitted coded D
   values [1,0], effective distances [1,1], command end cursors [65,64]
   and written counts [4,8]. Both M values are zero.
4. Repeat the basic v2 block with H = 32 on the second block, omitting
   its weights as in omit-later. The answer is `missing_weights` at
   168. The inspectors keep the whole first block and none of the second.

The driver must test both versions of the constant and M0-reuse examples,
all three split variants, all [starting cursor cases](fse-cases.md#starting-cursors-with-no-pull)
and an empty block between nonempty sentinels. Also require raw history
of length D beginning with abc and filled with Q followed by an FSE
block with L = 0, M = 3 and no literals. For D = 65,536 use symbol 56
and 14 extra bits equal to 4. For D = 262,139 use symbol 63 and 15
extra bits equal to 32,767. Both append abc. Removing one byte of
history must give `far_distance`. I checked both successes and all
three split variants against the pinned Apple library.

## Checks that can fail together

Use the basic block with matching adjusted physical lengths unless an
explicit truncation is the point. A stated L, M or D names a constant
value with the whole weight on its symbol and appropriate extra bits.
Unless specified, use zero data bits. Require each left-hand failure
before its competitor. Repeat after a raw block with shifted positions.
For distance-sensitive cases use an empty raw prefix or adjust D to
preserve the intended error. Include a competing error after a prior
successful command as well as one on the first command.

| First check | Distinguishing input |
| --- | --- |
| Frame before budget | Cut the declared command span and use limit zero. |
| Budget before counts | Raw 4 at limit 3 with literal count 40,001. |
| Literal maximum before group | Count 40,001 violates both. |
| Group before command count | Literal count 1, command count 10,001. |
| Command count before state | In v1 use 10,001 commands with X0 = 1,024. |
| State order | In v1 set each adjacent pair to its first invalid value, with all earlier states valid. X lanes share the same result. Check each alone too. |
| D state before absent weights | In v2 use D state 256 and H = 32. |
| Absent or short weights before bad sums | H = 32 alone, then H = 33 with one zero byte, then a valid L code sequence of all zeros followed by a truncated last alphabet. |
| Extra weights before sums | Encode all 360 weights as zero and add a whole extra frequency byte. |
| L before M, M before D, D before X | Zero both adjacent alphabets in turn while keeping valid syntax. |
| Literal sum before offset | In v1 zero the X weights and set literal offset +1. |
| Literal offset before cursor | In v1 use offset -9 and no literal bytes. |
| Literal cursor before command prefix | No literal bytes, offset -1, seven command bytes. |
| Literal padding before literal read | Split X/Y equally, one literal byte 80 hex, offset -7. |
| Literal read before command prefix | Use lit-one-bit-short and seven command bytes. |
| Prefix before command offset | Seven command bytes with v1 offset +1. |
| Command offset before cursor | Eight bytes, v1 offset -9. |
| Command cursor before padding | Eight bytes ending in hex 80, offset -1. |
| Command padding before L read | Nine bytes ending in hex 80, offset -7. Use L symbol 16. |
| L before M, M before D reads | Give both competing alphabets two equal nonzero frequencies and no available data bits, with zero-width earlier rows. Test L, M and D exhaustion separately. |
| D read before literal overdraw | D[0] = D[1] = 128, no data bits, L = 4, zero literals. |
| Literal overdraw before raw L | L = 4, zero literals and raw 3. |
| Raw L before raw M | L = 1, M = 1, raw zero. |
| Raw M before distance | L = 1, M = 1, raw 1, coded D = 0. Repeat with D = 2 at empty history. |
| Distance before final count | Basic L = 4, raw 5. Use D symbol 4, eight zero bytes then hex 01 at offset -7, for value 5. Repeat with D symbol 0 and eight zero bytes at offset zero. |
| Final count before next frame | Basic block with raw 5 instead of 4 followed by bad tag `bad!`, missing EOS, or raw abc at limit 5. In all three require `14 raw_count P` before `bad_tag E`, `missing_eos E` or `limit E`. |

An empty weight span, truncated code and excess byte are disjoint syntax
outcomes. A valid literal offset can start below zero only on the empty
span, where there is no padding byte to compete. Unset and excessive
distances exclude one another. For each disjoint pair use separate cases.
Within a field test the last success and the first failure. The driver
must detect mistakes in the chosen first reason even when exits coincide.
Require the two [M0 distance cases](fse-cases.md#observed-results-and-proposed-ledger-entries)
separately. D symbol 5 with no data bits gives `d_bits`, not a distance
error. Also test [replacement before reuse](fse-cases.md#distance-replacement-on-commands-with-no-match)
and distinguish the exact outputs after a prior zero-length match.

## Phase 2 migration

Use all 25 case IDs below. Each has three earlier unsupported trials,
`decode`, `existing` and `ops`. The result in the table is the new status
for all three. Check the full file in both decode layouts and all prior
LZVN records on `ops`. The original `frames` result stays unchanged.
Preserve the special structural-only status of the six high-field
fixtures when selecting Apple calls. Their body errors are mandatory
on the candidate. Never send those six to Apple.

| Case IDs | New result |
| --- | --- |
| lzfse_large_text, lzfse_large_text_as_bvx1, incompressible_large, newlines, wide.v2, wide.v1 | Success |
| sentinel.bvx1, prefix.bvx1, sentinel.bvx2, prefix.bvx2 | Success |
| padding.v1.0, padding.v1.8, padding.v2.0, padding.v2.8, vn.then.fse | Success |
| missing.bvx1 | 11 missing_eos 851 |
| missing.bvx2 | 11 missing_eos 237 |
| high.v2.0, high.v1.0.0, high.v1.1.0 | 14 literal_count 0 |
| high.v2.8, high.v1.0.8, high.v1.1.8 | 14 literal_count 8 |
| v1.literal-min | 14 literal_offset 772 |
| v1.unpadded | 14 command_padding 850 |

For lzfse_large_text add `budget.N` and `ops.budget.N` for each of the
five N values. At 0, 10 and 61,499 both return `17 limit 0`. At 61,500
and 61,501 both succeed. These ten plus the 75 above are all 85 former
unsupported outcomes. Expect 49 successes and 36 strict errors. Require
membership by exact case and invocation, even if the counts match.

The v1.unpadded case removes two bytes from inside the header. The
parser still consumes 772 bytes. In a separate literal walk the altered
span produced all 48 symbols with zero bits left. Its nonzero terminal
states are allowed. The final command byte at 850 is hex 76 with six
high bits excluded by offset -6. This fails before the later short tag.

## Verification and release checks

A dedicated verification change must keep the previous inventory and
labels except for the reviewed migration. Verify every mandatory trial
ran, including both layouts, sparse limits, CLI grammar, short writes,
shifted failures, reference cases and failure controls. Repeat the
full format run on both real programs. Require successful decoding of
all previously valid files. Run both new inspectors and the retained
commands with default and explicit budgets. Require one-byte-short
limits, including after a prior block. Output comparison, diagnostics
and timeouts use the existing rules. Include inspection output write
failures and a successful prefix before a failed write or codec error.
Reject wrong record order, stale state, lost prefixes, unexpected output,
unsupported returns and all fallbacks.

Use a separate generator and interpreter. A candidate double must not
call the expected-answer decoder or read the expected traces. Check the
complete table sweep against the pinned C source under the coordinator.
Test the driver with isolated faults in sums, table splits, weight widths,
offset range, empty cursor, padding, refill, lane order, state update,
distance history, prefix visibility and output bytes. Require named
failures before relying on a new check. Include one wrong result for each
new reason, one wrong position per reason and a control for each ordered
pair. Name every conflict and show the second error independently by
repairing only the first condition or bypassing it in the test double
where the remaining operations are defined. Never execute an out-of-range
read as a control. Check complete diagnostic lines even for equal exits.
Use v1 for invalid X states, since v2 has ten-bit fields and all 1,024
values fit. Test invalid L, M and D states in both versions.
Include removals of required cases,
changed fixture content and attempts to skip any inspector.

The comparison manifest must pin generator version and seed, ordered
case IDs, category, input length and SHA-256, strict label and position,
expected record and output hashes, and each Apple observation with
capacity, fill, returned count and digest. Pin the exact tool and library
identity. For a generated discrepancy, link its complete manifest from
the ledger and preserve one named witness for each reason and class.
The model alone fixes the label. A newly seen case is pending review,
never an accepted exception. Exact bytes on every model success must
match Apple independently. Keep ambiguous empty successes paired with
nonempty sentinels. Fail on an input missing from the run, unexpected
observations or differences in any strict result.

Use a deterministic single-bit sweep, valid multiblock generation,
truncations and splices, with separate held-out data. Include one-bit
short reads in both spans, byte-alignment boundaries, both ignored v1
tail bytes, unused v2 header bits and spans that end at the next frame.
Keep canonical encoder output distinct from synthetic streams and
intentional strict differences. Include raw, LZVN, v1 and v2 in every
ordered predecessor pair. Require both LZVN and FSE resets independently.

At implementation review require clean builds, no added axioms or
fallbacks, all linked proofs and exact binary hashes. Break each
implementation, including scalar split and refill logic. Require the
corresponding proof to fail. Break the definition and both implementations
together, keep public equalities intact, build the deliberately wrong
proved binaries and show the unchanged driver detects the same wrong
case on both. Also require a corruption in each inspector and in a
successful FSE decode. Repeat clean checks, then audit the unconfined
file driver and actual call graph. No performance claim follows from
this review.

### Inspection limits in the verification driver

Cap each generated inspector invocation at 16 MiB of stdout, measured
in bytes including LF. Count expected text incrementally with the
independent model before starting the child. If a generated trace
exceeds the cap, report `trace_limit` with case ID and command. Keep
its separate decode check. Never count the omitted inspection as a
match. A required case over the cap makes the run incomplete and fails
the gate. A candidate exceeding its expected size fails immediately.
Bound actual capture while reading, including stderr. Never wait for
unbounded output to finish before checking its size.

Test the [dense zero-output case](fse-cases.md#high-record-count-with-no-new-output)
with limit 1. Require the complete text at one and two blocks. Use
64 blocks as an explicit over-cap control. Require its `trace_limit`
classification during an isolated driver test. Verify the actual
64-block CLI separately against a streaming digest, exact byte and
line counts and exit status. Require 64 times 50,001 lines and check
the first and last records of each block. Measure peak memory as the
number of identical blocks grows and audit that earlier batches are
released. No limit applies to unformatted model results or to the
CLI itself beyond the stated runtime assumptions.
