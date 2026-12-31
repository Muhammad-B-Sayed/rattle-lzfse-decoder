# What the decoder proves

## Decoder

The total Rattle functions prove termination, checked arithmetic and in-bounds
access under the [pinned runtime assumptions](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/docs/THREAT_MODEL.md).
The following claims apply to the x86-64 Linux build.

- The [frame parser](format/src/lib.rt) checks all five tags. It proves the
  exact fields, ordered absolute byte ranges and first structural error.
  Inspection returns the entire completed prefix and its final status.
  Frame inspection stops at structural checks. It never interprets an
  instruction body or validates frequency tables.
- The [reference](format/src/lib.rt) and [scalar decoder](decoder/src/lib.rt)
  both prove the unconditional equality to [the same definition](format/specs/Stream.antt)
  for every input slice and output limit. They share framing and the budget
  check, and use one [instruction reader](format/src/opcode.rt). Their
  stream and LZVN loops, literal copies and match copies are separate. The result contains
  either all decoded bytes or the first error and its byte offset.
  The [loop invariant](format/proofs/Invariants.antt) and its
  [scalar counterpart](decoder/proofs/Invariants.antt) also prove that
  the bytes written so far, cursor and remaining input all come from the
  same sequence of successful steps, even if the next block fails.
- The [fold proof](format/specs/Fold.antt) rules out exhaustion. The
  [raw block proof](format/proofs/Raw.antt) covers arbitrary sequences of
  length-matched payloads within the limit. It also proves the exact error
  position when a second terminated stream follows the first.
- The [argument parser](args/src/lib.rt) and [record formatter](render/src/lib.rt)
  have separate total proofs for the grammar, limits, error codes and bytes.

### LZVN

The [instruction definition](format/specs/Opcode.antt) extracts the family
and operands before applying common checks for the literal span, following
byte, block size and distance. An explicit distance of zero and reuse before
a distance is set are distinct errors. A nonzero distance can reach earlier
blocks and this instruction's literals.

The [reference loop](format/src/lzvn.rt) and [scalar loop](lzvn/src/lib.rt)
each prove the [same block result](format/specs/Lzvn.antt). Each starts with
no remembered distance. The outer loop proves which blocks it has consumed
with `Prefix`. Once a block passes the framing and output checks, the caller
gives the inner loop that block's exact payload and the output so far.

The [reference](format/proofs/Invariants.antt) and [scalar](lzvn/proofs/Invariants.antt)
inner loops each prove `vn.Prefix`. It ties the current output, position,
unread payload, raw bytes left and remembered distance to the sequence of
successful instructions in that block. This holds just before a failure too.
Given this inner proof for the admitted block, [`Connected`](format/specs/Stream.antt)
uses the outer proof to show how that state follows from the original input.

The [overlap proof](format/copies/specs/Lib.antt) shows that byte k comes from
position `length(history) - D + k % D` in the history after appending the
literals. For k at least D it uses the earlier byte at k minus D. This lets
the scalar copy use the original pattern for the entire match.

The [instruction log](format/specs/Journal.antt) follows the same steps as
decoding. The inspector proves exact records and the decode status after
discarding successful bytes. In both programs, [`lzvn-ops`](cli/src/driver.rt)
calls `format::ops`. It shows the reference loop's steps. The scalar loop
has its own proof of its intermediate states.

[Fixed examples](format/proofs/Examples.antt)
include overlap, remembered distance, a cross-block copy, unset reuse and
a partial log before an incomplete end instruction.

### FSE

For both header versions the [weight parser](weights/src/lib.rt) proves
the exact first 360 codes, or the first syntax error. The
[dictionary](format/dictionary/src/lib.rt) checks all four sums before
constructing a row. Both [builders](tables/src/lib.rt) prove the same
ordered list and bounds for every element. For a positive frequency,
the [partition proof](tables/specs/Partition.antt) gives each destination
state exactly one row for that symbol.

The [backward readers](backward/src/lib.rt) share the same bit interval
definition. The cached reader tracks the byte boundary, the count of
available bits and their exact value. Each refill moves the boundary
back one byte without crossing the reserved command prefix.

The [literal loops](format/literals/src/lib.rt) track the four lane states,
bit cursor and output together. The [command loops](format/commands/src/lib.rt)
track the command cursor, L, M and D states, remembered distance, literal
index, output and bytes left. Both paths prove the same
[block result](format/body/specs/Lib.antt). Each outer loop carries the
[connection to the input](format/specs/Reach.antt). The inner loops prove
prefixes relative to their own starting arguments. The checked calls join
these facts at the same admitted frame, three input slices and output
history. No inner function assumes a proof of the whole stream. This
also covers prefixes on paths that later report an error.

The [fixed examples](format/claims/specs/Lib.antt) prove the decoded bytes
for the constant block, the three split positions and the reuse of a
distance after a command with no match. They also check all constant rows,
the exact inspection text and the records kept when a second block omits
its weights. The [weight](weights/proofs/Examples.antt),
[table](tables/specs/Examples.antt) and [backward reader](backward/proofs/Examples.antt)
examples test individual decisions against fixed values.

