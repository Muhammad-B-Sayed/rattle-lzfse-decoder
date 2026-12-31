# Decoder plan for phases 1 and 2

This is the original design proposal. The [code map](../PORTING.md) and
[proof scope](../PROOF_SCOPE.md) describe the implemented decoder.

Phase 1 will find every block boundary and decode complete uncompressed streams.
Phase 2 will add LZVN, including matches that reach into earlier blocks.
A stream that needs an unfinished decoder must never succeed with partial output.

This is a proposal for the Plan/Architecture review. It leaves [the contract](../SPEC.md),
[proof scope](../PROOF_SCOPE.md) and [pinned versions](../UPSTREAM.lock) unchanged.
The [comparison ledger](../COMPATIBILITY.md) gives specific cases for review.
Link it from `SPEC.md` in the separate Spec/Proof Design change, subject to
both reviews and a passing candidate run. Plan approval alone cannot change
the contract.

## Where we start

At `87d4c2177a381535c3d10a42fcb72a9af3da9873`, the proved starter builds.
[format](../format/src/lib.rt) reads a little-endian word and identifies tags.
Its [spec module](../format/specs/Lib.antt) is a placeholder. The [CLI](../cli/src/main.rt)
checks a constant end marker. Neither establishes that file decoding works.

The [Apple self-test](../oracle/run_diff.py) passed seven cases. They contained all
four data tags and each ended in `bvx$`. One case converts a real v2 block to v1.
The current candidate path runs a binary on **all** formats and compares output
to the source data. It lacks staged expectations, strict error cases, timeouts
and a live Apple decode on the candidate path. A green self-test cannot fill those gaps.

## One reference decoder

- Keep the compact executable `#![total]` reference in `format/`. Give it one
  mathematical definition in `format/specs/` for AnTT contracts. The reference,
  scalar implementation and later wide implementations must prove equality to
  that same definition on every input, including errors. Require the public
  clause `result ≡ specs.decode budget input` without preconditions. Define
  it independently of executable code. Prove concrete examples against the
  definition itself, including the three LZVN examples below. Reprove earlier
  cases at each phase. Remove unsupported from the result when Phase 3 closes.
- The strict API `decode(src, max_out)` returns the complete owned byte vector
  or a specific error. Grow the private buffer only as needed, within the
  checked budget. Drop it on failure. Never reserve an untrusted declared size.
- A later `decode_into(src, dst)` uses the same result definition with budget
  `dst.len()`. Success returns the exact count, fills that prefix and preserves
  the suffix. Bound wide writes by the block end. Failure returns the same
  error with no count. Treat the caller's scratch contents as unspecified on
  failure. This permits single-pass writes without promising a rollback.
- `decoder/` depends on `format/`, later also on `lzvn/` and `fse/`. The latter
  two depend on `format/` for types and contracts. Keep the reference independent
  of those implementations. The audited `#[unconfined]` CLI handles only
  arguments, files, serialization and exit codes. Its decode command calls
  `decoder::decode` directly. Forbid pre-validation, calls to the executable
  reference and Apple C fallbacks. Publish output only after successful decode.

### Error order and CLI

Use `<bin> decode INPUT OUTPUT [--max-output N]`. Propose a 256 MiB default
for the CLI. N is a decimal byte limit, including zero. The caller can raise
it for larger streams. The proof takes the limit as an argument. Use checked
64-bit counts throughout, including cumulative output across blocks.

| Exit | Meaning |
| ---: | --- |
| 0 | Success |
| 2, 3 | Bad arguments, file I/O failure respectively |
| 10 | Unsupported block, with kind |
| 11, 12, 13 | Missing outer EOS, truncated input, unknown tag respectively |
| 14, 15 | Inconsistent lengths, arithmetic overflow respectively |
| 16, 17 | Trailing bytes, output limit exceeded respectively |
| 18, 19, 20 | Undefined instruction, invalid distance, invalid inner end respectively |

Emit a stable reason and zero-based input offset for decoder errors. Use the
current tag start for block errors, the input length for a missing EOS, and
the first extra byte for trailing data. Require the exact exit, reason and
offset in tests. A signal, timeout, I/O error or unexpected status always
fails a decoder test.

