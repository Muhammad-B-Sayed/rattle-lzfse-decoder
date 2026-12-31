# Phase 4 direct memory checks

The [decoder contract](fast-contracts.md) applies to arbitrary disjoint
slices. This protocol tests concrete calls, including consecutive calls
on the same destination. It runs outside all speed measurements.

## Required program

Build one Rattle test executable per kernel selection as a
`rattle_binary` with the whole-program verdict, O3 and fallback disabled.
Its file code is unconfined. Audit the caller and link it to the same
total `decode_into` as the corresponding validity and timing drivers.
The caller handles framing, storage and reporting only. It cannot see
expected results. A Python double speaks the same protocol to test the
checker before those programs exist. Never count a double as a variant.

Run `PROGRAM REQUEST` with one ordinary binary file. Each file contains
one request. A well-formed request exits 0 with a binary response on
stdout and empty stderr, including on codec errors. Malformed requests
or wrong arguments exit 2 with empty stdout and `USAGE\n` on stderr.
Validate the complete request before calling the decoder. I/O failure
exits 3 with `IO\n` if writable. Reject crashes, timeouts, truncated
or excess data, fallback, unexpected files or a modified request file.

## Request bytes

Use little-endian unsigned integers without padding.

| Offset | Bytes | Value |
| ---: | ---: | --- |
| 0 | 4 | ASCII `LP4Q` |
| 4 | 1 | Input address modulo 64, in 0 through 63 |
| 5 | 1 | Destination address modulo 64, in 0 through 63 |
| 6 | 1 | Initial destination fill byte |
| 7 | 1 | Guard byte |
| 8 | 4 | Destination length, 0 through 8,388,608 |
| 12 | 4 | Number of calls, 1 through 8 |
| 16 | variable | One u32 byte count followed by those compressed bytes for each call |

Each input is at most 8,388,608 bytes. Their sum is at most 33,554,432.
Reject trailing bytes. The small request limit is independent of the
separate full-suite validity driver and the caller's general slice API.

Allocate the destination once and fill its logical slice once. For
each buffer allocate the logical length plus 191 bytes. From its actual
base address A select the start index
`64 + ((residue + 64 - (A mod 64)) mod 64)`. This leaves at least
64 guard bytes before and after the slice. Fill every unused byte with
the guard. Use the first byte beyond an empty slice to measure its start
address. Never dereference an empty slice. Do not reallocate the storage
while computing or checking addresses. Check **all** unused bytes in
the caller. Treat bytes outside the two immediately adjacent 64-byte
guards changing as a failed test too. Each input has separate storage.
Keep the entire destination and its guards between calls, even after
an error. Use several fills, including 00, 55, AA and FF in hex, with
a distinct guard in each case.

## Response bytes

Write the four ASCII bytes `LP4R` and the u32 call count. For each
call append the following fields in order.

1. Two bytes giving the measured input and destination address residues.
   A native program must report the actual residues. A double reports
   the requested pair and provides no evidence about alignment.
2. One ASCII status line ending in LF, at most 96 bytes including LF.
   Success is `OK N\n` with the exact written count. Failure is the
   Phase 3 `ERR reason position\n` line with no count. Use single spaces
   and canonical unsigned decimal without leading zeros except 0.
3. The 64 bytes immediately before the input, the complete input after
   the call and the following 64 bytes.
4. The 64 bytes immediately before the destination, the entire destination
   after the call and the following 64 bytes.

Sample these bytes from the actual live allocations before the next
call. Do not regenerate guards or echo the request in place of the
observed input. If a farther guard changes, exit 4 with `GUARD\n` on
stderr. A partial response is then a failure. Apart from the status
line, lengths follow directly from the request. A runner must cap
capture at the resulting maximum and reject any trailing byte.

The independent runner checks both residues, all four adjacent guards
and the entire post-call input on success and failure. Compute the
expected answer from the independent Phase 3 model with the exact
destination length. On success compare the count, the whole returned
prefix and every remaining byte to the prior snapshot. On error compare
the exact reason and position. The scratch contents are unspecified
on failure. Take the actual snapshot as the next initial destination
without interpreting any byte as history. Cross-check the same next
stream in a fresh process with another fill. A later call always starts
with empty history and an unset distance.

## Required negative controls

Run a good control, one change and the good control again. Require just
the intended failure at the named call or audit step. Freeze case keys,
requests, expected outcomes, variant names and counts before scoring.
Use changed response bytes for memory faults. Do not perform an invalid
memory access to demonstrate that the checker works.

| Change | Required observation |
| --- | --- |
| Corrupt a byte beyond the reported prefix on success | Changed suffix, even after a successful zero-byte result |
| Substitute capacity for the written count | Wrong count on a spare destination |
| Read a preexisting destination byte into the result | Wrong prefix on contrasting fills |
| Carry D between blocks or calls | Wrong distance result despite available old bytes |
| Shift the reported error by a byte | Wrong position with unchanged reason |
| Omit a required variant | Incomplete inventory |
| Change an input byte in the reply | Modified input, tested on success and error |
| Alter a leading or trailing guard | Changed guard on each side of each buffer, on success and error |
| Return a partial success after a later error | Wrong result class and publication of a count |
| Ignore capacity at a later block | Missing limit error at the start of that block |
| Substitute a scalar program for a wide target | Wrong linkage or missing reachable instruction class |

