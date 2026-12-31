# Specification — rattle-lzfse

## Format Reference

The [upstream lock](UPSTREAM.lock) pins Apple's open-source `lzfse/lzfse`
at commit `e634ca58b4821d9f3d560cdc6df5dec02ffc93fd`.

## Block Types

Every LZFSE stream is a sequence of framed blocks ending with an end-of-stream marker:
- `bvx-` (`0x2d787662` LE): Raw uncompressed block (`u32` byte count + raw bytes). Included in Phase 1.
- `bvxn` (`0x6e787662` LE): LZVN-compressed block. Included in Phase 2.
- `bvx1` (`0x31787662` LE): LZFSE v1 compressed block (uncompressed FSE frequency tables). Included in Phase 3.
- `bvx2` (`0x32787662` LE): LZFSE v2 compressed block (compact packed FSE frequency tables). Included in Phase 3.
- `bvx$` (`0x24787662` LE): End-of-stream block.

## Behavioral Contract

1. **Exact interoperability on valid streams:** Every valid stream produced by Apple's `lzfse_encode_buffer` (and valid `bvx1` streams) decodes byte-for-byte identically to the original input.
2. **Valid overlapping copies are permitted:** LZ77/LZVN match copies where `1 <= distance < match_length` are valid and repeat cyclically (`ab` -> `abababab`). Copies with `distance == 0` or `distance > current_output_len` are invalid and MUST be rejected.
3. **Strict malformed-input policy vs. Apple C reference:**
   - Truncated blocks, invalid magic tags, invalid FSE frequency sums, out-of-range match distances (`distance == 0` or `distance > output_pos`), or length overflows MUST return a deterministic error (never panic, never read/write out of bounds).
   - Apple's C reference stops at `bvx$` and ignores subsequent bytes. The strict decoder rejects any trailing byte after `bvx$`. The CLI has no compatibility mode.
   - Record each deliberate difference in the [comparison ledger](COMPATIBILITY.md) with an exact reviewed input, Apple observation and required strict result. The [decoder contracts](docs/decoder-contracts.md) define the error order and byte offsets. A listed difference never waives a strict decoder check.
4. **Encoder round trip (Phase 5):** Every stream emitted by our encoder decodes identically under BOTH our verified decoder AND Apple's `lzfse_decode_buffer`.

## LZVN decoding

A `bvxn` block declares a positive raw size and a payload of at least eight
bytes. Require that entire payload, check the output limit, then interpret
only the bytes inside its declared span. The eight-byte inner end starts
with `06`. Ignore the contents of its other seven bytes. Its end must
coincide with the end of the payload and the block must produce exactly
the declared raw size.

Start every LZVN block without a remembered distance. A successful explicit
match sets it. Reuse keeps that value, as do literal-only instructions and
both no-ops. Reuse before a successful explicit match fails, even when
earlier blocks supplied output. A new explicit zero distance always fails.
Check distance against the whole output including the current literals.
The [instruction rules](docs/decoder-contracts.md#lzvn-phase-2-only) specify
the family fields and the first error for malformed input.

The instruction inspector returns the same final status as decoding, with
one record for each successful instruction, including the inner end. Keep
the completed prefix on failure. The failed instruction adds no record.

## LZFSE decoding

The [FSE contract](docs/fse-contracts.md) defines the error order, absolute
positions, decoding rules and inspection records for `bvx1` and `bvx2`.
It supersedes the old unsupported outcomes in the Phase 1 and 2 contracts.
Decoding and instruction inspection process all data blocks in order.
Frame inspection still stops at structural checks. On a complete block,
check output size and the caller's limit before any body checks.

Read 360 weights from the current frame. For v1, read the 720 bytes
starting at byte 50 and skip the two bytes before the payload at 772.
For v2, start at byte 32 and require a complete packed sequence with
fewer than eight bits left. Require exact sums of 64, 64, 256 and 1,024
in L, M, D and literal order. Never inherit a table from an earlier block.

Check the seven initial states even for an empty block. Decode up to
40,000 literals in groups of four, then at most 10,000 commands. Each
bit reader stays inside its own span. Reserve the first eight command
bytes. Check both starting positions and their high padding even if no
bits will be consumed. Accept unused literals, remaining low bits and
nonzero terminal states.

Every command reads L, M and coded D before either copy. A zero code
reuses the last distance in this FSE block. Require a positive effective
distance within the entire stream history after L literals, even when M
is zero. A successful command sets the distance for the next command.
The commands must produce exactly the declared raw length.

The `fse-tables` and `lmd-stream` inspectors report the same final status
as decoding. Each emits the frame record only after table admission.
The former emits every weight and table row. The latter emits completed
literals and commands, including the successful prefix of a failing
block. A failed write takes precedence over the codec status.