For each block, both decoders stop at the first failed check in this order.

1. No bytes left means missing EOS. One to three means truncated tag. Identify
   the full tag or reject it. At EOS accept only if no bytes follow it.
2. Check the fixed header, then the variable header size and span, then size
   arithmetic and redundant fields. Check the declared payload spans in order.
   Then for `bvxn` require positive raw length and at least eight payload
   bytes, in that order. These are framing checks even in Phase 1. An absent
   declared span is truncation. A fully present span with an impossible size
   is an inconsistent length.
3. Return unsupported for a framed kind outside the phase. Otherwise check
   representability of cumulative output, then the whole block's raw count
   against the remaining budget, then decode instructions. Advance only after
   success. Never search payload bytes for a tag.

Test a complete `bvxn` frame declaring `0xffffffff` output bytes with an
eight-byte payload starting with `0x70`. Phase 1 returns unsupported. Phase 2
returns capacity exceeded at the default budget and undefined instruction
with sufficient budget. A short payload span wins over both errors.

## Phase 1

### 1. Prove framing for all five tags

Define a checked frame with kind, start, header end, payload end, declared raw
length and any subranges below. All offsets in the table are byte offsets from
the tag. Read unsigned integers little-endian unless marked signed.

| Tag | Header including tag | Boundary rule |
| --- | --- | --- |
| `bvx-` | 8 bytes | The u32 at 4 counts both payload and output bytes. Zero is valid. |
| `bvxn` | 12 bytes | Raw count at 4, payload count at 8. Only the latter advances the input. |
| `bvx1` | **772 bytes** | Raw count at 4. Require total at 8 to equal the checked sum of literal bytes at 20 and LMD bytes at 24. Frequencies occupy bytes 50 through 769. Consume both tail padding bytes. |
| `bvx2` | 32 fixed bytes, then packed frequencies | Read u64 words A, B, C at 8, 16, 24. The low 32 bits of C give the whole header size H. Require 32 ≤ H ≤ remaining input. Literal bytes are bits 20 through 39 of A, LMD bytes are bits 40 through 59 of B. Raw count is at 4. |
| `bvx$` | 4 bytes | No payload. Succeed only at the exact end of input. |

LMD means literal length, match length and distance. For both FSE formats,
keep the frequency span, literal span and LMD span separate. Record counts,
states and signed starting bit offsets for the later decoder. Bounds alone
say nothing about whether those tables or bit streams decode.

For each read, establish that the cursor is in range, then compare the width
to the bytes left **before** adding. Apply that rule separately to each span
and to cumulative output. Add both v1 payload counts in u64. Reject sums over
`u32::MAX` before comparing the total. Prove ordered spans, exact next offset,
and strictly fewer bytes remaining on every continuing step, even for empty
blocks. Use remaining input bytes to bound recursion in the AnTT stream and
instruction definitions. Use a separate byte-count measure for each copy loop.

Test the `block_header` checkpoint against independently computed offsets.
Include every truncated prefix of representative headers, one-byte-short
payloads, `0xffffffff` counts on tiny inputs, inconsistent v1 totals, 770 vs
772 bytes, v2 sizes 31, 32 and past the end, and mixed blocks followed by EOS.
A v2 size of 32 frames an empty frequency span. Defer its meaning to Phase 3.

Expose the proved parsers via two read-only commands. The CLI serializes one
record per line. Both use the same parsing functions as the actual decoder.

| Command | What the driver must compare |
| --- | --- |
| `<bin> frames INPUT` | All frames through EOS, even after unsupported kinds. Compare kind, absolute start, header end, payload end, raw length, frequency, literal and LMD ranges, counts, states and signed bit offsets. |
| `<bin> lzvn-ops INPUT` in Phase 2 | Each instruction in raw/LZVN streams, including no-ops and inner ends. Compare block and instruction offsets, consumed bytes, L, M, distance source, effective D and output position. |

