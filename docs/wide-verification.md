# Checking the wide decoders

Use the [scalar checks](scalar-verification.md) as the baseline. Both wide
targets compile the same [stream loop](../sliced/src/lib.rt) and
[LZVN loop](../slicevn/src/lib.rt). Each still answers to
`Rattle.format.specs.Stream.decode`. The [public contract](fast-contracts.md)
covers the returned length or first error and the caller's buffer. The
[probe](../probe/src/main.rt) can change the destination between calls.
On failure the caller must discard the destination.

## Which bytes become history

The [copy loop](../fastcopy/src/lib.rt) uses 32 bytes on AVX2 and 64 on
AVX-512. A literal operation must have an entire register of source
bytes available. It finishes with an exact tail. A match load may read
initialized scratch, but only an already proved prefix of the register
becomes history. The [copy proof](../chunks/specs/Lib.antt) relates each
of these advances to forward, byte-by-byte copying.

For example, start with `0123456789` and ask for a match of length 12
at distance 10. With enough block space, load from offset 0 and store
at 10. Only the first ten newly stored bytes are part of the answer.
Load from offset 0 again. Bytes ten and eleven now contain `01`.
The next store starts at 20 and commits two bytes. If a full store
would cross the block end, read forward one byte at a time instead.
The two scratch patterns in the kernel test distinguish these cases.

Distance one uses a broadcast. Distances at least the register width
use a moving source. At exactly the register width, a second load
can read what the first store just wrote. The proof for the
[three machine code leaves](../lanes/proofs/Lib.antt) covers the whole
destination, including bytes before and after a store.

## Short LZVN and FSE copies

The [writer](../fastcopy/src/lib.rt) makes no stores for an empty command.
The paired path requires 16 readable bytes and at most 16 literals.
The match must be nonempty and fit within its distance. The block
must have 32 bytes left after the literals. That leaves room for a
16-byte literal store even if all 16 bytes are scratch.

The grouped FSE reader checks the 32-byte path as soon as the three fields are available.
The [reader](../grouped/src/lib.rt) checks that the literal bytes are
readable, the match is nonempty and independent, and both stores fit.
It checks the resolved distance against the history after the literals.
Those conditions also prove that the logical command fits. A false
condition sends the command through the ordinary checks in their
original order. The flag is meaningful only after success.
LZVN makes its own decision at the writer. The two callers share
the same proof for the resulting bytes and untouched suffix.

Matches through length 32 use a 32-byte snapshot when the flag is set. Lengths 33 through
64 use a 64-byte snapshot if the block has room for both halves.
Other matches on this path use the forward copy. If the initial checks
fail, the writer copies the exact literal slice. It can
still take a 16-byte match snapshot if that store fits inside the block
and the live length fits both 16 and the distance.

For example, write three literals `abc` and match three bytes at distance
three. The load starts at offset zero and the store at offset three.
The complete source and destination ranges overlap. The [snapshot proof](../fastcopy/specs/Lib.antt)
shows that only `abc` from the load becomes history. A later match with
length 16 and distance three needs its own freshly written bytes. It
uses the existing forward copy. The tests vary the scratch fill, leave
15 or 16 readable source bytes and check the suffix at tight block ends.

The [LZVN test](../checks/short_lzvn.py) puts another instruction
immediately after three literal bytes. A full load also sees that
instruction. Only the three literal bytes enter the history. A separate
call checks the first invalid opcode at byte 16, followed by a successful
call with different literals on the same buffer. Another case combines
three literal bytes with a three-byte match, then reuses that distance
for six bytes. Only the committed six-byte prefix may supply the match.
The longer cases leave 31, 32 or 33 bytes after the literals. They
exercise both combined and separate opcodes and reuse the buffer after
an invalid opcode at byte 18. Each case runs with two fill bytes and
with both exact and extra output space. At distance 33, the next
cases compare matches of length 33 and 34. The match starts at output
offset 67 with 63, 64 or 65 bytes of block space left for the shorter
match. An invalid instruction must report input byte 82.
These 112 calls per program include buffer reuse after each error.

