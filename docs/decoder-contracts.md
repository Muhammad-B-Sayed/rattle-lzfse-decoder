# Decoder contracts and verification design

This document records the design for phases 1 and 2, based on the
[approved plan](decoder-plan.md) and [comparison cases](../COMPATIBILITY.md).
See the [current specification](../SPEC.md) for required behavior and
[proof scope](../PROOF_SCOPE.md) for what the implementation proves.

## Order of work

1. Review the definition, proof obligations, error order and test protocol here.
   Design approval authorizes work on a branch. It does not establish correctness.
2. Review the driver, independent test candidate, manifests and fault
   evidence in a dedicated verification commit before implementing the decoder.
   Both reviewers check the evidence. Repeat the process for the LZVN
   expansion. Keep changes to `oracle/`, `UPSTREAM.lock`, `COMPATIBILITY.md`,
   the test inventory and expected answers out of decoder commits.
3. Develop the reviewed definition and decoder together on an unmerged branch.
   For the proposed change to `SPEC.md`, link the ledger and state that
   intentional differences require exact reviewed cases. Review that diff
   and `format/specs/` along with the implementation. Require the real candidate,
   linked proofs and controls on the exact revision before accepting the change.
   Never treat a test double, an earlier commit or design approval as that pass.

## One result, two ways to compute it

For every input byte string `x` and unsigned 64-bit output limit `b`, require
`result ≡ specs.decode b x` on both the compact total reference and the
total scalar entry point. No public precondition. An answer is either
`Ok(bytes)` or `Err(reason, position)`. Reason determines the exit code.
The mathematical definition uses lists, natural counts and signed bit offsets.
It never calls executable code. Re-export the same definition across crates
as in the [Rattle example](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/tests/programs/separate/b/specs/Lib.antt).
A second proved binary runs the reference, separate from the candidate.

Use these equations as the design for the AnTT definitions.

- `frame(x, p)` reads the remaining suffix at absolute offset `p`. A frame contains
  all fields in the inspection record below. A successful non-end frame
  partitions the input starting at `p` into its header, exact payload and
  remainder. An empty suffix gives `missing_eos`. Keep the cursor internal
  and prove `p <= length(x)` at every call. Never rely on natural subtraction
  to distinguish EOF from an out-of-range cursor.
- `walk(b, x, p, y)` reads that frame with output prefix `y`. Return the first
  error in the order below. At an exact outer end return `Ok(y)`. For raw
  input with payload `z`, continue at the payload end with `y ++ z`. In Phase 2
  a successful LZVN block similarly supplies the next prefix. There is no
  recovery, scan for magic or skip over an unsupported kind.
- `decode b x = walk(b, x, 0, [])`. Phase 1 enables raw only. Phase 2 adds
  LZVN. This is a reviewed change to the definition, never a flag under the
  candidate's control. Reprove equality on earlier supported streams.
- `frames(x)` is a separate fold of the very same frame step. It emits the
  ordered list of completed frames plus success or the first structural error.
  It never checks an output budget or interprets instruction bodies. In Phase 2
  `ops(b, x)` observes successful LZVN steps of the decode walk and returns the
  same final status as decode. Neither inspector emits records for a failed step.
  Prove both record lists and final statuses. Keep inspection out of normal
  decoding so large streams do not require storing a trace.

Prove that every completed frame advances within the input. For sequences A
and B of complete raw frames without outer end tags, let their respective
payload concatenations be U and V. On mathematical byte lists prove
`decode b (A ++ B ++ EOS) ≡ Ok (U ++ V)` provided
`length(U) + length(V) <= min(b, 2^63 - 1)`. This is a premise of the
concatenation lemma only. The decoder itself has no such precondition.
EOS inside the data is ordinary payload. Joining already terminated streams
must fail at the first byte after the first outer EOS.

### Obligations to prove