Use an independent parser in the verification commit for expected records,
cross-checked against hand-calculated examples. Follow each compressed kind
with raw `SENT` and EOS. Require Apple to return the complete payload followed
by `SENT` and the framing walk to reach both final tags. Include a v1 example
with the two pad bytes removed. Apple returned zero on that example.
Test malformed frames through both `frames` and `decode` with the bad frame
first or after supported blocks. Require the exact framing error before
unsupported. Swapping the 28 and 51 byte spans must fail the record comparison
even though their sum is unchanged.

### 2. Prove uncompressed decoding and strict errors

For each raw block append exactly its declared slice. The loop invariant states
that the output equals the concatenation of every completed raw payload and
the cursor points to the next tag. Prove preservation of the prefix, exact
bytes copied, count, termination and all error branches. Add functional
contracts for the starter's word reader and tag classifier.

| Input | Required result |
| --- | --- |
| `bvx$` alone, empty raw blocks, adjacent raw blocks | Success, including an actual zero-byte output file for empty output |
| Raw bytes containing `bvx$`, NULs or other tags | Copy them verbatim |
| Empty input, short tag, header or payload, missing EOS | Distinct deterministic missing-end or truncation errors |
| Unknown full tag, inconsistent sizes, overflow, exhausted capacity | Specific error for the first failed check |
| Any byte after EOS, including a second EOS or a second stream | Strict trailing-data error |
| Well-framed compressed block, even after a raw prefix | Explicit unsupported-kind error for that phase, no partial file |