The [FSE test](../checks/short_fse.py) adds 31 streams per header
version. Apple, the reference model and the hand calculations must agree.
The final block leaves 31, 32 or 33 bytes for a one-byte match, or
63, 64 or 65 bytes after three literals for a longer match. With
64 spare bytes an extra store would fit the buffer but spoil the suffix.
Each of the three probes runs all 62 streams with two fill bytes and
both exact and spare capacity. These 248 calls supplement the pinned
memory cases without changing their inputs or expected results.

The [ordered copy cases](../checks/ordered_cases.py) add 192 streams.
Both header versions use distances 31, 32 and 33. A match can span
32, 33, 63, 64, 65, 96, 97 or 2,359 bytes. Each stream runs with a
single command and with a second command reusing the first distance.
The expected bytes come from appending one byte at a time. Apple
checks the 96 valid streams. The other 96 declare one byte too little
space. The reference must report a match overrun at the original
command position. Together the 254 streams exercise 1,016 calls per
probe with the same two fills and capacities.

At distance 70, two commands combine 16 or 17 literals with 24 match
bytes, or three literals with 64 or 65 match bytes. Both header versions
must accept all four cases. Only the shorter length of each pair permits
the corresponding fixed-size store.

At distances 17 and 33 the physical source and destination overlap.
At a match length equal to the distance, every requested byte already
exists. One more byte requires forward copying. The streams start at
command cursor 144 or 128, so a full word supplies the first command.
The literal table emits distinct bytes even when the command asks for
zero literals. Later commands cannot use staged bytes as history.

The [negative control](../checks/fse_fault.py) changes a disposable
copy of the Python test decoder. It corrupts the first byte of a match
only when the FSE writer could use one of the two paired copies. The
original 1,707 calls must still pass. For each of the 62 paired streams, the
unaltered test decoder must pass. Only the streams predicted to reach
a paired copy may fail with the fault, and all of them must fail on the
output prefix. The native tests below check those predictions separately.

GDB counts ten sites in each wide probe. Six mark the last store
of a 32-byte or 64-byte pair in LZVN, the grouped FSE path or the
writer for a pending command. The other four mark a short store,
a full step of a long match, its final store and a pending command.
For each stream the test predicts every count, including zeroes,
then checks the bytes and error position with 64 spare bytes and
fill 0x55. A separate LZVN input must reach both LZVN stores once
and none of the FSE sites. These counts describe only those runs.

The [instruction audit](../checks/command_audit.py) follows the call
through its argument wrapper to the proved 704-byte command loop.
It checks the complete function digest and locates all four sites.
For example, a match of length 33 at distance 32 writes a full step
then a final 32 bytes starting one byte later. The last byte must
come from the first store. Loading both chunks before writing would
read stale output at that position.

The build audit records the indexed XMM loads and stores in both parts
of the reached decoder body. It checks the paired register and tracks
which base registers the program reloads before the store. The same
register name can hold two different pointers. The 32-byte snapshot
uses two XMM registers and the 64-byte snapshot uses two YMM registers.
Both loads must precede both stores. Check the base, index,
half-width offset and register order separately for
the two halves. Test a live length and distance of 17 with 32 bytes
and then 31 bytes of block space. The second case needs a different
copy path even if there is more space in the allocation.

On each width the fault tests shorten the literal source and match
destination requirements by one byte. Allowing 17 live literals in
a 16-byte store must also fail. Substituting destination capacity for
the block end must fail at both stores. Other changes let a dependent match
take the shortcut and copy a match from offset zero. The last change
must fail the proof of the actual match bytes even though the copy fits.
Removing the nonempty-match check would admit an empty command with
distance zero. The 32-byte call must then fail its distance requirement.

## Backward reads

The [literal table builder](../packed/src/lib.rt) checks each frequency
as it builds the table. For frequency `f` and row `j < f`, the width is
`10 - floor(log2(f + j))`. If every frequency is at most 512, the
largest sum is 1023 and every width is positive. The
[proof](../packed/specs/Lib.antt) covers every row. At 513 the last
two rows can have width zero. The decoder sends the whole table through
the original grouped reader in that case.

For a table with positive widths the [assembly loop](../four/src/lib.rt)
reads one word per four symbols while at least 64 bits remain. At cursor
`p`, the first byte is `j = (p - 57) / 8` rounded down. The part of
the word still available has `p - 8*j` bits, at least 57. Four widths
consume at most 40 bits. The loop writes four bytes and returns the
exact count, cursor and states. The [bridge](../quartets/proofs/Bridge.antt)
proves that the resulting prefix agrees with four successive scalar
pulls per group. The ordinary reader resumes at that count, including
when the first unread field is too short.