The [inspection step](format/src/inspect.rt) returns one block's records
and the same continuation or stop as a decode step. The
[batch proof](format/specs/Batches.antt) relates concatenating the batches
to observing individual events over the same stream. Either way the
answer equals decoding. A failed command adds no event. The complete
table batch has 1,769 events. A command batch has at most 50,001.

## Caller buffers

The scalar, AVX2 and AVX-512 builds of [decode_into](sliced/src/lib.rt)
prove the same result against [Stream.decode](format/specs/Stream.antt).
The length of the initial output slice sets the budget. Each build
returns the same first error or the exact length of
the decoded bytes. On success the destination equals those bytes
followed by the rest of the original destination. On every path its
length stays fixed. An error gives the caller no usable count.

The [outer loop](sliced/proofs/Invariants.antt) treats only the prefix
already written as history. The [LZVN](slicevn/proofs/Invariants.antt),
[scalar FSE](slicefse/proofs/Invariants.antt) and
[wide FSE](fastfse/proofs/Invariants.antt) loops preserve everything
beyond the current block end, even on error. The scalar build uses
the [exact writer](wide/src/lib.rt). The [budget theorem](capacity/specs/Lib.antt)
shows when raising the budget preserves the answer, including failures
other than a limit error.

### Compact FSE tables

The wide decoders build compact rows directly from the weights of the
current block. The [row proof](compact/src/lib.rt) uses the original
[bounds](tables/specs/Model.antt). The mathematical views `xrow` and
`crow` recover every field. Literal entries need ten bits for the state
base. Their extra count is zero and their value equals their symbol.
The [command builder](packedbook/src/lib.rt) appends 64 literal-length,
64 match-length and 256 distance rows to one array. It proves equality
with the serialization of the three reference tables for the current
weights. A different row with the same field bounds cannot replace
the row at the requested index. The proof also preserves the first
invalid frequency sum and its input position.

The [eight-byte encoding](lmd/src/rows.rt) uses bits 0 through 5 for
the combined width, 6 through 31 for a bit deposit mask, 32 through 37
for the symbol, 38 through 55 for the value and 56 through 63 for the
state base. The [row view](lmd/specs/Model.antt) and extraction proofs
recover the value and next state. The [grouped reader](grouped/src/lib.rt)
can also expand a row, recover the extra width from the symbol and
compute the mask for an ordinary pull. The literal table still uses
[packed literals](packed/src/lib.rt). The earlier compact command
representation remains covered by its layout and builder tests.

The builder calls five functions in [tables](tables/src/lib.rt) that
were previously private. The [scalar check](checks/scalar.sh) compares
the original file byte for byte after adding only those five visibility
markers. [Layout tests](compact/src/tests.rt) and the [instruction
audit](checks/wide_audit.py) check the physical representation separately
from the proof of the decoded values.

### Wide copies and grouped reads

The [assembly proofs](lanes/proofs/Lib.antt) cover literal loads, match
loads and single-byte broadcasts for both [32-byte](lanes/src/avx2.rt)
and [64-byte](lanes/src/avx512.rt) transfers. Each machine-code body
and its Rattle definition prove the same whole-buffer result. When a
match overlaps its source, the load reads the bytes before the store.
The [copy loop](fastcopy/src/lib.rt) can write ahead inside the block.
The [period proof](chunks/specs/Lib.antt) shows that only a prefix
derived from existing history becomes available to the next step.
If a full store would cross the block end, the loop finishes exactly.

The [short LZVN and FSE copies](fastcopy/src/lib.rt) use slice operations.
For any physical width W, the [snapshot lemmas](fastcopy/specs/Lib.antt)
prove the prefix for the first n bytes and preserve the suffix beyond
the block end. A match uses W of 64, 32 or 16 only when n fits both W and
the distance. A full load can then include initialized scratch, but
each committed byte comes from earlier history.

An empty command makes no stores. The paired path checks that the
block has at least 32 bytes left after all live literals. This one
bound covers both the earlier 16-byte literal store and the 32-byte
match store. A 64-byte store requires its own check at the match
cursor. If the literal count is zero, all 16 staged bytes stay
in scratch. The match begins at the original cursor. In LZVN the
source slice can also contain later instructions. The proof covers
arbitrary bytes there and keeps the same public result and errors.

The [four-lane loop](four/src/lib.rt) proves its machine instructions
equivalent to an exact prefix of the same backward reads. It stops
before the first group with fewer than 64 bits available or when the
output is complete. The proof determines every output byte, including
the untouched suffix, and all five cursor and state values. The
[table proof](packed/specs/Lib.antt) permits the decoder to use this
loop only when every literal width is positive. The [bridge](quartets/proofs/Bridge.antt)
restores the scalar prefix at the next unread symbol.