Apple [returns at the first EOS](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_decode_base.c#L337-L346).
Require the strict candidate to reject any suffix. Test the inconsistent v1
total and every unset-distance reuse in the [ledger](../COMPATIBILITY.md).
Accept nonzero padding and unused bits there without changing parsed fields
or output. A required padding byte still counts towards the frame size.

### 3. Make the comparison trustworthy

Review the driver in a dedicated verification commit under `oracle/`.
Have both reviewers inspect that diff independently of the decoder changes
before counting a candidate verdict. Keep changes to expected outcomes,
protected fixtures and the lock file separate from implementation work.

1. Keep `--selftest` reference-only and mutually exclusive with `--candidate`.
   No arguments, missing library or executable, empty suites, lost coverage or
   skipped mandatory cases must fail. Require the four data tags and EOS in
   self-test. Keep a full-format run that requires all valid streams to decode.
2. Make the bare `--candidate <bin>` run every built-in fixture with a reviewed,
   checked-in phase matrix. Print its phase and expected outcomes. Never infer
   support from the binary's exit code. Phase 1 requires raw success and explicit
   unsupported results for each valid compressed kind. Phase 2 requires success
   on all valid raw and LZVN combinations within budget. Only FSE stays
   unsupported until Phase 3. For mixed kinds and strict negatives, apply the
   first-error order above, including unsupported before a later malformed block.
   Preserve all earlier successes. Report unsupported separately, never as
   decoded coverage. Also require an explicit `--phase 1` or `--phase 2`
   closeout run that fails if the checked-in phase differs. Require a positive
   count of successful decodes per supported kind. Run `--phase full` separately
   on valid inputs with sufficient budget. Require it to fail exactly on
   unsupported kinds until Phase 3.
3. For each valid stream, run the pinned shared library on the exact candidate
   input and compare with independently known bytes. Give Apple more output
   room than expected and fail on a capacity-sized return. Its [buffer API](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_decode.c#L43-L49)
   returns zero for failure and empty success. Check empty streams structurally
   and pair them with a nonempty raw sentinel before EOS. Require the standalone
   candidate to succeed with an existing empty file.
4. Check **every** malformed label independently. Start from a known valid
   fixture and record the violated rule and exact edit, or provide an
   independent structural witness. Run Apple in isolated processes at two
   capacities with two fill bytes each, following the [ledger](../COMPATIBILITY.md).
   Fail on unlisted Apple acceptance or fill dependence. Require an exact
   reviewed case ID, digest and observed class for each exception. A zero or
   [capacity-sized result](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_decode_base.c#L606-L619)
   cannot certify the label. In every case compare the candidate to the
   strict outcome. Budget and unsupported tests on valid bytes stay separate.
5. Run `<bin> decode INPUT OUTPUT` in a fresh directory per case with a timeout.
   Check exit status, fresh output existence, length and exact bytes. Require
   stable error codes and no output on rejection. Count passes, mismatches,
   expected and unexpected unsupported results, crashes, timeouts and fallbacks.
   Fail on any unexpected outcome or fallback. Include a reproducible case ID,
   first unequal offset and first disagreeing checkpoint when available.
   Test zero, one short, exact and spare output budgets on raw, LZVN and
   combined streams as each becomes supported.
6. Run the unchanged candidate successfully. In a disposable wrapper, invoke
   that same binary and flip one byte of a known nonempty raw result without
   changing length or exit status. Require a nonzero driver exit **for the byte
   mismatch on that case**. A crash, missing file or unrelated failure cannot
   satisfy this test. Remove the wrapper and repeat the clean run. Repeat for
   an LZVN overlap result in Phase 2.

### 4. Check the driver itself

In the verification commit add a small test-only Python candidate with
switchable faults. Keep it independent of expected answers. It must pass
cleanly on the active suite. Enable one fault per run and require failure
on the intended case for the intended reason. The real Rattle candidate
must still pass separately. Repeat clean runs after the following checks.

| Target | Isolated faults to detect |
| --- | --- |
| Exit and file checks | Accept trailing data, swap truncation for unsupported, leave output on failure, omit the empty file on success, emit one byte too few or too many, hang, crash, claim unsupported on a required kind |
| Intermediate records | Swap the literal and LMD spans, skip a frame, change one instruction length |
| Phase 2 decoding | Carry D across blocks, clear D on a literal or a no-op, drop earlier history, copy overlap as a fixed snapshot, check D before literals, change one length bias, accept a missing inner end |
| Driver inputs and coverage | Mislabel a known valid case as malformed, omit strict negatives, drop a required family, use a stale phase, change the reference digest |

Before converting v2 fixtures to v1, require a single block followed by
exactly one EOS. Read all 360 weights and require all frequency bytes consumed
with fewer than eight bits left. Reject omitted tables, a second block or
surplus frequency bytes explicitly. Preserve the existing two-character
`\n` sequence in its fixture. Add a real newline case separately.

Measure coverage from parsed stream bytes. The current raw blocks contain
only 0 and 11 bytes, and both cases named `incompressible` are compressed.
Require a raw block of at least 65,536 bytes, mixed and adjacent blocks, the
five tags, every error class reachable in the phase and the Phase 2 instruction
matrix below when applicable. Report counts and fail on lost coverage against
a reviewed baseline. Exercise unreachable large-size arithmetic by proof and
bounded helper tests without multi-gigabyte allocations.

Start with hand-built and Apple-generated inputs. Add seeded boundary variations
and independent text, binary and random samples. Keep a 60/20/20 development,
review and held-out split by family, with held-out inputs outside implementation
workspaces. Keep the built-in suite runnable on a clean checkout with the
pinned library. Run held-out inputs separately with `--extra-corpus DIR` at
closeout. Record seeds and digests privately, replace exposed held-out cases
and retain minimized examples as regressions.

## Phase 2

Start after Phase 1 closes. Extend the same reference decoder to `bvxn`,
then prove the scalar `lzvn/` steps and their composition in `decoder/`.
Retain every raw and framing regression.

1. **Classify one instruction.** Check all 256 first bytes against the pinned
   [dispatch table](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzvn_decode_base.c#L49-L86).
   Cover small, medium, large and previous distance, small and large literal,
   small and large match, both no-ops, the inner end instruction and undefined
   bytes. Bound the opcode, its extra bytes and literals by the payload alone.
   Record the source offset, bytes consumed, literal length L, match length M
   and distance choice at the `lzvn_ops` checkpoint.
2. **Keep distance and history distinct.** At each new `bvxn`, reset the
   remembered distance D to unset. Keep the entire stream output available as
   history, as [Apple does](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_decode_base.c#L571-L619).
   Explicit distances set D on success. Literal-only instructions and no-ops
   preserve it. Previous-distance and match-only instructions require a set D.
   Reject zero or a distance beyond the output **after** the current literals.
   Apply this to every match path, including match-only instructions.
3. **Prove overlap.** Check L then M against the remaining declared raw bytes.
   The earlier whole-block budget check guarantees capacity. Prove that fact
   as an invariant. Append literals first. For each match byte read the
   byte D places back in the growing output. After k steps the appended bytes
   equal the first k bytes of the repeating last-D-byte pattern from just before
   the match. Prove this by induction with measure M minus k. Test D equal to
   1, 2, M, the full available history and one beyond it.
4. **Finish exactly.** Each instruction consumes input, even a no-op. End with
   an eight-byte instruction starting with `06`. Consume all seven following
   bytes as Apple does. Require exact payload exhaustion and exactly the declared
   output count. Resume outer framing, which still requires `bvx$`. Reject
   short, missing or early inner ends, undefined opcodes, invalid reuse, raw
   count mismatches and instructions that would borrow bytes from the next block.
   Treat a zero-raw-length LZVN block as invalid in the proposed strict profile.
   Confirm this edge in the spec review. Apple returns early on a zero-length
   destination, and a preceding nonempty raw sentinel failed to decode with
   such a block. Empty raw blocks remain valid.

Within each instruction classify the first byte, check operand and literal
availability, then require another opcode byte after a non-end instruction.
An exact non-end fit means missing inner end. A short operand or literal means
truncation. Check raw space for L and then M before checking the distance
against history plus L. Length failure wins over invalid distance. For an end
instruction check its full width, exact payload end, then raw count. Report
the instruction's starting offset for these errors.

### Examples checked against the pinned library

Each hex sequence below omits the eight-byte inner end, `06` followed by seven
zeros. Wrap the resulting payload in `bvxn` with its exact byte count, use
the stated raw count and append the outer `bvx$`.

| Preceding block | Hex instructions | Raw count | Whole stream output |
| --- | --- | ---: | --- |
| None | `98 02 61 62` | 8 | `abababab` |
| None | `98 02 61 62 e1 21 0e f4` | 13 | `abababab!b!b!` |
| Raw `ab` | `18 02` | 6 | `abababab` |

The second case preserves D across a literal and a no-op. Pair it with a new
block starting with `f4`, which must fail even with previous output available.
Add mixed raw/LZVN streams, successive LZVN blocks with explicit distances,
maximum extra-byte lengths, every operand cut point and long no-op sequences.
Compare valid bytes with live Apple decoding, and check invalid cases locally
against the strict rules.

Require these checks in Phase 2.

- Generate a valid stream per defined first byte, including both no-ops and
  all previous-distance forms. Compare all 219 with Apple. Reject all 37
  undefined bytes. Test extended literal and match lengths 16 and 271.
  Exercise D less than M for every match family that can express it.
- Test medium distance 0x3abc with L of 3 and M of 34, and distance 16383.
  Test large distances 0x0102 and 65535. Use a 70,000-byte raw prefix for
  both distance maxima. Construct these streams by hand.
  Reject explicit zero distances in all forms. Exercise D equal to prior output
  plus L, and one byte beyond.
- After a long initial literal, reject every reuse family without a previous D.
  Repeat across two LZVN blocks where only the first set D. Check explicit
  history across raw, LZVN, raw and LZVN blocks. End a payload with just
  `06 00 00 00` before the outer EOS to catch reads into the next tag.

## Prepare for FSE without implementing Phase 3

Keep one normalized header view backed by the original bounded spans.
For v1 retain 360 little-endian u16 weights. For v2 retain the packed span
and unpack the fixed fields per [Apple's conversion](https://github.com/lzfse/lzfse/blob/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd/src/lzfse_decode_base.c#L72-L144).
Only v2 subtracts seven from each three-bit starting offset. V1 stores signed
i32 offsets. Accept -8 through 0 with valid padding as described in the
[ledger](../COMPATIBILITY.md). Phase 1 extracts them, Phase 3 validates them.
The current large-text pair has a 158-byte v2 header or a 772-byte v1 header,
then the same 28 literal and 51 LMD payload bytes. Use it to test both boundaries.

Phase 3 must decide how to handle omitted weights before accepting them.
At H of 32, Apple's conversion leaves zero weights and its builders skip zero
entries. Test first and subsequent blocks separately. Never rely on leftover
table contents. Decode packed weights, require exact L/M/D/literal sums of
64/64/256/1024 and validate counts and state ranges. Require the decoded raw
length to match. Apple accepted a one-byte discrepancy in both example headers.

Build each table once per block. Read backward within each substream. Compute
available bits as `8 * byte_count + signed_offset` in widened signed arithmetic.
Reject negative totals. Permit zero bits and zero-width reads. Consume only
the requested bits and reject a request beyond the remainder. Never require
an eight-byte load into the header. Keep the ledger's 5,000-byte and
8,000-byte examples as Phase 3 fixtures. Test the four interleaved literal
states separately. Compare `fse_tables`, then `lmd_stream`, then `decoded_bytes`.
Reuse the proved forward match copy. No FSE decode, wide kernels, benchmark or
encoder belongs to these first two phases.

## Phase 4 benchmark baseline

Use the pinned Apple C library as the main speed comparison on the same inputs.
If reporting a second comparison with the [Phase 2 scalar copy](../lzvn/src/lib.rt),
label it separately. It computes `k % distance` and appends one byte at a time.
A speedup over that loop alone does not show how the decoder compares with Apple.

## Review and exit checks

- Keep Plan/Architecture, Spec/Proof Design, Implementation Diff and Benchmark
  Audit separate. For each milestone pin a pushed commit and comparison base,
  verify collaborator access, collect independent first reviews, exchange both
  complete replies in round two, then record both positions and the evidence
  for the decision. Use at most two rounds. Wait for explicit sign-off before
  dependent work. Defer benchmark review to measured work.
- Review the proposed errors, output budget, reference contracts, proof
  invariants and test matrix before implementation. Review changes to the
  specification with both partners and require a passing candidate run on the
  same revision. Keep verification and implementation commits separate.
- For each phase, check host status first. Run the normal proved Bazel build
  for every affected crate and CLI, tests, Apple self-test and
  `python3 oracle/run_diff.py --candidate bazel-bin/cli/rattle_lzfse` under
  the shared coordinator's exclusive `rattle` profile. Never nest coordinator
  runs. Reserve `bench` for release measurements. No proof skips or added axioms.
- Pin the reviewed Apple library SHA-256 per build in the verification
  manifest. Refuse a different binary. Record the candidate SHA-256, library
  digest, suite version, commit and effective build settings with each run.
- Require linked, proved binaries for the candidate and a separate reference
  runner. Audit the call paths, build options and verdicts of both. Reject
  foreign dependencies and any declared or reported axioms. Mechanically
  check project targets for proof skips, unproved modules or tests and axioms.
  Check any emitted `.verdict.axioms` list for entries. The pinned
  [ordinary binary rule](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/bazel/rules.bzl#L234-L250)
  omits that file by default when no axioms are declared. Absence alone cannot
  establish that a binary was proved.
- On a disposable copy change a raw byte copy in Phase 1 and a match byte in
  Phase 2 while preserving types and bounds. Require AnTT to reject the
  corresponding equality proof. Also require the real bad-output test above.
- Once per phase, change the mathematical definition and both executable paths
  together in a disposable copy. Choose an observable wrong answer outside
  the fixed proof examples, such as mishandling a specific raw block length
  or long match length. Keep the equality clause and all checks intact.
  Require a successful proved build followed by a named differential failure
  against the unchanged independent oracle. A failed build cannot count here.
  Never merge a mutant. Restore, repeat clean checks and record the revision,
  affected proof, case IDs, counts and outcomes of all three controls.
- After two failures on the same obligation or error category, stop. Minimize
  one case, identify the first wrong intermediate result and repair the shared
  invariant before retrying. Record the pitfall with its fix.
