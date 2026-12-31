# Review and run the reserved comparison

This path covers the [expanded field](../remaining/README.md). It selects
one program per family from the same 68 builds that completed all 30
development passes. The original nine-rival check stays separate.

[Prepare](prepare.py) a private proposal before requesting review. It checks
the proof receipt, 55-file qualification, raw development observations,
calibration at one, two and four calls, the 33 winners and their recheck.
It reads the partition manifest but uses only development payloads. A separate
untimed decode records which libraries the Linux loader initializes.
The proposal also identifies the Java and .NET runtimes, launcher scripts,
managed code and support files. These records contain local paths. Keep
them outside source distributions.

Set BASE to the working directory used by the combined development
comparison. PROOF is the directory containing verified.json and field-90.
Use a new private directory for RUN. Use the project's host coordinator
from the repository root. The shell function checks the host before
each command and must run outside any enclosing gate.

~~~bash
reserved_check() {
    local profile=$1
    shift
    python3 ../_coord/gate.py status &&
        python3 ../_coord/gate.py run --project rattle-lzfse --profile "$profile" --timeout 10800 -- "$@"
}
reserved_check rattle python3 -B -m unittest bench.reserved.test_run bench.remaining.test_roster
reserved_check rattle python3 -B -m bench.reserved.clock_checks
reserved_check rattle python3 -B -m bench.reserved.validator_controls "$BASE" "$BASE/checked-drivers"
reserved_check rattle python3 -B -m bench.reserved.vector_guards "$BASE" "$BASE/checked-vectors"
reserved_check rattle python3 -B -m bench.reserved.jvm bytecode "$BASE" "$BASE/jvm-check"
reserved_check bench python3 -B -m bench.reserved.jvm inspect "$BASE" "$BASE/jvm-check"
mkdir "$RUN"
reserved_check rattle python3 -B -m bench.reserved.prepare "$BASE" "$PROOF" "$RUN/proposal.json"
~~~

The [clock and Java checks](clock.md) use the exact host clock implementation.
The controller clears inherited runtime and loader options. It gives every
child the same short environment. The reviewed launcher scripts still set
their own runtime flags. Diagnostic builds and VM traces stay out of the
ranking. Keep these directories private.

## Before timing reserved files

Obtain independent review of the decoder and a separate review of the
measurement code, roster, inputs and proposal. Resolve any blockers first.
Keep the complete conclusions in implementation.md and measurement.md
inside RUN. If both approve this exact comparison, record approval.json
with the decision set to `approved`, the printed proposal fingerprint
under `proposal`, and each review file's SHA-256 under `implementation`
and `measurement`. Record the SHA-256 of approval.json separately before
the rehearsal. The operator checks the review decisions. The program
checks that the approved evidence has stayed the same.

## One rehearsal and one final run

Use that separate digest as APPROVAL. Give the printed rehearsal receipt
to the final command as INTEGRATION. Keep the final receipt as FINAL.
Record each outside the run directory before the next step.

~~~bash
reserved_check bench python3 -B -m bench.reserved.run integration "$BASE" "$RUN" "$APPROVAL"
reserved_check bench python3 -B -m bench.reserved.run final "$BASE" "$RUN" "$APPROVAL" --integration "$INTEGRATION"
reserved_check rattle python3 -B -m bench.reserved.run score "$BASE" "$RUN" "$APPROVAL" --integration "$INTEGRATION" --final "$FINAL"
~~~

[The runner](run.py) refuses to restart an existing stage. Preserve and
report any failed or incomplete attempt. Never use the rehearsal for tuning.
One integration pass covers 11 files and 33 programs. The 64 final passes
use 11 different files. Each new process warms up three times and then
decodes four times into separate slots. All 23,232 final batches count.
The runner checks the selected executables and dependencies between passes.
The loader trace runs only on a separate development input, outside timing.
It cannot rule out a library loaded only for a particular file.

The score includes every pass, all eight thresholds, the individual file
results and a separate check of sensitivity to the file mix. A margin
requires at least 50 strict joint wins and a geometric mean above the
same margin against every rival. Review the raw evidence, failures, scope
and final result before making a claim under the [protocol](../README.md).