Also reject a wrong or missing call, wrong alignment, malformed line,
wrong reason, a missing result byte and excess output. Include both
sides of the admitted block boundary. On success the unused suffix
check covers bytes in the slice beyond the result. On error the proof
and a separate copy-kernel test cover the internal block bound, since
the public error gives no defined scratch prefix. Require both a fake
audit record in the checker tests and the real swapped executable at
implementation review. Audit instructions at the selected kernel and
test an implementation mutation there. Neither a program name nor bytes
alone identify which loop ran.

## Optional page experiment

The pinned standard library does not expose a protected-page API for
this driver. A separate host experiment can place buffers next to
unreadable pages and exercise starts, ends and tails. Record its build,
which cases ran and any fault. The pinned
[`rattle_join` rule](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/bazel/rules.bzl#L515-L517)
gives no verdict for such a joined image. Report it only as an auxiliary
runtime check. Do not link it into release, scored or timing binaries.

## Checking the test equipment

Use the Phase 3 [reference and scalar programs](fse-verification.md)
and the pinned Apple library. From the project root on the shared host,
run the checks under the resource coordinator.

```sh
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- bash -ec '
  python3 -B -m unittest -v oracle.test_phase4
  python3 -B -m oracle.phase4.verify --preflight
  python3 -B -m oracle.phase4.verify --selftest
  for program in bazel-bin/cli/reference bazel-bin/cli/rattle_lzfse
  do
    python3 -B -m oracle.phase4.verify --control "$program"
  done
'
```

The [frozen inventory](../oracle/phase4.json) separates three checks.

1. The [budget check](../oracle/phase4/preflight.py) recreates all
   10,512 scored trials and their original manifest. It binds each
   trial name, input hash, requested budget and adapter capacity.
   An inspector has no destination. The larger-budget rows also bind
   the exact answer, including errors. To see the individual rows use
   `python3 -B -m oracle.phase4.preflight` under the same gate. Repeat
   this check before scoring each native validity adapter.
2. The [memory runner](../oracle/phase4/protocol.py) compares a reply
   with the Phase 3 interpreter. Each [case](../oracle/phase4/cases.py)
   first checks that interpreter against a separately constructed answer.
   The hashes cover the ordered names, exact request bytes, result or
   first error, output length and digest, LZVN events, table rows and
   commands. They include all intermediate records and batch boundaries.
   The [Python double](../oracle/test_slice_candidate.py) parses requests
   independently and uses the earlier test decoders. It cannot measure
   native addresses. The [controls](../oracle/phase4/controls.py) change
   replies, decoder behavior and synthetic build records. No native
   executable qualifies through these records.
3. The allocating control runs each call as a separate Phase 3 decode
   at the requested capacity. It also compares the command inspector
   whenever the stream produces a command trace. This checks bytes,
   errors, cursor positions and state transitions. It gives no evidence
   about buffer reuse or which machine instructions a native kernel runs.

The length sweep covers raw, LZVN and both FSE headers. For the two
FSE streams each literal has four table entries. The current state holds
the high two bits of the next symbol in its lane. An eight-bit pull
supplies the rest of that next state. This lets each length use distinct
bytes, including the last few bytes of an incomplete group of four.
The declared literal count includes padding. The copy length excludes it.

The copy and short-distance tests change every expected byte between
successive nonempty calls. Two controls replace the second result with
the previous buffer, keeping a correct length and guards. The runner
must report a wrong prefix on the second call. For both FSE headers,
two commands in one block exercise a match followed by 78 or 80 literals.
This leaves room for a full store before the later literals replace its
unused lanes. An extra block would change the permitted store boundary.

The [window cases](../oracle/phase4/windows.py) use fixed table weights
to choose the next read widths. The first command has 229,372 bytes of
prior output, then 60 literals and a 312-byte match. A valid distance
lets the decoder reach the second triple. The literal cases test all
four failure positions. Both groups include zero-bit steps and nonzero
reserved bytes. A second set starts another full window at each of
65 through 71 usable bits, then switches to exact reads. Every bit above
the second cursor in its last byte is one. These bits came from the
first group and would be illegal as initial padding.
The [unit tests](../oracle/test_phase4.py) check the
coverage and the fixed bit examples independently.

## Running a native memory probe

First perform the [processor and OS checks](fast-contracts.md#executables-and-correctness-checks)
for the selected build. Use the resource coordinator as above. Pass the
native LP4Q program to `python3 -B -m oracle.phase4.verify --candidate PATH`.
This command checks the executable hash before and after the run and
prints the counts and digest. It sets `memory_only` and
`variant_audit_required` to true. The executable format check alone
cannot establish CPU compatibility, linkage or a proof verdict.
Keep the separate validity CLI on the original `oracle/run_diff.py` path.

For a reviewed inventory change, use `python3 -B -m oracle.phase4.verify
--draft PATH` under the gate with a new path outside the checkout. The
draft takes no candidate argument. Review every changed expectation and
repeat the controls before accepting it. Never rewrite the Phase 3 pins.
