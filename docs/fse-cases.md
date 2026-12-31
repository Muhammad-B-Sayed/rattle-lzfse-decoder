# Proposed Phase 3 comparison cases

These cases support the [architecture review](fse-plan.md). The dedicated
verification change will add exact entries to the [ledger](../COMPATIBILITY.md)
and pin every input and observation before scoring a candidate. This
proposal grants no exceptions. A zero return from Apple does not prove
that the input is invalid.

## Proposed decisions

| Property | Decision | Reason |
| --- | --- | --- |
| V2 header ends at byte 32 | Reject first or later | Require explicit tables per block. Apple can reuse tables on later blocks. |
| One missing alphabet with explicit weights, any wrong sum | Reject | No row may depend on an old table. |
| Extra whole weight byte | Reject | The 360 codes must reach the final byte. |
| Up to seven unused high bits in that final weight byte | Accept any value | They are outside the last code. |
| State at or above the table length | Reject | A lookup must select an existing row. |
| Literal count not divisible by four | Reject | The four-lane decode must not manufacture uncounted symbols. |
| More than 40,000 literals or 10,000 commands | Reject | Use the published block bounds. |
| Offset outside the version's range or nonzero high bits omitted by the offset | Reject | These bits are outside the logical stream. |
| A negative initial literal cursor or a pull outside its own span | Reject | The preceding header is not data. |
| Command span shorter than eight bytes, initial cursor below 64 or a pull using the first 64 bits | Reject | Reserve the encoder's prefix, including for an empty command list. Apple accepts some shorter spans and some pulls into this prefix. |
| Nonzero prefix bytes, unread low bits or bytes, valid nonzero terminal states | Accept | Neither input reader needs to consume those bits to define the answer. |
| Unused decoded literals, including nonzero bytes or more than three | Accept | Only the commands select output bytes. |
| L exceeds the remaining literal count | Reject | Scratch contents cannot supply literals. |
| Zero coded D before any explicit D, or effective D beyond history after literals | Reject even when M is zero | Each command updates or reuses the current distance. |
| Zero commands and zero raw bytes | Accept with valid counts, weights, states and spans | No command or output is needed. |
| Sum of L + M differs from the declared raw size | Reject | Respect the frame's exact output bound. |

For Phase 5 test the encoder's stronger conventions separately. Its
output should have the eight zero bytes, no residual data bits, zero
terminal states and zero through three unused zero literals.

## Reproduce the basic examples

Start with a single block followed by one `bvx$`. Use raw count 4,
four literal slots, one command, zero offsets, zero initial states,
an empty literal span and eight zero command bytes. Set every weight to
zero except L[4] = 64, M[0] = 64, D[1] = 256 and literal[88] = 1,024.
Each transition consumes zero bits. Both the declared and decoded result
are four bytes, ASCII `XXXX`. For v1 write total payload 8 and both tail
bytes zero. For v2 encode zero with two zero bits and these large weights
w with the 14-bit number `15 + 16 * (w - 24)`, low bit first. The weight
span is 96 bytes and H is 128.

The same block in v2 with no weights and H = 32, including the outer
end, is exactly

```text
62767832 04000000 0400000000010070 0000000000080070
2000000000000000 0000000000000000 62767824
```

For each multi-block example concatenate the frames, dropping intermediate
outer end markers. To change X to Y move all the literal weight to index
89. For a raw spacer use raw `abc`. For the LZVN spacer use raw count
3 and payload `e3 61 62 63 06 00 00 00 00 00 00 00`.

Use only the pinned Linux library. Run four isolated observations per
input, both zero and AA output fills at each capacity. All byte values
in the descriptions are decimal unless written as hex. The names below
are proposed regression IDs. Keep the actual input and output digests
in the reviewed verification manifest.

## Observed results and proposed ledger entries

For this table I ran both v1 and v2, with capacities 1,088 and 5,120.
Use the basic example above unless overridden. If a symbol changes,
move its entire weight to the new symbol. Recompute header and payload
sizes. Use zero bytes unless specified. X repeated n times is written
as X×n. A result of "zero return" describes a length, never output bytes.
All four calls agreed for each input.

| ID | Change | Apple result | Proposed result |
| --- | --- | --- | --- |
| L1 | Set literal count 1, L = 1, M = 3 | X×4 | Reject count |
| L0 | Set literal count 0, still consume 4 | Four zero bytes | Reject literal overdraw |
| unused4 | Set literal count 8 | X×4 | X×4 |
| unused3 | L = 1, M = 3, leave three X bytes | X×4 | X×4 |
| extra-bits | Literal byte FE, command bytes eight zeros then 81 in hex | X×4 | X×4 |
| states | Set four literal then three command states to 1 through 7 | X×4 | X×4 |
| prefix | Replace eight command bytes with ASCII JUNKTEST | X×4 | X×4 |
| short7 | Use seven command bytes | X×4 | Reject prefix length |
| short6 | Use six command bytes | Zero return | Reject prefix length |
| prefix-pull | Use L symbol 16, literal and raw counts 16. Two bits needed, none above the prefix. | X×16 | Reject command read |
| command-one-bit-short | Same as prefix-pull with nine command bytes and offset -7 | X×16 | Reject command read |
| command-exhausted | L symbol 19, nine commands, literal and raw counts 540. Needs 72 bits in eight bytes. | X×540 | Reject command read |
| lit-one-bit-short | Split the X weight equally with Y. One literal byte, offset -5. | X×4 | Reject fourth literal read |
| lit-four-bits | Same split, one literal byte and offset -4 | X×4 | X×4 |
| lit-empty-read | Same split, no literal bytes, offset zero | X×4 | Reject first literal read |
| M0-reuse | Split D between 0 and 1 with 128 each. Start D state at 128. Use two commands, nine command bytes, offset -6, eight literals and eight output bytes. | X×8 | X×8 |
| M0-unset | Use D symbol 0 | Zero return | Reject unset distance |
| M0-bits | Use D symbol 5 and eight zero command bytes at offset zero | Zero return | 12 d_bits at 779 in v1 and 135 in v2 |
| M0-far | Same symbol, nine zero command bytes at offset -7 | Zero return | 19 far_distance at 780 in v1 and 136 in v2 |
| empty | Prepend raw abc. Set raw, literal and command counts to zero in the FSE block. | abc | abc |