| Function | Required fact |
| --- | --- |
| Little-endian read | Success gives the exact weighted sum of bytes. Failure means the requested range is absent. Test the offset before subtracting. |
| Frame | All endpoints are ordered and in bounds, fields match the specified bytes, and the next cursor is unique. Errors match on every branch. |
| Budget check | The shared total helper returns the first failure in step 8 below, or the exact next count. Use it on both executable paths and prove it equal to the mathematical comparison. |
| Outer loop | At each cursor, finishing the specification with the current prefix gives the original answer. The prefix is exactly the output of completed blocks and its length is within budget. |
| Raw copy | After k steps the buffer is the old prefix followed by the first k payload bytes. The remaining count decreases. |
| LZVN loop | The input cursor, block output count, history and optional remembered distance match the reference after every successful instruction. A remembered d satisfies `0 < d <= length(history)`. No instruction crosses the payload end. |
| Match copy | With history H after literals and valid distance D, match byte k is H at index `length(H) - D + (k mod D)`. For k below D read H directly. Otherwise use strong induction at k minus D and the unchanged remainder modulo D. |
| Frame inspection | The completed list and status equal `specs.frames x`, including any prefix before a structural error. |
| Phase 2 instruction inspection | The completed list and status equal `specs.ops b x`. Erasing successful bytes from `specs.decode b x` gives that same status, including the exact reason and position on error. |
| Pure CLI argument parser | Return the command, paths and exact u64 limit required by the grammar or usage failure. Check the next digit before multiplying by ten and adding. Prove the default and the full u64 boundary. |
| Pure CLI output | Prove the reason-to-exit mapping, diagnostic bytes and each F or O line, including field order and LF, against an independent list-of-bytes definition. Widen i32 to i64 before taking a negative magnitude. Test -2147483648 and unsigned maximum. |