The [instruction audit](../checks/prefix_audit.py) checks the stack
argument, the full loop, both exits and the saved registers. It changes
each instruction in the listing and checks that the audit rejects it.
The [tests](../four/src/tests.rt) cover cursors 63, 64 and 65 and prove
that the assembly helper itself terminates even on zero-width tables.

The [window](../window/src/lib.rt) lasts for one
[quartet](../quartets/src/lib.rt) or [command](../grouped/src/lib.rt).
When a group asks for zero bits there is no payload load. With 64 or
more bits available, load eight bytes ending at the rounded-up cursor.
Remove up to seven spent bits. Even 57 available bits cover the largest
command, which takes 54. Below 64, read each field with the original
exact reader. Keep checking the widths in order so a short group
identifies the first failing field. The [cutoff test](../window/src/tests.rt)
places the same 54 command bits at two offsets. One cursor has 64 bits
above the floor, the other has 63. The selected path stays fixed across
each group. Both return 15347, 54724 and 5886280 for the three fields,
including a zero-width read between the first two.

For a full command the reader extracts the whole group once. It splits
off the low D bits and then the M bits. The remainder gives L. A zero
width contributes a zero value and leaves the other fields unchanged.
The proof recovers three separate bit reads at their original positions.
The tests cover all eight combinations of empty fields. In the all-empty
case the decoder still advances the three states and checks the command.

The [transition tests](../fastclaims/src/tests.rt) consume a full
group before opening another at 71 usable bits. They force both a
successful switch and a short read. One command example leaves 17 bits
for M and D. Spending one bit on L changes the error from D to M.
Both errors still point to byte 782. The [fixed claims](../fastclaims/proofs/Lib.antt)
pin the intermediate answers independently of the optimized reader.

The grouped reader checks for a shortage of literal bytes before adding
the two lengths. The rows bound their sum by 315 + 2359. If the sum
exceeds the output space, a second comparison identifies which part
ran out first. A constant table test at bit position 64 checks all
five validation errors at byte 779, exact fit and an unset distance
with zero match length.

## Compact table checks

The [row conversion tests](../compact/src/tests.rt) check the four-byte
literal and eight-byte command layouts, the last literal state and the
largest distance code. The [direct construction tests](../packed/src/tests.rt)
exercise a zero frequency, a split run, a constant literal table and a
zero-bit transition that changes state. The [original table tests](../tables/src/tests.rt)
still run. The scalar check permits only the new `pub` markers on
`parameters`, `code`, `divide`, `choose` and `base` in the original builder.

For a description of the mathematical views see [proof scope](../PROOF_SCOPE.md).
Equivalence alone cannot detect a slower representation. The file, memory
and [timing](../bench/audit.py) audits follow calls to the decoder body.
For the pinned compiler they require four 32-bit loads at stride four
before the literal window. All four loads must use one table pointer.
Overwriting that register, even through its low 32 bits, invalidates
any later use as the same pointer. The audit follows register copies
and stack reloads to require four distinct state sources. Two states
may still have the same numeric value. The check walks back at most 40 executed
instructions. If the compiler places the load in a separate block,
the only incoming branch must be the check for at least 64 bits.
Reads on the skipped path do not count. When the cursor comes from
the stack, the check requires the comparison and reload to use the
same slot. The grouped command reader loads eight bytes per row
and reloads the high four at the same index. Its three arrays start
at offsets 0, 512 and 1,024 in one allocation. The audit checks the
three adjacent state slots, the shared base register, the index of
each reload and the branch that guards the 64-bit read. It follows the
file program's jump over the short reader. The checks
reject expanded builder symbols, the old index scaling and the large
allocation constants. Source checks also cover calls that could disappear
through inlining. [Negative tests](../checks/test_wide_audit.py) remove
sites, change strides or operands and inject expanded builders. Unrelated
instructions elsewhere in the executable cannot replace missing sites.

## Reproduce the checks