For M0-reuse the first D symbol is one. Its state becomes zero, so the
second command reuses distance one. Neither command copies a match.
For M0-bits and M0-far move the 256 weight to D[5]. That symbol has
base 6 and needs one extra bit. Eight bytes leave none beyond the
prefix. With nine bytes the available bit is zero and the effective
distance 6 exceeds the four bytes of history. The pinned library
returned zero for both, so that observation cannot choose the reason.
For the split literal cases every transition needs one bit. The fourth
pull in lit-one-bit-short would leave the literal span. The header ending
in zeros can hide this error in a final output comparison.

For the following v2 cases I used the same capacities and fills.

| ID | Construction | Apple result | Proposed result |
| --- | --- | --- | --- |
| omit-first | H = 32 block alone | Zero return | Reject missing weights |
| omit-later | Basic v2, then H = 32 | X×8 | Reject second block |
| zero-L, zero-M, zero-D, zero-X | Basic v2, then another v2 with all weights of the named alphabet zero, other three unchanged | X×8 in each case | Reject second block's sum |

I checked table reuse separately at capacities 128 and 4,160. With a v1
or v2 predecessor, an optional raw or LZVN spacer, then two H = 32
blocks, Apple produced X×12 or X×4, abc, X×8. Switching the first table
to Y changed all the X bytes to Y. Adding a new explicit block with Y
after the spacer changed only subsequent output. A raw or LZVN block
without any preceding FSE table did not supply one. A new explicit
distance table containing only the reuse symbol returned zero after
a good predecessor. Table retention does not carry the previous D value.

The strict decoder proposed here deliberately rejects the successful
inheritance cases. The verification change must keep their individual
Apple outputs visible, including the cases with intervening blocks.

## Starting cursors with no pull

These additional examples use the same four Linux observations at
capacities 1,088 and 5,120. Start with the basic single-symbol block.
Run every row with offset -1 and -7 for both v1 and v2, and also with
-8 for v1. Change only the specified reader's offset. An empty literal
span still needs a valid cursor even when all symbols cost zero bits.
Each row names a family. Append the version and signed offset to its ID.

| ID | Change | Apple result | Phase 3 result |
| --- | --- | --- | --- |
| eight | Eight command bytes, negative command offset | X×4 | Reject command cursor below 64 |
| nine | Nine command bytes, negative command offset | X×4 | X×4, including v1 with cursor 64 |
| no-commands | As eight, but set both counts and raw size to zero and prepend raw abc | abc | Reject command cursor below 64 |
| no-literals | Empty literal span, negative literal offset | X×4 | Reject negative literal cursor |
| one-literal-byte | One zero literal byte, negative literal offset | X×4 | X×4, including v1 with cursor zero |

For each version I also set the last byte to hex 80 and the corresponding
offset to -1, first with one literal byte, then independently with nine
command bytes. Both cases returned zero on all calls. The decoder must
reject high padding in the selected span. The check follows the cursor
check and precedes any table-driven reads.

## Distance replacement on commands with no match

Use three commands, four literals and raw count 6. Set L[1] = 64,
M[0] = M[3] = 32, D[0] = D[1] = 64, D[2] = 128, and X[88] = X[89] = 512.
All other weights are zero. Start the literal states at 0, 512, 0, 512
and use one zero byte with offset -4. Start L and M at 0 and 8. The
literal sequence is XYXY. The three M values are 0, 0, 3.

| ID | Initial D state | Zero command bytes and offset | D codes | Result |
| --- | ---: | --- | --- | --- |
| replace | 96 | 9 and 0 | 1, 2, 0 | XYXYXY |
| repeat | 80 | 10 and -7 | 1, 1, 0 | XYXXXX |
| unset | 0 | 10 and -7 | First code 0 | Reject first command |

Test both orders of replace and repeat, swapping versions between
blocks. Use v1 first and v2 first. Repeat each with raw AB between the
blocks, and with the second block replaced by unset. In 16 such streams,
at capacities 192 and 4,224 with both fills, Apple returned the exact
concatenation on the eight valid inputs and zero on the other eight.
Ignoring a distance update when M = 0 would lose the difference.

## High record count with no new output

Prepend one raw A byte. Use the basic v2 layout with L[0] = 64 instead
of L[4] = 64, raw count zero, 40,000 literals and 10,000 commands.
Keep M = 0, D = 1 and X, and all widths zero. This 136-byte block
uses the history byte to validate D and adds no output. I checked 1,
2, 16 and 64 repetitions at capacities 65 and 4,097 and both fills.
Apple returned A each time. A single block produces 50,000 body
records. Use this case for bounded inspection and driver-limit tests.