Bound structural recursion by remaining input bytes, plus one initial step
to return a missing-end error at EOF. A continuing frame consumes at least
eight bytes and a continuing instruction at least one. In the internal
recursion return a distinct `Exhausted` at zero fuel. Prove by induction
that any fuel at least the bound produces the same completed result and
trace. Eliminate `Exhausted` by that proof. It has no public result or exit
code, including on malformed input. Use decreasing remaining-byte measures
in the iterative executable loops. The extra unit is a mathematical natural.
Prove fixed answers for EOS alone, a raw payload containing EOS, a trailing
byte, the mismatched
v1 total, and in Phase 2 the [three LZVN examples](decoder-plan.md#examples-checked-against-the-pinned-library)
and an unset reuse. Keep fixed claims independent of the executable.

## First error wins

Positions are zero-based byte offsets into the original input. A frame error
uses its tag start unless noted. A failed instruction uses its opcode start.
Lengths and positions below are exact. Before advancing by n compare n with
the remaining span. Never add then check for wrap.

### Outer stream, in order

| Order | Check | Exit and reason on failure |
| --- | --- | --- |
| 1 | At a frame boundary require a tag. Zero bytes left means missing end. One to three means short tag. Reject an unknown complete tag. | 11 `missing_eos` at input length, 12 `short_tag`, 13 `bad_tag` |
| 2 | At `bvx$` require no suffix. Otherwise require the fixed header including the tag. | 16 `trailing` at the first extra byte, 12 `short_header` |
| 3 | For v2 require H at least 32 and then require H bytes present. | 14 `header_size`, 12 `short_header` |
| 4 | For v1 add literal and command sizes in u64. Check u32 fit before equality with the total at byte 8. | 15 `payload_overflow`, 14 `payload_total` |
| 5 | Require the complete raw or LZVN payload. For FSE require literal bytes first, then command bytes. | 12 `short_payload`, 12 `short_literals`, 12 `short_lmd` as applicable |
| 6 | For LZVN require positive raw count, then payload count at least eight. | 14 `empty_lzvn`, 14 `lzvn_size` |
| 7 | Only decode and ops check phase support. | 10 `unsupported_bvx1` or `unsupported_bvx2`. Phase 1 also returned `unsupported_bvxn`. |
| 8 | For a supported data block check raw count against representable remaining output, then remaining budget, then decode its body. | 15 `output_overflow`, 17 `limit`, then body errors below |

Use the [plan's byte layouts](decoder-plan.md#1-prove-framing-for-all-five-tags).
A complete final EOS returns immediately at step 2. The frame inspector
continues after step 6 regardless of support. Do not reject a short *logical*
FSE bit stream in the framing stage. The actual byte spans still must fit.
In particular H of 32 exposes an empty frequency range.

Use u64 counts and cap the represented byte result at `2^63 - 1` on this target.
The [pinned vector contract](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/library/alloc/src/vec.rt#L180-L210)
bounds capacity by that value. The helper first rejects written above the
maximum or raw greater than `maximum - written`, then written above b or
raw greater than `b - written`. Short-circuit before either subtraction.
Add only on success. The walk maintains both bounds on written.
Let K be `2^63 - 1` and U be `2^64 - 1`. Require fixed proofs on the
definition and bounded unit tests of that exact helper, without allocating
the corresponding output.

| Written | Raw | Budget | Result |
| ---: | ---: | ---: | --- |
| K minus 1 | 1 | K | Success with K |
| K minus 1 | 2 | U | 15 output_overflow |
| K minus 1 | 2 | K | 15 output_overflow before 17 limit |
| 10 | 2 | 11 | 17 limit |
| 10 | 2 | 12 | Success with 12 |

The budget counts logical output bytes. Actual allocation can include spare
capacity. Grow on writes, never on untrusted declarations. Rattle's
[resource assumptions](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/THREAT_MODEL.md#what-a-verified-build-guarantees)
still apply. A process abort always fails the driver.

### LZVN, Phase 2 only

Use [Apple's partition of the 256 first bytes](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzvn_decode_base.c#L49-L86)
before interpreting bit fields. Let `op` be that byte, `q` the next byte
and `w` the little-endian word starting at the next byte. In this table
`bits(x,i,k)` means the k bits of x beginning at bit i, low bit numbered zero.

| Family | Opcode width | L | M | Distance |
| --- | ---: | --- | --- | --- |
| Small, large, previous distance | 2, 3, 1 respectively | `op >> 6` | `3 + bits(op,3,3)` | `256 * bits(op,0,3) + q`, w, remembered respectively |
| Medium distance | 3 | `bits(op,3,2)` | `3 + 4 * bits(op,0,3) + bits(w,0,2)` | `w >> 2` |
| Short or long literal | 1 or 2 | low nibble or `16 + q` | 0 | Preserve |
| Short or long match | 1 or 2 | 0 | low nibble or `16 + q` | Remembered |
| No-op | 1 | 0 | 0 | Preserve |
| Inner end | 8 | 0 | 0 | No match |

At each new LZVN frame start with no remembered distance and keep the full
stream history. Check in this order.

1. Undefined first byte gives 18 `undefined`. For `06` require eight bytes
   remaining exactly. Fewer gives 20 `short_end`, more gives 20 `early_end`.
   Ignore the seven data bytes, then require the exact block raw count or
   return 14 `raw_count`. Only a successful end commits its record.
2. For all other opcodes require the complete operand, then L literal bytes,
   then at least one byte for the next opcode. Return 12 `short_operand`,
   12 `short_literal` or 20 `missing_end` respectively. The last case reports
   the current non-end opcode, even if it was a no-op.
3. Check L against raw bytes left, then M against what remains after L.
   Return 14 `literal_overrun` or 14 `match_overrun`. The frame check already
   proved capacity. Do not repeat a competing capacity decision here.
4. For a match require a distance. Reject unset reuse, explicit zero or
   distance beyond total output including this instruction's literals, in
   that order, with 19 `unset_distance`, `zero_distance` or `far_distance`.
5. Append literals and the forward match. Commit an explicit distance only
   on success. Preserve it across both literal forms, both no-ops and reuse.

### Cases that distinguish competing rules

Each row is mandatory. Start at byte zero. Use the large-text examples
below for v1 and v2 unless stated otherwise. A header alone has no following
bytes. `V(n, bytes)` means a single LZVN frame with raw count n, the exact
hex payload shown and then outer EOS. `E` inside it means `06` followed by
seven zero bytes. The result columns give exit, reason and absolute position.

| Competing checks | Input | First result |
| --- | --- | --- |
| Raw span before budget | Raw length 5 with only one input byte left, budget 0 | 12 short_payload 0 |
| Actual span before interpreting a tag | Raw length 2, one byte of data, then outer EOS | 12 short_tag 10 |
| Fixed before variable header | First 31 bytes of v2, with low size bytes zeroed | 12 short_header 0 |
| Header minimum before dispatch | Complete v2 fixed header with H of 31 | 14 header_size 0 |
| Header extent before payload | Complete v2 fixed header only, H of 158 | 12 short_header 0 |
| Sum overflow before total or spans | v1 header alone, both sizes `0x80000000`, total 0 | 15 payload_overflow 0 |
| Total before missing bytes | v1 header alone, total 80 | 14 payload_total 0 |
| Literal span before command span | Unmodified v1 header alone | 12 short_literals 0 |
| Command span before dispatch | v1 header and all 28 literal bytes only | 12 short_lmd 0 |
| Declared span before raw minimum | LZVN header alone, raw 0, payload count 8 | 12 short_payload 0 |
| Raw before payload minimum | `V(0, 06 00 00 00)` | 14 empty_lzvn 0 |
| Payload minimum before unsupported or inner end | `V(3, 06 00 00 00)` | 14 lzvn_size 0 |
| Unsupported before limit | Complete valid v2, budget 10 | 10 unsupported_bvx2 0 |
| Representation before limit | Helper with written and budget both `2^63 - 1`, raw 1, p zero | 15 output_overflow 0 |

For the Phase 2 rows `frames` succeeds and sees outer EOS. Phase 1 decode
reports `unsupported_bvxn` at 0. This distinguishes inspection from decoding.

| Competing checks | Input | Phase 2 result |
| --- | --- | --- |
| Budget before opcode | `V(4294967295, 70 00 00 00 00 00 00 00)` | Default 17 limit 0. With budget 4294967295, 18 undefined 12 |
| Operand before next byte | `V(1, 0e 0e 0e 0e 0e 0e 0e e0)` | 12 short_operand 19 |
| Literal span before raw space | `V(1, ef 00 00 00 00 00 00 00)` | 12 short_literal 12 |
| Next byte before raw space | `V(1, e7 41 42 43 44 45 46 47)` | 20 missing_end 12 |
| L before M and distance | `V(1, 80 00 41 42 E)` | 14 literal_overrun 12 |
| M before unset reuse | `V(1, f4 E)` | 14 match_overrun 12 |
| M before zero distance | `V(2, 00 00 E)` | 14 match_overrun 12 |
| Distance after raw check | `V(3, 00 00 E)` | 19 zero_distance 12 |
| Count current literal in history | `V(4, 40 01 41 E)` | Success with `AAAA` |
| First byte beyond history | `V(4, 40 02 41 E)` | 19 far_distance 12 |
| Short end before outer tag | `V(3, e3 61 62 63 06 00 00 00)` | 20 short_end 16, one literal record |
| Early end before raw count | `V(2, e1 41 E 00)` | 20 early_end 14 |
| Raw count after exact end | `V(2, e1 41 E)` | 14 raw_count 14 |

For each adjacent pair of checks that can fail together, the inventory
must name a witness and a test-double fault choosing the later error.
Require the driver to catch it by reason and position, even if both exits
match. Never perform an invalid read to simulate a changed order. Mark
mutually exclusive branches or dependencies separately and justify them.
Test the representation conflict on the helper, outside the file driver.
Do not count a test for each reason alone as evidence of order.

## What the CLI exposes

The audited `#[unconfined]` shell passes OS argument bytes to a proved pure
parser, handles files and aliases, calls the selected proved entry point,
writes preformatted bytes and returns its status. Keep argument validation,
decimal conversion, status mapping and serialization in `#![total]` functions.
The shell cannot choose a decoder by magic or supply a malformed-input verdict.
Use the [Rattle copy example](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/tests/programs/cp/src/main.rt)
for short writes and input/output alias checks.

| Command | Success | Codec error |
| --- | --- | --- |
| `decode INPUT OUTPUT [--max-output N]` | Exit 0. Write all bytes, including an actual empty file for empty output. | Do not open OUTPUT for writing or change it. |
| `frames INPUT` | Exit 0. Print all frames including the final EOS. | Print only prior complete frames. No EOS record on trailing data. |
| `lzvn-ops INPUT [--max-output N]` | Phase 2 only. Exit 0. Print one record per committed instruction. | Print only prior committed instructions, including those in the failing block. |

Only the token sequences shown above are valid. Where allowed, use the
separate trailing pair `--max-output N` once. Reject leading or repeated
flags, `--max-output=N`, flags on `frames`, wrong arity and unknown commands
including `lzvn-ops` in Phase 1. Reserve tokens beginning with `--` for flags.
Use a path such as `./--file` for a file with that name.

N is one or more ASCII decimal digits in u64 range. Default to 268435456.
Leading zeros do not count toward the numeric limit. Test 100 zeros before
1, zero alone, 18446744073709551615 and 18446744073709551616. Only the last
is out of range. Accept `00`. Reject an empty argument, `-1`, `+1`, `abc`
and surrounding whitespace. Run all syntax failures with a missing input
to require 2 `USAGE` before any file access. Valid syntax with missing input
gives 3 `IO`. Use LF after either diagnostic.

Argument errors precede input I/O. Read and decode before opening OUTPUT
for writing. A codec error wins even if the paths name the same file. On
successful decode keep INPUT open, open or create OUTPUT without truncation
and compare device and inode numbers on the open files. An alias gives
3 `IO` with both names and bytes preserved.
Otherwise truncate and write exactly the result, including zero bytes.
Use the same output handle for the check and the write.
Handle short writes. A failed output write or close, including an inspector
stdout write, gives 3 `IO` even when writing a trace prefix before an error.
Write the diagnostic after attempting the prefix. Do not mix a codec
diagnostic with `IO`. An I/O failure never satisfies an expected codec
rejection. Keep diagnostics on stderr. If writing a diagnostic fails, exit 3 even when
the intended diagnostic was a codec or usage error.
Codec errors emit exactly `ERR reason offset` plus LF, with the exit above.
Successful runs have empty stderr. Decode always has empty stdout. Fail a
codec comparison on extra output, malformed records or unexpected diagnostics.
For a separate inspector I/O check direct nonempty stdout to a failing
sink such as `/dev/full`. Require exit 3 for both a complete trace and a
prefix before a codec error. Keep stderr writable in these tests.

Test each of these in a fresh directory. Start with OUTPUT absent, then
with a distinct longer sentinel file. On rejection require absence or the
same file with identical content, respectively. On success compare the
complete new file including length. Check the input bytes as well. Repeat
valid and malformed decodes with the same path, a hard link and a symlink
to INPUT. Audit the open order in code. A file comparison alone cannot show
that a program never opened the path.

Use one ASCII space between fields and LF after every record. Output numbers are
decimal without leading zeros or plus signs. Only signed bit offsets may
be negative. All input positions are absolute and ranges exclude the end.

### Frame records

`F tag start header_end payload_end raw`

Use the four literal tag characters. EOS has raw count zero and both ends
immediately after its tag. Only FSE records append the following 14 fields.

`freq_start freq_end split n_literals n_matches lit_bits lmd_bits s0 s1 s2 s3 l_state m_state d_state`

Literal bytes occupy `[header_end, split)` and command bytes occupy
`[split, payload_end)`. The frequency range excludes v1 tail padding.
Use [the pinned field layout](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_internal.h#L291-L373).
Read all fields relative to the tag, then report the ranges in stream
coordinates. For v1 take the two counts at 12 and 16, signed offsets at 28 and
40, four u16 states at 32, and three u16 states at 44. For v2 extract counts
from A at bits 0 and 40 with width 20. Read offsets from A and B at bit 60
with width 3 and subtract seven. Read four ten-bit states in B starting at
bit 0 and three ten-bit states in C starting at bit 32. Do not unpack
frequencies during framing. For a tag at p, the v1 frequency range runs
from p + 50 up to p + 770, exclusive. V2 runs from p + 32 up to the header
end. Split the payload after the declared literal bytes. Require the same
records with all ranges shifted by eight after prepending an empty raw frame,
plus the new frame itself. Verify the shifted positions even on a failing suffix.

### Records with high bits set

Repeat each of these checks at offset zero and after the eight-byte shift.
For real large-text fixtures, set both v1 padding bytes to `de ad` or set
all four unused v2 bits together. Require identical fields and Apple output.
The pinned library passed both changes with and without the prefix.

Use these additional **framing-only** inputs. They have complete declared
spans but deliberately do not assert decodable FSE data. Check `frames`
through outer EOS and the appropriate unsupported result on `decode`.
Keep them in a dedicated inventory outside both the valid-stream and
malformed-label counts. Do not promote a framing observation to evidence
of valid weights, state ranges or decoded bytes.

| Kind | Construction and required fields |
| --- | --- |
| v2 | H = 32, raw = 3, counts 524289 and 524290, literal and command lengths 524291 and 524292, seven states 513 through 519, offset fields 0 and 7 giving -7 and 0. Fill the declared spans with zeros. Require split 524323 and payload end 1048615. |
| v1 | Raw = 3, counts 2147483649 and 2147483650, seven states 32769 through 32775. Zero total, both payload sizes zero, full 772-byte header. Test offset pairs -8 and 0, then 1 and -2147483648. |

Use zero for unspecified bits and bytes and append one EOS. Never send synthetic
framing-only inputs to Apple for a decode verdict.

The three unshifted data records, excluding their EOS records, are

```text
F bvx2 0 32 1048615 3 32 32 524323 524289 524290 -7 0 513 514 515 516 517 518 519
F bvx1 0 772 772 3 50 770 772 2147483649 2147483650 -8 0 32769 32770 32771 32772 32773 32774 32775
F bvx1 0 772 772 3 50 770 772 2147483649 2147483650 1 -2147483648 32769 32770 32771 32772 32773 32774 32775
```

Require one-field faults for truncating a count or size to 16 bits, a
state to eight bits, leaking an unused bit into a state or offset, and
misprinting the minimum signed offset. Keep the hand-computed records as
checks on the independent parser as well as the binaries.

### Fixed Apple records

Expected records from the two separate large-text fixtures in the pinned
[Apple self-test](../oracle/run_diff.py) are shown below. The driver must
check both these fixed records and records computed independently for fresh
streams. The v1 data start two bytes after its frequency range.

```text
F bvx1 0 772 851 61500 50 770 800 48 28 -5 -6 166 181 203 224 63 23 252
F bvx$ 851 855 855 0
```

```text
F bvx2 0 158 237 61500 32 158 186 48 28 -5 -6 166 181 203 224 63 23 252
F bvx$ 237 241 241 0
```

### Phase 2 instruction state and storage

For each block, prove that the output prefix, next instruction position,
remaining payload, block output count and remembered distance occur together
after a definite number of successful instructions. Prove the starting
history and input position come from successful steps of the outer decoder.
Start each LZVN block with that history and no remembered distance.
This fact matters even when a
later error hides the intermediate output. Both loops must preserve it.
Keep the count in the proof only.

Use a separate inspection command that keeps a compact list of completed
instructions, then prints one line at a time. Keep absolute positions and
output counts at machine width. Lengths and distances fit in 16 bits. A
one-byte no-op can still cost a whole record. The 65,536-no-op case exercises
this path. Avoid building a second buffer of formatted text. Normal decoding
must keep no trace. Do not silently drop records or add a second limit.
The runtime allocation assumptions still apply.

### Instruction records

`O block_start opcode_start next_start opcode L M source remembered before after`

Opcode is the first byte as an unsigned decimal. `source` is `set` for
an explicit distance, `reuse` for a previous-distance or match-only operation,
`keep` for literals and no-ops, and `end` for the inner end. Record the
remembered distance after each step, zero when unset. On the end record
show the last distance before discarding it. `before` and `after` count total
stream output bytes. No records for raw blocks or outer EOS. Stop on an
unsupported FSE frame exactly as decode does.

For raw `hello` followed by EOS require successful `lzvn-ops` with both
output streams empty. Prefix valid and failing instruction cases with raw
`AB`. With spare budget and unchanged distance validity, absolute input
positions shift by ten and output positions by two. A prefix can change
validity. In `V(4, 40 02 41 E)` the formerly excessive distance now gives
`ABABAB`. Distance 3 gives `ABAABA`. Distance 4 gives `far_distance` at
22. With a fixed budget of 4, the prefixed block instead fails with
`limit` at 10. Reset the remembered distance in all variants.
Adding history never sets the remembered distance for a new block.
Use the [unset-distance examples](../COMPATIBILITY.md#unset-distance-after-literals-or-at-a-block-boundary)
for this separate check. Require an individually reviewed digest for every
variant where Apple's result differs.

A raw block of `ab`, then `bvxn` with raw length 6 and payload `18 02`
followed by its inner end, then outer EOS, must produce `abababab`.
The two inspection commands must return these separate outputs.

```text
F bvx- 0 8 10 2
F bvxn 10 22 32 6
F bvx$ 32 36 36 0
```

```text
O 10 22 24 24 0 6 set 2 2 8
O 10 24 32 6 0 0 end 2 8 8
```

For the plan's sticky-distance payload `98 02 61 62 e1 21 0e f4` and its
inner end, require the following trace and the output `abababab!b!b!`.

```text
O 0 12 16 152 2 6 set 2 0 8
O 0 16 18 225 1 0 keep 2 8 9
O 0 18 19 14 0 0 keep 2 9 9
O 0 19 20 244 0 4 reuse 2 9 13
O 0 20 28 6 0 0 end 2 13 13
```

## How the driver can prove itself wrong

Keep these sources of evidence separate.

- The fixture generator records exact input bytes, independent expected
  decoded bytes for valid cases, or the violated rule and construction for
  malformed ones. Include the case ID, digest, phase, command and budget.
  The independent Python parser derives offsets and traces. Check it against
  the fixed records above. A declared size can absorb a later tag, so verify
  the expected first error on the actual bytes after each edit.
- Run the pinned library on the exact stream. Check valid results against the
  independent bytes. For malformed labels follow the [four-run procedure](../COMPATIBILITY.md#reading-apple-results)
  with capacities based on known valid sizes, fills `00` and `aa`, isolated
  bounded subprocesses and recorded return lengths and digests. A crash,
  missing run or timeout fails the suite. A zero or full result cannot
  establish rejection. Stable output does not establish correctness.
- The switchable Python candidate must implement the test interface without
  importing the driver, its parser, generators or expected records. Supply
  only the same files and arguments a real candidate sees. Do not give it
  case IDs, answer files or access to Apple. At driver review require the
  complete active suite against the clean Python double. At phase closeout
  run that same suite independently on the linked proved reference runner
  and the linked proved scalar candidate. Both real binaries must
  handle a 65,536-byte raw block and in Phase 2 a run of 65,536 no-ops
  followed by a one-byte literal and inner end. Test-double success never
  counts as a passing Rattle candidate.

### Required controls and evidence

Use the [plan's full fault matrix](decoder-plan.md#4-check-the-driver-itself).
Keep exit and position correct and substitute just the reason. In Phase 1
report `short_header` for `short_payload` at exit 12 or `header_size` for
`payload_total` at exit 14. In Phase 2 substitute `far_distance` for
`unset_distance` at exit 19 or `missing_end` for `short_end` at exit 20.
Each must fail specifically on the reason. Separately inject stray stderr
on success, stray stdout on decode and acceptance of a malformed limit.

Also ignore the output limit, shift a correct error offset by one, omit the
last record before a failure, emit the failing record, truncate or remove
an existing sentinel on rejection, retain a stale tail on success, check
aliases too early, and accept an alias on valid input. Test the original
starter. That starter exits successfully without creating the empty file.
Require a named missing-output failure and no uncaught exception. Compare
every line, status and output byte. A fault is caught only if a clean control
passes, the target case runs and the expected discrepancy occurs. Never
accept an unrelated failure. Repeat the clean run at the end.

Run the bare candidate, the explicit matching phase and a valid-only full
run with enough budget. For each valid stream encountering an unsupported
kind, require a full-run failure specifically for the correct unsupported
kind and position. Require a clean decode for every other valid stream.
Once Phase 3 closes, require full success. Count real executions from
parsed input, including the required 65,536-byte raw minimum, all frame
kinds and all phase-applicable codec reasons
except `output_overflow`. That one requires nearly 2^63 output bytes. Cover
it by proof and arithmetic helper tests at the limit and one byte beyond.
Keep `payload_overflow` in the regular file suite. Run seeded mutations of
valid cases against the independent parser and compare complete records,
exit, reason and offset. They supplement the mandatory constructed cases.
Keep a reviewed case inventory so removing a mandatory example fails even
if the total case count stays constant. Phase 2 additionally requires the
[opcode and history cases](decoder-plan.md#phase-2), all 219 defined and
37 undefined first bytes, and reviewed entries for each new Apple difference.

Pin the Apple source revision and approved library build digest in the
verification manifest before loading it. On this host the observed SHA-256
is `0fbff8b42cbb864e624305aacc6fba0ede05fe07608e674eaff7725adf2f10a5`.
Approval applies to the reviewed build only. A different build or digest
requires verification review, even at the same source revision.
For each run record the revision, candidate and library hashes,
fixture inventory digest, seed, budget, timeout,
phase, actual coverage, exit classifications and first disagreement. Keep
private corpora out of the built-in suite and run them separately at closeout.

Preserve the [three independent mutation checks](decoder-plan.md#review-and-exit-checks)
on disposable copies. For a coupled error choose a reviewed fixture outside
the concrete proof examples, keep the theorem unconditional and change the
definition, reference and scalar behavior together. An unchanged driver must
reject the successfully proved mutant. Reject proof skips, unproved modules,
added axioms and foreign dependencies. Check both linked verdicts and any
emitted axioms list. Follow the shared host coordinator and two-failure stop
rule throughout. Record pitfalls with their fixes.
