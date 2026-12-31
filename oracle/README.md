# Decoder verification

The reference tests load Apple's C library from the path in
[UPSTREAM.lock](../UPSTREAM.lock). Relative paths start at the repository
root. The library must match the SHA-256 in [phase2.json](phase2.json).
See [the setup instructions](../README.md#check-against-apple) before
running the comparison. The Rattle decoder itself does not load this library.

## Phase 3 decoder checks

The [contract](../docs/fse-contracts.md) defines the new checks. The
verification branch has an independent interpreter and a fault-injection
program. A passing run of that program verifies the comparison tools.
It does not establish that the Rattle decoder is complete.

Run from the root on Linux. Use Python 3.11 or later, the exact library
in [UPSTREAM.lock](../UPSTREAM.lock) and its clean source checkout. The
[table check](check_fse_tables.sh) compiles a temporary C program and
removes it after comparing the proposed row formula with the pinned
Apple builders. It exercises every local row of each legal symbol weight.

```sh
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- \
  python3 -B oracle/verify_phase3.py --starter /path/to/saved-starter
```

The starter is the original Day 0 program. Run the same command with
`--candidate PATH` for each linked implementation. This runs both groups
of driver controls, the builder sweep, the no-output starter, deliberate
byte and record corruptions and two clean runs. Check for identical
reports on a clean commit. Keep input files for held-out runs private.

For one pass, inside the same kind of gate, run
`python3 -B oracle/run_diff.py --candidate PATH --report NEW_FILE --timeout 40`.
The default, `--phase 3` and `--phase full` all require the entire suite
including invalid inputs. Any unsupported result fails. Optionally pass
`--extra-corpus DIR` for regular files up to 8 MiB each. Every extra input
runs as raw and as an Apple stream. Its full instruction and table text
must match. The timeout applies to each invocation. Exit 1 identifies a
candidate failure and exit 2 a setup, coverage or oracle failure.

## What the driver checks

- [Phase 2 cases](cases.py) retain their audited construction, coverage and
  execution fingerprints. Only the 85 former unsupported outcomes change.
  The [manifest](phase3.jsonl) records each original ID and invocation,
  with 49 successes and 36 errors. The six high-field synthetic frames
  remain inspection cases without an Apple decode.
- [New packets](fse_cases.py) include single-symbol and split tables,
  M=0 replacement, every pair of block formats, competing errors and their
  repairs, and hand-checked positions at both ends of the distance range.
  The seeded cases include every payload bit of a short real FSE block
  in both versions, header edits, truncations and splices. The multi-block
  suite joins the pinned C and header files and the first MiB of Rattle
  core source, each group in filename order.
- [The interpreter](fse_model.py) reads actual widths, doubles local
  row indices and uses bounded little-endian windows. The separate
  [test double](test_fse_candidate.py) matches bit strings, splits runs
  and pulls bits in a loop. It imports only the earlier test double.
  The converter used to create v1 fixtures supplies no expected weights.
- [Streaming comparisons](trace_check.py) check every batch digest,
  size and line count and the digest of the concatenation. An isolated
  over-cap control classifies a 64-block trace as `trace_limit`. The
  actual CLI must still produce its 3,200,064 lines. `streamed_large`
  counts fully compared invocations over 16 MiB. The allowed skipped
  count is zero. No candidate run can alter the reviewed manifest.
- Mixed-block controls check separate output streams and a second run
  with both descriptors joined, so an early diagnostic cannot hide.
  A child file-size limit allows only the first complete batch. Failure
  to write the next batch must give IO before the pending codec error.

The new manifest is JSON Lines. Its header fixes seed, generator and
library hashes, migration map and the digest of the retained cases.
Case entries bind names, inputs, byte lengths, limits, strict results,
output and trace digests, trial fingerprints and four Apple observations.
Each observation gives capacity, initial byte, returned length and output
digest. See the [ledger](../COMPATIBILITY.md). To propose changes, use
`oracle.phase3.draft` under the coordinator with a fresh path outside the
checkout. Review the entire diff and examples before replacing any pins.
Never regenerate evidence to excuse a failed comparison.

## Reproducing Phase 2 separately

Run from the repository root on Linux with Python 3.11 or later. The version in
[UPSTREAM.lock](../UPSTREAM.lock) and the Apple library hash in [phase2.json](phase2.json)
must match. A different build needs its own verification review.

Check host load first. Wrap each run once with the coordinator. The scripts never
call the coordinator. The Phase 1 starter here means the original Day 0 binary
that returned success without writing a file. Keep a copy outside the checkout.

```sh
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- bash -ec '
  python3 -B oracle/run_diff.py --selftest
  python3 -B oracle/verify_driver.py --starter "$1"
' bash /path/to/saved-starter
```

The self-test checks Apple only. The second command runs the independent
[Python test double](test_candidate.py), individual faults, the original
starter and temporary wrappers that flip byte 0 of a raw result and byte 7
of an overlapping LZVN match. It requires
identical reports before and after. Passing the driver controls cannot
establish that the Rattle programs work.

## Checking an executable

Under the same profile, add `--candidate PATH` to the verification command
above for each linked binary. For a separate report, use
`python3 -B oracle/run_diff.py --candidate PATH --phase 2 --report NEW_FILE`.

- Use the explicit `--phase 2` for these historical results. Phase 1 is stale on this
  branch. Its original snapshot remains in [phase1.json](phase1.json).
- `--phase 2-full` requires a successful decode of every valid input. For now
  require exit 1 for exactly the 15 unsupported FSE streams, with the exact
  kinds and offsets in the manifest. The verification command checks membership.
- `--extra-corpus DIR` adds a directory of regular source files up to 8 MiB
  each. Each gets a raw stream. For small inputs that Apple encodes as LZVN,
  the runner also checks the Apple stream. Keep reports private. Run held-out
  inputs separately after freezing the implementation.
- Exit 0 means all requested checks passed, 1 means a candidate disagreement,
  and 2 means a setup or reference error. The default timeout is five seconds
  per process. The encoder smoke command remains separate.

## Expected results

[Cases](cases.py) and [LZVN constructions](lzvn_cases.py) specify the intended
bytes or first error. [Framing](framing.py) and the [instruction reader](instructions.py)
derive field values, absolute positions, output and records independently.
For matches the reader repeats a snapshot of the last D bytes. The Python
double copies forward through the growing output and has separate opcode logic.
The candidate receives files and arguments only.

The inventory checks every defined first byte on a successful instruction
and all 37 undefined bytes at their error locations. It also checks overlapping
copies for six match families, the two distance maxima, 65,536 no-ops, nonempty
adjacent raw blocks and mixed streams. All nine pairings of a changed distance
and a reuse instruction must occur. Each body error needs a later block with
a preceding successful instruction. Check explicit zero in all three distance
forms after setting a valid distance. Literal examples check frame and
instruction records independently. The two small default-budget probes declare
2^28 and 2^28 + 1 bytes with an undefined first opcode. The first must reach
that opcode. The second must stop at the limit.

[Apple calls](apple.py) check valid inputs with spare room. For malformed cases
four isolated runs vary capacity and fill. A zero or full-capacity return
cannot prove rejection. Every stable or fill-dependent disagreement must
match an exact [ledger](../COMPATIBILITY.md) entry and its pins. The six
high-bit framing-only inputs never go to Apple. Nothing updates a pin on failure.

[CLI trials](checks.py) compare bytes, all completed record lines, stderr,
status, aliases, files and unchanged inputs in fresh directories. The execution
digests bind every required invocation. The large sparse raw case checks the
default budget separately. A file-size cap forces a partial write on the 65,536
byte test. Inspect the retry loop separately because a premature I/O error
can look the same. Inspect the open order, handle reuse and direct decoder
calls too.

Save reports outside the checkout. Require a clean revision, matching linked
verdicts without skips, foreign dependencies or added axioms, and the independent
proof and candidate mutation checks in the [plan](../docs/decoder-plan.md).

## Phase 3 replay requirements

The source fixture reads both clean toolchain checkouts at the revisions
in [UPSTREAM.lock](../UPSTREAM.lock). For a worktree outside their usual
parent, the runner locates the shared Rattle checkout beside the locked
Apple source tree. A missing or modified checkout fails the comparison.
The manifest pins the Rattle revision and the whole ordered execution
digest through the sparse limit test, before any optional corpus trials.

For failed bit reads, shifted and unshifted cases distinguish the saved
triple position from the cursor after L and M. Four final weight codes
are each one bit short. The 14-bit code starts in the penultimate byte
because 13 bits remain. The other three start in the last byte.
Controls corrupt both later records and output bytes, test failures
after the first complete batch and require the named error and position.
The implementation audit must also check memory growth and batch reuse.
A file-size limit alone cannot show how many batches a writer buffered.