The [command loop](lmd/src/driver.rt) uses the same proved x86-64-v3
instructions in both wide programs. The [handoff](lmd/specs/Flow.antt)
relates an arbitrary prefix of complete commands to the reference
decoder. A command may stop after reading its fields but before
writing. Its stored position then points to the start of the command
for error reporting. The caller checks the stored fields in reference
order and commits the distance and count only on success. A stop before
reading leaves the command for the grouped reader.

The loop needs 16 readable literals, a full input word above the
64-bit floor and a positive total width. It writes at most 16 live
literals before reading match history. For a match of length 1 through
32 it needs space for 32 bytes and a distance at least the match length.
For longer matches it needs a distance of at least 32. Each new load can
read bytes written by its predecessor. The [ordered copy proof](lmd/proofs/Ordered.antt)
includes the last store ending exactly at the match end, even when it
overwrites part of the previous store. The [caller](fastfse/proofs/Lib.antt)
limits the output to the current block.

The [backward reader](window/src/lib.rt) proves each pull equal to the
original bit reader. It skips the load for an all-zero group, uses an
eight-byte window when at least 64 bits remain above the floor, and
otherwise reads each field in order. The proof fixes this choice for
the full group, including zero-width pulls and failed reads. For a
nonempty command in a full window, the reader extracts the requested
bits together. Two applications of the [bit split](backward/specs/Lib.antt)
recover D, M and L. The contract gives the three original pulls,
each at its own cursor. Empty and short groups retain ordered reads.
The [four literal states](quartets/src/lib.rt)
and [command reader](grouped/src/lib.rt) preserve the original steps
and first error, including its position. The command proof uses the
row bounds on L and M to justify their sum. It shows that checking
that sum still preserves the first failure and tests the distance
even when M is zero. The cursor starts at 64 bits or more, so the
error position always uses the byte just below the starting bit.
The reader can also establish the physical copy bounds while it
checks a command. When the flag is true, the proof supplies 16 readable
literal bytes, at most 16 live literals and space for 32 bytes after them.
The match has length 1 through 32 and fits within the resolved distance.
Otherwise the original ordered checks decide success or failure.
The [wide FSE block](fastfse/src/lib.rt) uses this flag only on success
and passes the proven bounds to the wide writer. The [fixed claims](fastclaims/proofs/Lib.antt)
check individual transitions when a full window gives way to short reads.

### Processor assumptions

The scalar and AVX2 programs require x86-64-v3 with XCR0 bits 1 and 2
enabled by the operating system. The AVX-512 verdict is for
`x86-64-v4+vbmi2+vnni+vpopcntdq`. It requires AVX-512F, CD, BW, DQ, VL,
VBMI, VBMI2, VNNI and VPOPCNTDQ, plus XCR0 bits 5, 6 and 7.
The [host check](checks/host.c) checks each allowed logical CPU before
the wide programs run. The [build audit](checks/wide_audit.py) checks
the linked proofs and the instructions reached from each program.
It checks the capacity theorem and fixed transition claims separately
because the decoder does not link those libraries. These checks run
outside the decoder proof.

## What needs testing and review

The [file driver](cli/src/driver.rt) passes argument bytes through, keeps the
input open for alias checks, and writes the result. Its file handling and
choice of entry point require a source audit. The [comparison driver](oracle/README.md)
tests specific inputs against the pinned Apple library and independent
expectations. Those tests cannot establish agreement for every input.

The [file adapter](cli/src/scalar.rt) for the scalar and both wide
slice builds caps the allocation at 4 GiB. This untimed wrapper is
marked `#[unconfined]`. A larger valid output can hit that limit even
when it fits the caller's slice. The direct decoder has no such cap.
The [slice test procedure](docs/scalar-verification.md) checks the
chosen capacity and the observed contents of the live buffers.
Only the file trials that request decoding exercise the selected
decoder. The [driver](cli/src/driver.rt) routes `frames`, `lzvn-ops`,
`fse-tables` and `lmd-stream` to the common reference implementation.
The memory probe calls the selected slice decoder directly.
The file protocol, memory allocation behavior, CPU
feature checks and evidence about the generated instructions require
separate review. Passing the memory comparison does not prove the
choice of kernel or any claim about speed.

Rattle assumes descriptors 0, 1 and 2 are open at startup. Use ordinary files,
including when following links. The CLI does not enforce the runtime assumption
that programs never open special files such as their own memory in Linux procfs.
Resource exhaustion can abort a verified program. A write or close error may
leave a partial file. Frame and LZVN inspection retain completed records.
The FSE modes keep the input, output history and at most one block's
records. Their file loop, order of writes, release of old batches and
measured memory use require separate checks. Normal decoding retains
the input and decoded bytes without a trace.

## Planned proofs

Phase 5 adds encoding and the round-trip theorem
`decode(encode(input)) == Ok(input)` within the configured block limits.
