# Apple comparison cases for decoder review

The [contract](SPEC.md) defines the strict decoder. This ledger records
where its required result differs from the pinned Apple library.
There is no compatibility mode.

## Deliberate differences

Each row names one case. The phase gives the first point where the decoder
can test that rule. The driver must check the expected error even for a listed
case. An entry explains Apple's result. It never excuses a candidate mismatch.

| Case ID | Phase | Input or edit | Evidence from the pinned Apple decoder | Required strict result |
| --- | ---: | --- | --- | --- |
| `eos.extra` | 1 | Append `?` after raw `A` and EOS | Returns `A` | Trailing bytes |
| `eos.twice` | 1 | Append another EOS after raw `A` and EOS | Stops at the first EOS | Trailing bytes |
| `eos.concat` | 1 | Append a complete second stream after raw `A` and EOS | Returns only `A` | Trailing bytes |
| `v1.total` | 1 | Change the large-text v1 total at byte 8 from 79 to 80 | Returns all 61,500 bytes | Inconsistent length |
| `lzvn.unset.short` | 2 | After raw `ab`, start a new block with `f4` before its inner end | Four bytes depend on destination fill | Invalid distance |
| `lzvn.unset.long` | 2 | After raw `ab`, start a new block with `f0 00` before its inner end | Sixteen bytes depend on destination fill | Invalid distance |
| `lzvn.unset.spill` | 2 | After a three-byte literal, use `f4` with no previous D, then another literal | Stable but invalid, matches later input bytes | 19 `unset_distance` at 16 |
| `lzvn.unset.spill.xy` | 2 | Replace the later D and E characters with X and Y in the preceding case | Stable but invalid, two earlier output bytes also change | 19 `unset_distance` at 16 |
| `lzvn.unset.literal.short` | 2 | Long literal of 16 bytes, then `f4` | Fill-dependent | 19 `unset_distance` at 30 |
| `lzvn.unset.literal.long` | 2 | Long literal of 16 bytes, then `f0 00` | Fill-dependent | 19 `unset_distance` at 30 |
| `lzvn.unset.reset.short` | 2 | After an LZVN block that set D, start the next with `f4` | Fill-dependent | 19 `unset_distance` at 36 |
| `lzvn.unset.reset.long` | 2 | After an LZVN block that set D, start the next with `f0 00` | Fill-dependent | 19 `unset_distance` at 36 |
| `lzvn.unset.sticky` | 2 | The 13-byte sticky-distance example, then a fresh block starting with `f4` | The final four bytes depend on destination fill | 19 `unset_distance` at 40 |
| `lzvn.unset.gap` | 2 | A block setting D to 2, raw `CD`, then a new block starting with `f4` | The final four bytes depend on destination fill | 19 `unset_distance` at 46 |
| `v1.raw` | 3 | Set the large-text v1 raw count to 1 | Returns all 61,500 bytes | Inconsistent length |
| `v2.raw` | 3 | Set the large-text v2 raw count to 1 | Returns all 61,500 bytes | Inconsistent length |
| `fse.undersum` | 3 | Change the literal weight at offset 324 in the large-text v1 example from 43 to 42 | The [frequency check](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_fse.h#L560-L568) permits an undersum. The Linux probe returned 61,500 bytes. Of these, 52,502 differ from the source. | Invalid table sum |

For the first two unset-distance cases, set the block's raw count to the match length
and its payload count to the instruction width plus eight. The [match-only
branches](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzvn_decode_base.c#L511-L535)
bypass the [distance check](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzvn_decode_base.c#L427-L433).
With output initialized to `00` or `aa`, the pinned library returned the
prefix and copies of that fill byte. Neither output defines a valid match.

### Unset distance after literals or at a block boundary

The [Phase 2 pins](oracle/phase2.json) identify each input and both observed
output lengths and hashes, in fill order `00` and `aa`. The runner requires the
same observation at the larger capacity. The sticky example sets D to 2,
copies a literal, keeps D through a no-op, then reuses it. A second frame
has the output history but starts with no D.

For the gap case, use the same first frame as the reset case below. Insert
raw `CD` before the next frame, whose declared count is 4. At both capacities
the library returned `ababababCD` followed by four copies of the fill byte.
An intervening raw frame cannot supply a distance.

For these constructions always append `06` and seven zero bytes to each
instruction sequence. Set the payload count to that entire length. End the
stream with one `bvx$`. For the long literal use `e0 00` and ASCII
`abcdefghijklmnop`, then the faulty match. Declare 20 or 32 raw bytes.
For the reset cases use `98 02 61 62` in the first frame with raw count
8, then the faulty match alone in a second frame with raw count 4 or 16.

For `lzvn.unset.spill` declare 10 raw bytes, payload size 17 and instructions
`e3 41 42 43 f4 e3 44 45 46`. In the paired case change only `44 45` to
`58 59`. Both must stop at the same instruction. The only completed
record is `O 0 12 16 227 3 0 keep 0 0 3`. The failed match emits no record.

The pinned Linux library gave these bytes at both 64 and 4096 bytes of
capacity with fills `00` and `aa`.

| Case | Observed Apple bytes |
| --- | --- |
| Original | `41 42 43 f4 e3 44 45 44 45 46` |
| Paired | `41 42 43 f4 e3 58 59 58 59 46` |

Apple's [wide literal copy](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzvn_decode_base.c#L592-L603)
can leave later input bytes in the destination. A match with no distance
can therefore look stable or depend on the initial fill. Agreement across
four runs never supplies expected bytes or overrides the independent label.

### Matching a reviewed case

The verification commit must tie each case ID to exact fixture bytes by
digest, expected Apple result class, strict reason and phase. A pending
observation cannot authorize an exception. Require a reviewed entry for
each new disagreement, including generated variants. No prefix matches,
blanket exemptions for an error class or automatic updates from a failing run.

## Cases that must agree

- V1 includes both padding bytes at offsets 770 and 771. Accept nonzero
  values. Removing the two bytes from the example made Apple return zero.
- Ignore bits 63 of A and B and bits 62 and 63 of C in the v2 header. Ignore
  the contents of the seven bytes after LZVN `06` but require the full width.
- V1 bit offsets at 28 and 40 are signed little-endian i32 values. Accept
  offsets from -8 through 0 when the span contains enough bits and the unused
  high bits are zero. With -8 the last byte must exist and be zero. The
  [pinned reader](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_fse.h#L294-L325)
  admits this case. I confirmed it by appending a zero byte to the empty
  literal span of the v1 conversion of 5,000 copies of `a`, increasing the
  literal and total byte counts by one and setting the literal offset to -8.
  V2 encodes only -7 through 0.
- Test zero and one-byte literal spans using Apple's encoding of 5,000
  copies of `a` and 4,000 copies of `ab`. The observed pairs of byte count
  and offset were 0 with 0, and 1 with -4. Both decode four literal symbols.

## Reading Apple results

Use separate bounded processes on the same bytes with two different output
capacities and both fill bytes at each capacity. Pick capacities above the
known good length without allocating from a malformed header. Preserve all
four lengths and output digests. Classify each zero or full-capacity return
before comparing bytes. Classify positive shorter outputs as stable acceptance
only if lengths and bytes agree across runs. For an independently invalid
case this is the class "stable but invalid" and requires an exact ledger
entry and observed digest. Flag fill-dependent output separately. Fail on
other inconsistencies, crash, timeout or missing runs.

A zero return alone cannot distinguish empty success from rejection. Check
structure independently and pair empty cases with a nonempty raw sentinel
where the targeted condition is preserved. For ambiguous cases retain the
observation and require independent evidence for the expected label.
For undefined opcodes, zero or excessive explicit distance and a missing
inner end, the library returned 64 at capacity 64 and 4,096 at capacity
4,096 in the local probes. A full-capacity return is inconclusive, never
evidence of decoded bytes. Test valid inputs with spare room.

## Phase 3 comparison ledger

The [exact manifest](oracle/phase3.jsonl) records 712 additional cases
in review order. Its SHA-256 is
`6ee13a57ebe90393fa52b1f6aa0db282bdc8aecb8ed1bfd1248931a81c32cc51`.
Each case fixes its input hash, original byte length, limit, strict result,
record hashes and four isolated Apple observations. The [packet definitions](oracle/fse_cases.py)
give the byte construction. A candidate must match the strict result
even when Apple returns stable output. No entry covers an unlisted input.
The migration map also binds all 85 Phase 2 trials which used to return
unsupported. Original Phase 2 pins remain in force for earlier observations.

These groups summarize the 193 new cases in which our profile rejects
the stream or budget and Apple returns a stable positive length. Each
linked example points to a specific manifest line. Each count includes
any named conflict repairs and shifted variants. Repeated bytes can test
different limits or different checks.

| Reason | Cases | Example | Position | Apple bytes | Why the results differ |
| --- | ---: | --- | ---: | ---: | --- |
| `command_cursor` | 12 | [eight.-7.v2](oracle/phase3.jsonl#L108) | 128 | 4 | Command cursor starts below 64, including when no pull follows. |
| `command_prefix` | 6 | [short7.v2](oracle/phase3.jsonl#L96) | 128 | 4 | Only seven bytes supplied for the reserved prefix. |
| `d_sum` | 3 | [sum.D.-1.v2](oracle/phase3.jsonl#L134) | 32 | 4 | The D alphabet has too few states. |
| `l_bits` | 10 | [prefix-pull.v2](oracle/phase3.jsonl#L97) | 135 | 16 | L would consume reserved command bits. |
| `l_sum` | 4 | [sum.L.-1.v2](oracle/phase3.jsonl#L130) | 32 | 4 | The L alphabet has too few states. |
| `limit` | 6 | [repair.frame](oracle/phase3.jsonl#L222) | 0 | 4 | The CLI limit rejects a block that fits the larger Apple buffer. |
| `literal_bits` | 12 | [lit-empty-read.v2](oracle/phase3.jsonl#L102) | 130 | 4 | The literal reader would cross the declared start. |
| `literal_cursor` | 10 | [no-literals.-7.v2](oracle/phase3.jsonl#L111) | 128 | 4 | The literal offset would start before the span. |
| `literal_group` | 5 | [L1.v2](oracle/phase3.jsonl#L87) | 0 | 4 | The declared count does not form complete groups of four. |
| `literal_overdraw` | 8 | [L0.v2](oracle/phase3.jsonl#L88) | 135 | 4 | A command requests more literals than declared. |
| `literal_overrun` | 10 | [flip.2.1132](oracle/phase3.jsonl#L633) | 141 | 5001 | L does not fit the raw count. |
| `literal_sum` | 6 | [sum.X.-1.v2](oracle/phase3.jsonl#L136) | 32 | 4 | The byte alphabet has too few states. |
| `m_bits` | 6 | [anchor.m.v2](oracle/phase3.jsonl#L156) | 137 | 328 | M would consume reserved command bits. |
| `m_sum` | 5 | [sum.M.-1.v2](oracle/phase3.jsonl#L132) | 32 | 4 | The M alphabet has too few states. |
| `match_overrun` | 4 | [flip.2.1137](oracle/phase3.jsonl#L638) | 142 | 5032 | M does not fit the raw bytes remaining after L. |
| `missing_weights` | 19 | [omit-later](oracle/phase3.jsonl#L171) | 168 | 8 | An earlier FSE block supplied table contents. |
| `raw_count` | 67 | [order.next.2.limit](oracle/phase3.jsonl#L393) | 0 | 7 | The completed commands do not fill the declared raw size. |

A zero return is inconclusive. For example both M0-bits and M0-far
give zero in both versions. Our first case requires a missing bit error
and our second requires an excessive distance error. The [boundary cases](docs/fse-cases.md)
give the exact constructions and expected positions. The complete
manifest also records Apple successes with nonzero terminal states,
unread data, and mixed histories, which must produce matching bytes.
