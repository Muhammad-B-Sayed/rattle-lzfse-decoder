# Checking the scalar slice decoder

The [new entry point](../sliced/src/lib.rt) takes an input slice and
a disjoint, initialized destination. Its length is the output limit.
A successful call gives a count and leaves everything after that count
unchanged. Discard the whole destination on error. There is no partial
count. This is a library check. The published Phase 3 file commands keep
their existing behavior.

## What the proof checks

At a block boundary the decoder has written n bytes of the final answer.
Only the first n bytes of the buffer count as history. The rest still
matches the caller's original bytes. The next frame has to pass
`format::budget` before any payload can write to the output. The returned
end is fixed until that frame finishes.

The [LZVN loop](../slicevn/src/lib.rt) resets the previous copy distance
on every block. The [FSE loop](../slicefse/src/lib.rt) uses the existing
table decoder and literal reader. It subtracts the number of bytes still
owed from the admitted end to find the current position. Both loops
preserve the prefix of successful steps even when a later step fails.
Both use the [same forward copy](../wide/src/lib.rt). When the distance
is two, for example, a match starting after `ab` can copy `ababab`
by reading the newly written bytes. No remainder operation is needed.

The label `scalar` identifies that source algorithm. With optimization
the compiler can use vector instructions for non-overlapping copies.
An instruction outside the match loop does not qualify a wide kernel.

The [capacity proof](../capacity/specs/Lib.antt) covers the separate
[validity adapter](../cli/src/scalar.rt). Its only purpose is to run
the original file-based checks on a bounded allocation. The proof uses
a common bound on remaining frame steps, arbitrary history and the
same suffix on each side. Raising the limit preserves the exact result
if the smaller budget did not fail with a limit error at any position.
See the [six-stream certificate](fast-contracts.md#large-budget-certificate-for-the-validity-driver).
The real slice function has no 4 GiB cap.

## How to rerun

Start with a clean checkout. Set `STARTER` to the original framing-only
executable and `EXTRA` to a nonempty directory of separate raw files.
Choose a new absolute result path outside the checkout. Use a single
coordinated command for the build and tests.

```sh
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- \
    bash checks/scalar.sh "$RESULTS" "$STARTER" "$EXTRA"
```

The [host check](../checks/host.c) runs on each logical CPU allowed
to the process. It checks both processor support and the operating
system's enabled vector state. Compile it for baseline x86-64. Use
`v3` for this build. The `wide` argument requires the additional AVX-512
features too. This C program runs separately. It is never linked to a
decoder.

The [build audit](../checks/audit.py) checks the per-program proof
dependencies, compiler options, published bytes and standalone capacity
theorem. Read the generated assembly with the matching binary hashes.
The [page test](../checks/pages.py) compares 8 KiB and 4 GiB buffers on
an empty stream, a one-byte result and separate writes to both ends.
It checks the invalid LZVN instruction at byte 12 with limits of
2³² minus one, 2³² and 2⁶⁴ minus one. It records peak resident memory
and minor and major faults for each child. A 4 GiB sweep fails the
checks even if the answer is correct. On Linux the peak reported by
`wait4` can include the Python launcher's memory before the executable
starts. Read it as an upper bound. Compare the two sizes and page
faults together.

The [memory probe](../probe/src/main.rt) and [file adapter](../cli/src/scalar.rt)
call the same total library function. Their file and response handling
is outside the library's functional proof. The probe receives no expected
bytes. It uses the [direct memory protocol](slice-protocol.md) to return
the live addresses modulo 64, guards, input and destination. The file
adapter runs the original comparison, including four reference inspectors.
The two allocating decoders then run on the same revision and extra files.
Their executable hashes must differ. Every result after each report's
header must agree byte for byte, including errors and inspection records.

## Checking that the proofs reject mistakes

Use another new absolute path for `MUTATIONS`. Run these commands after
the scalar check passes, on the same host and revision.

```sh
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- \
    python3 -B checks/mutations.py "$MUTATIONS"
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- \
    python3 -B checks/joint.py "$MUTATIONS"
```

The [mutation check](../checks/mutations.py) builds a disposable copy
of the committed packages. It changes literal writes, match writes,
remembered distance, command execution and final count one at a time.
The proof must fail at the relevant obligation. The restored build
must pass. A separate change shortens a 65,536-byte distance by one
in both the mathematical rule and the implementation. The altered rule
can still prove the altered code. The [independent comparison](../checks/joint.py)
must reject its bytes at index 65,536. Never use this deliberately
incorrect program for timing or publication. The same change must fail
the real memory probe in `period.65536.v1` on the first call's prefix.
A crash or a rejection of the executable format would not test this.
