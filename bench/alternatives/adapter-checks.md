# Decoder API checks for benchmark design

These notes refer to the revisions and files in decoders.json. They record a
source review only. Each program still needs its own build, qualification and
measurements. No performance data have been collected.

## Common capacity

Choose N from the uncompressed corpus outside the timer. Supply every eligible
program the same checked capacity C = 2 * N + 64. Fail if a capacity calculation
overflows. Keep alignment consistent across programs. Record the actual usable
capacity before and after each trial. With Rust, start with an empty Vec of
capacity C, check that the allocator reports that capacity and call clear
inside the measured loop. Require stable capacity and pointer. An allocation
counter in a separate qualification build should detect hidden scratch
allocation even if the destination stays put.

The reason for C is in the pinned Rust Vec implementation of LzWriter, in
src/lz/writer.rs at lines 144 to 174. At current output length K and match
length M, reserve takes K + M + 32 additional bytes. A Vec can therefore need
space for 2*K + M + 32. Since K + M is at most N, C covers that call. It also
covers the literal calls with 32 bytes of slack. Check C against future source
revisions. Give every codec this same capacity. Also test a separate tight
N + 64 run to show the effect of a smaller application budget.

Read N only in test-equipment code. No codec sees an expected size argument
in addition to its input and available output space. Pre-touch the full input,
destination and reusable work buffers. Include all required resets inside the
timer. Validate every length and consume the written bytes. Check guards outside
the advertised capacity. For other codecs the suffix inside C can be unspecified.
Require Rattle's own stronger no-suffix-change guarantee in its direct tests.

## Entry points to qualify

| ID | Entry | Result and work inside the timer |
| --- | --- | --- |
| apple | lzfse_decode_buffer | Check returned count. Pass scratch of lzfse_decode_scratch_size. Leave normal clearing in place. |
| rust | LzfseDecoder::decode_bytes | Check Ok count and Vec length. Reuse the decoder within one batch. Clear each slot's Vec inside the timer. |
| zazz | lzfse_zazzcat_decoder_decode | Reuse a context. Check status and decoded_length. Its header allows spare bytes to change. |
| ex | lzfse_decode_buffer_with_status and plain decode | Supply scratch. Check status and output length. Qualify as a fork. |
| crush | lzfse_decode_buffer with scratch and Rust decompress_into | Test both public paths. Record C allocation in the Rust path. Count the engine once. |
| ferro2 | decompress_lzfse | Check both Decoded.consumed and Decoded.produced, including EOS. Report v1 separately as unsupported. |
| keramics | LzfseDecoder::decompress | A successful Result returns unit. Read the public uncompressed_data_size after every call. Spare capacity avoids an exact-fill early return before EOS. |
| apfs | DecompressInto | Require no error and the returned count. Keep internal construction of decoder inside the timed call. |
| fmos | libfmos_lzfse_decompress | Initialize its in-out size with C for every call. Check status, error and resulting size. |
| cgo | DecodeInto and DecodeBufferWithScratch | Include the Go to C call, status path or scratch handling. Check count, bytes and the linked C engine. |
| java | Decode.lzfse_decode_buffer | Set byte order, reset views, include scratch construction and check the count with spare room. No LZVN support. |
| seven | CDecoder::Code | Set LzvnMode false for standard streams. Give the compressed length and a null output-size hint. Bound the sink by C. Require S_OK, flush and exact sink count. |
| compcol | Decoder::decode and finish | Include reset, input accumulation, history, output buffering and all copies to the caller through Done. Reject a stalled drain. |

Apply the [primary admission test](../README.md#qualify-each-implementation)
to each candidate, including related versions. The labels in decoders.json
identify APIs to inspect. They do not confer eligibility.

- A buffer or growable API qualifies if the caller supplies every output
  slot and its storage remains fixed. A bounded in-memory stream also
  qualifies if it drains into that storage. Test 7-Zip and compcol this
  way. A history window or buffered block counts as timed scratch. A
  required separately materialized whole-file output belongs in the
  allocating group, as do the owned-result Go and Swift interfaces.
- Qualify ex, crush and cgo as distinct modified C implementations if their
  linked decoder code differs. Count a binding to the identical engine
  only once. Retain each alternative API result in the supporting data.
- The [primary files](../sources/encoded.json) contain v2 and end markers
  only. Include ferro2, seven and compcol despite missing v1, and Java
  despite missing LZVN, if they pass all other checks. Test the full frame
  sequence and output of every primary file regardless of advertised
  support. Keep missing formats visible in the secondary reports.

For untimed qualification only, alternate source, fill, size and tag
order within a process to expose stale history. A zero return on a
nonempty output is a failure. Report the handling of empty results.
During timing use the separate [process and slot rules](../timing.md).

## Local tool inventory

GCC 16.2.1, Clang and LLD 23.1.5, rustc and Cargo 1.101.0. Go 1.26.11 is
installed with mise. Invoke that version explicitly so no global setting is
changed. Swift, Java, Kotlin, MoonBit and perf were absent from PATH at this
check. dotnet reported no installed SDK. Determine project-local tooling before
making exclusions. This does not establish runtime eligibility or CPU support.

## Rebuild observations, 30 December 2026 UTC

The first complete rebuild of the 27 native configurations and the
three Rattle programs passed the 55-file untimed pool. The pool contains
only `bvx2` blocks and end markers. Four configurations failed additional
[smoke checks](../smoke.py) outside that pool.

- Both pinned Keramics revisions failed the Apple stream converted to a
  772-byte `bvx1` header. In each revision, `read_block_v1_header` in
  `src/lzfse.rs` enters after the eight-byte prefix and reads 42 bytes.
  It then resets the offset to absolute byte 42. The frequency table in
  the first block starts at byte 50. The reported end of the table is
  762, while the payload starts at 772.
- Both 7-Zip compiler builds failed the 11-byte raw example. In the
  pinned `CPP/7zip/Compress/LzfseDecoder.cpp`, lines 70 through 88,
  `DecodeUncompressed` does not reduce the remaining size after a read.
  The next iteration asks for 11 bytes again and only the four-byte
  end marker remains.

Retain these results in the format-specific report. Neither decoder gets
credit for a failed case. Both remain in the primary comparison because
they passed all 55 actual primary streams. Recheck support after a source
or pool change. The validator controls use a known successful V2 packet,
including a positive check with the same alignment as the negative cases.