Use a clean checkout. Set `OUT` to an existing directory outside it.
Use the same `STARTER` executable and `EXTRA` corpus as the scalar check.
Use a fresh `OUT` for each revision. Install GDB with permission to
trace a child process. These commands only check correctness.
The [runner](../checks/complete.py) keeps its expected fault lists
separate from the injection code. It saves a log and a record after
each successful step. The last command checks every file hash, matches
the executable bytes to their verdicts and combines all five records in
`manifest.json`. Keep the directory private. It includes local build
logs and deliberately incorrect binaries. Collection also rechecks the
five file reports, proof targets, processor swap and all probe hashes.
Unexpected verdict options, including a profile or custom stack size,
fail the audit.

```sh
gate=../_coord/gate.py
for check in windows commands copies joint full collect; do
    set -- python3 -B -m checks.complete "$check" "$OUT"
    if [ "$check" = full ]; then set -- "$@" "$STARTER" "$EXTRA"; fi
    python3 "$gate" status || exit 1
    python3 "$gate" run --project rattle-lzfse --profile rattle -- "$@" || exit 1
done
```

- [Command faults](../checks/command_faults.py) inject 13 mistakes
  in a disposable copy of the command loop. Each must fail at the
  predicted proof function. The original and restored programs must
  pass the tests and have identical sources.
- [Table and window faults](../checks/window_faults.py) truncate a
  literal base and a distance value, build a wrong row, read row zero
  instead of the requested state, feed M counts to the L builder and
  change the M sum error. One fault omits the state bits when building
  a row. Another passes the extra count alone to the reader even though
  the stored row is correct. Other faults change the 64-bit cutoff, trim, shift, literal
  state, command position and previous distance separately. Three
  edits change error priority, confuse a literal overrun with a match
  overrun or reject an exact fit. Others skip a full group with an empty
  field, split or swap its values incorrectly, ignore M, return a wrong
  mask or discard the extra bits. Truncating the stored mask must fail
  the row invariant itself. Ignoring newly written literals can reject
  a legal distance. Allowing distance zero for an empty match must
  fail both the exact result and the next step's distance guarantee.
  Six more faults admit a short pair with insufficient source bytes,
  too many literals, an empty or long match, one byte too little room
  or a match that needs its own output. Each must fail the reader's
  promise to the writer. Ten assembly faults change a load, an index,
  a width, a store or the saved state. Each must fail at its own proof
  step. Two further changes admit frequency 513 or bypass the width
  check. Restore the original and prove it again.
- [Copy faults](../checks/wide_faults.py) break a boundary, the repeating
  period and the source register in each implementation.
- Both joint controls change distance 65536 to 65535 when the decoder
  has written 65536 bytes. The wide controls require zero unused literals.
  This covers both distinguishing inputs and keeps the assembly loop,
  which needs at least 16, outside the changed rule. The scalar control
  retains the broader condition. The controls change the shared rule, its scalar
  implementation and the grouped reader in a disposable copy. On each
  width the original memory and file checks must reject a v1 FSE result.
  These controls cover this one wrong distance. They make no claim
  about LZVN errors or incorrect error positions.
- [Full verification](../checks/wide.sh) checks the host before running
  either wide program. It rebuilds both allocating programs and the
  scalar slice program, checks direct memory calls, and compares every
  file result after the header against the same signed Phase 3 results.
  The [build audit](../checks/wide_audit.py) checks the proof inputs,
  executable bytes, direct calls and instruction operands. It checks
  the theorem and typing actions for `//capacity`, `//fastclaims` and
  `//format/claims` separately and lists them under `standalone` in
  `actions.json`. The `comparisons` section records the dependency
  lists, processor settings and verified executable hashes of
  `//cli:reference` and `//cli:rattle_lzfse`. Each hash must match the
  corresponding file comparison report. The default target for those
  two programs omits the processor flag. The slice programs require
  an explicit processor. The pinned build rules only declare an
  axiom list for programs that request extra axioms. The audit rejects
  extra axiom flags and any nonempty list. It also
  builds a probe labelled AVX2 with the scalar decoder. The probe must
  pass the memory tests and fail the linkage check, even if its digest
  is substituted into the list of expected hashes.

The build audit checks the actual compiled files. Its disassembly checks
are separate from the mathematical proof. Changes to the compiler or
processor setting require a fresh inspection of the selected sites.
