# Phase 3 and 4 plan

This historical plan builds on [the LZVN decoder](../lzvn/src/lib.rt).
It leaves the [specification](../SPEC.md) and [current proof scope](../PROOF_SCOPE.md)
in force. Phase 3 completes decoding. Phase 4 keeps that answer and changes
how we compute it. The [measurement plan](speed-plan.md) defines the speed
goal and its stopping rules. Neither phase changes the encoder yet.

## What must stay true

For every input and output limit, the compact total reference and the scalar
decoder must prove the same public equality to `specs.decode`. Keep the exact
bytes on success and the first reason and absolute byte position on failure.
No precondition on the stream, assumed valid tables, skipped proof, fallback
or call to Apple. Keep the two outer and two LZVN inner `Prefix` facts
and show how they compose across each call. Check these facts in the diff
as well as the public result. A later error can hide a bad prefix.

Keep `frames` structural. In Phase 3 `decode` and `lzvn-ops` must traverse
FSE blocks, including malformed ones. The latter prints only the completed
LZVN steps, counts all earlier output and ends with the decode status. Retain
strict final `bvx$` handling. A future stop-at-end mode would have its own
consumed count and tests. Do not add it to the default path.

### Phase 3A. One table definition for both headers

Keep the frame's absolute ranges. Read v1's 360 little-endian u16 weights
at bytes 50 through 769. Ignore both tail bytes. The payload starts at 772.
For v2 read only bytes 32 through the declared header end, exclusive.
Use the [forward, low-bit-first code](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_decode_base.c#L25-L42).
The five code lengths are 2, 3, 5, 8 and 14 bits for weights 0 to 1, 2 to 3,
4 to 7, 8 to 23 and 24 to 1047. Pick the code before charging its actual length.
A short last code needs no speculative five-bit read. Require exactly 360
weights and fewer than eight bits left. Ignore the residual bits as Apple
does. Reject an extra full byte. Never read the literal span as header bits.

Reject omitted weights at H = 32, even after a good block, in the proposed
strict profile. This deliberately differs from Apple on later blocks.
The [C unpacker](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_decode_base.c#L72-L144)
clears the header and returns with zero weights. Its table builder skips
zero entries. The [public decoder](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_decode.c#L29-L52)
clears its scratch once per call. Within a stream, an earlier FSE block can
therefore supply all four tables. With explicit weights, one all-zero
alphabet can inherit just that table. A positive undersum can leave old
rows too. The [pinned encoder](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_encode_base.c#L245-L260)
writes all four tables. Requiring independent exact sums prevents a
block from silently mixing tables. Reopen the decision if we find
real encoder inputs using deliberate reuse. Limit interoperability
claims to the tested sources and the stated profile.

| Alphabet | Symbols | Required sum and table length | Largest value |
| --- | ---: | ---: | ---: |
| L, literal run | 20 | 64 | 315 |
| M, match length | 20 | 64 | 2,359 |
| D, distance code | 64 | 256 | 262,139 |
| Literal byte | 256 | 1,024 | 255 |

Accumulate in a widened count. Check remaining states before filling a run
and reject both over- and undersums. Preserve the supplied weight order.
No output allocation from a declared size. Bound workspace by the four
tables, at most 40,000 literal slots and the bit readers. Stream the
commands during ordinary decode. Only the inspectors may retain a trace.

For a table of size N, skip zero weights. For a positive weight f, build
f consecutive rows. At local index j start with u = f + j. Double u until
it reaches N. If k doublings were needed, emit the symbol, width k and
next-state base u - N. For a value symbol attach the [value base and
extra bit count](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_internal.h#L573-L614).
This is the proposed compact definition. The scalar builder can split
each run once as [Apple does](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_fse.c#L58-L159).

Prove k is at most log2 N, the new state interval lies inside [0,N), and
the runs fill each row exactly once. For fixed f the f successor intervals
must partition [0,N). This is also the inverse needed by the later encoder.
Include f = N, where all transitions pull zero state bits, and the split
row on each side of every power of two. Test row contents directly, even
for states not visited by valid fixtures.

### Phase 3B. Two bounded readers and four literal states

Represent logical bits in little-endian byte order. The literal and command
readers each move backwards in their own range. For byte span size B and
signed offset s, start at c = 8B + s in widened arithmetic. Check s and
the high padding first. Apply the [reviewed v1 exception](../COMPATIBILITY.md#cases-that-must-agree)
for -8. V2 permits -7 through 0. Pulling n bits requires n ≤ c. Return
bits [c-n,c) as a little-endian unsigned value, then subtract n. A zero
pull returns zero even at the beginning. A failed pull cannot borrow from
a preceding frame, frequency byte or literal byte. Prove the scalar cache
represents this exact slice and count. Split reads at byte boundaries
before optimizing the refill.

Require the literal count to be a multiple of four at most 40,000 and
the command count at most 10,000. Check all seven initial states against
their own table sizes, even when a count is zero. Advance literal states
0, 1, 2, 3 in that order on successive bytes. Bound the loop by the count,
since zero-bit transitions can produce bytes without moving the cursor.

The [Apple encoder](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_encode_base.c#L275-L377)
adds eight leading zero bytes to the command span. Require at least
eight bytes and reserve the first 64 bits. A zero-width pull is legal
at the boundary. A positive pull must fit above it. Check this before
subtracting. The command cursor includes the prefix, so c must be at
least 64 and n at most c - 64. The literal reader has no such prefix.

The [convention table and examples](fse-cases.md) distinguish required
checks from deliberate strict choices. Permit nonzero prefix contents,
residual bits within either usable span, nonzero terminal states and
unused decoded literals, including more than three. Still reject nonzero
high bits excluded by a signed offset. Never consume a literal beyond
the declared count. Accept zero commands and zero output with valid
tables, streams and counts. In Phase 5 prove that our encoder emits
zero terminal states, exactly consumed data bits and at most three
unused zero literals.

### Phase 3C. Commands, history and error priority

Read each command in L, M, D order. Each value pulls its row's state bits
and extra bits together. The low bits add to the value base. The high
bits add to the next-state base. Prove every lookup and next state in
range. Check each reader independently. Prove that command count decreases,
including when the bit count and output size stay the same.

Start each FSE block with no saved distance. An encoded D of zero reuses
the last explicit value in this block. There must be one. Apple
[checks distance even for M = 0](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_decode_base.c#L196-L230).
A literal-only command can set D. Test this independently of LZVN.
A distance can reach bytes from prior blocks or the current literals.
Replay the match with the existing [forward-copy definition](../format/specs/Match.antt)
and its periodic-copy proof. Widen FSE distances beyond u16. Enforce
the declared raw length exactly, including zero. No partial decoded file.

Frame inspection stays the same. Review these proposed checks in order.

1. First framing failure under the [existing order](decoder-contracts.md#outer-stream-in-order).
   For each framed data block check output representability and budget
   before interpreting the body. Remove all unsupported results.
2. Check counts, initial states, packed weight syntax and exact sums in
   L, M, D, literal order. Then validate and decode the literal span.
3. Check command prefix size and offset. For each complete triple check
   available literals, L and M against raw bytes left, then effective D.
   Stop before committing a failed step. Require the exact output count
   after the last command. Never read unused literals into the output.
4. Freeze reason names, exits, exact positions for backwards reads and
   witnesses for competing errors in the separate design review. Include
   shifted cases following a successful command and a prior block.
   A bit position alone cannot distinguish two zero-bit steps. Include the
   step index in inspection records, even when the CLI error offset repeats.

### Separating the definition, implementations and evidence

Keep a small shared definition in `format/specs`. Split the executable
reference into weight, table, bit and block modules. Use a separate
`fse/` crate for the scalar implementations. It can import shared types
and mathematical contracts. Keep `format/` independent of `fse/`.

The [byte fold](../format/specs/Fold.antt) advances over a whole FSE frame
in one outer step. Its progress test cannot drive a zero-bit symbol.
Recurse directly on the remaining literal or command count in the
definition. Neither inner recursion needs fuel or an exhaustion result.
Use those same decreasing counts in the executable loops.

Add a separate FSE counterpart to `Connected`. The outer prefix fixes
the admitted frame, history and original input. Construct the weights,
tables, bounded literal span, initial four states and bit cursor from
those bytes. The literal witness starts there. Only successful literal
decoding supplies the command witness's literal buffer. Derive the
command span, reader and three states from the same frame. Initialize
literal index zero, output history, raw count and no saved distance.
At each loop head exhibit the number of successful steps from the
corresponding initial state. Include the cursor, remaining count, states,
literal buffer or index, output and effective distance as applicable.
The facts must hold immediately before an error. Apply them to both
implementations and the inspector. Preserve the raw concatenation
and error theorems, budget grammar and proved rendering. Keep I/O outside
the proof claim.

Before implementation, review the specification and proof design, then
the independent verification commit. I own the driver and protected files.
An independent parser must establish the labels. Compare the following
checkpoints on both real programs against an independently computed trace.

- `fse_tables` reports normalized fields, every weight and each row in
  alphabet and state order. Test v1 and v2 versions of the same block.
- `lmd_stream` reports literal bytes including any padding, all seven
  states, absolute reader positions, L, M, coded and effective D, and
  consumed literal and output counts. Preserve successful prefixes on error.
- `decoded_bytes` checks exact output, first failure, CLI status, diagnostics
  and file effects. Inspectors and normal decoding must agree on status.
  Normal decoding constructs no trace.

Both binaries use the reference inspectors. This checks the shared trace
only. Prove separate scalar postconditions for the full row table, decoded
literals and the bits represented at each reader refill. Check scalar
results directly in tests. Mutate the scalar split row and refill
separately. Each mutation must break its own proof. Include fixed claims
outside the executable for single-symbol tables, a split row, reuse
with M = 0 and rejected H = 32 after a valid block.

The existing Python v2-to-v1 converter is useful as a fixture source.
Do not reuse it as the sole decoder of expected weights. Cross-check row
contents with the pinned C builder on validated inputs. Keep the Apple
oracle separate from production and from the driver test double.

### Evidence required to close Phase 3

- Migrate the Phase 2 inventory by case ID. Publish the new outcome
  for each of the 85 unsupported trials, including mixed streams and
  the six framing-only fixtures. Check budget errors before body errors,
  body errors before later tags, and missing EOS after a successful FSE
  block. Explicitly
  account for all 15 formerly unsupported valid streams.
  No deleted inputs or ignored body failures. Require zero unsupported,
  mismatches, fallbacks, crashes and timeouts on both binaries. Repeat
  with held-out inputs and independently generated multiblock v1/v2 pairs.
- Cover H = 32, short and overlong codes, both sum errors per alphabet,
  zero-frequency runs, zero-width transitions, offset extremes, seven
  state limits, truncated substreams and conflicting checks. Include
  changes of distance, D above 65,535 and at 262,139, literal-only
  commands, overlap and history across every pair of block kinds.
- Run deterministic truncation, bit-flip, splice and valid-stream
  generation tests. Separate invalid streams from changes that still
  decode correctly to different bytes. Record the first divergent
  checkpoint. Shrink failures without changing the reason. After two
  failures in a bucket, fix the underlying invariant before retrying.
  Use bounded separate Apple processes with two fills and two capacities.
  Never derive validity from Apple returning zero or filling its buffer.
  For named cases retain the [exact exception rule](../COMPATIBILITY.md#matching-a-reviewed-case).
  Any model success with differing Apple bytes fails. Use spare room and
  a nonempty sentinel to resolve ambiguous zero returns.
- Separate exploratory changes from scored regression cases. For each
  generated batch, pin the generator, seed, ordered input hashes, model
  outcomes, offsets and all four Apple lengths and output digests in a
  reviewed manifest linked to the ledger. Review groups by strict reason
  and Apple result class with a named minimized example per group. Approval
  covers only the exact manifest and never an unseen member of a group.
  A new group, unlisted input, altered digest or missing observation fails
  verification. Keep new disagreements pending in an exploration report
  until reviewed. Never learn exceptions in a candidate run. A strict
  result mismatch always fails, regardless of Apple behavior.
- Break a real implementation and require the proof to fail. Change
  the definition and both programs together and require a successful
  proof followed by a specific independent mismatch. Also corrupt a
  successful output and one intermediate step per inspector. Repeat the
  clean run and record hashes, commands and per-family counts.
- Review the implementation diff at the tested commit and record the
  decisions. Keep the two-round limit per milestone and require explicit
  approval before dependent work.

### Initial Apple observations

A local probe using the pinned library encoded and decoded 47 streams
totalling 34,647,940 source bytes. It converted every v2 frame to v1
without changing either payload, then checked the full stream again.
All 86 converted blocks passed, including 45 after preceding blocks.
Seven v2 blocks had empty literal spans. The 5,000-byte repeated `a`
case produced four literal symbols with zero encoded literal bytes.
The 8,000-byte repeated `ab` case used one byte and offset -4.
This checks fixture construction and Apple behavior. It says nothing
about the future decoder's results.

A second probe compared the doubling rule directly with Apple's compiled
builders at the pinned revision. For each alphabet, put each weight
f = 1 through N at every symbol in turn. Give the rest to the last
symbol if the selected symbol is in the first half, otherwise to the
first symbol. Check all f rows of the selected run. All 136,537,344
rows matched. Across these runs, 272,793,600 successor checks covered
each state exactly once per selected symbol and weight. Repeat this
check in the verification commit.

## After Phase 4

Start Phase 5 only after the full decoder and benchmark reviews close.
Prove `decode(encode(x)) = Ok(x)` with sufficient output budget and
representable lengths. Require real compressed LZVN and v2 outputs,
including cross-block and overlap cases, plus a raw fallback for data
that does not shrink. Check every test stream with both decoders and
Apple, including empty input and incompressible data. Compression ratio
and throughput require separate measurements. Review the encoder design,
driver and implementation on their own merits.
