# Checking the FSE decoder

Use a clean checkout with the pins in [UPSTREAM.lock](../UPSTREAM.lock).
The [verification guide](verification.md) covers the build and comparison.
The [driver](../oracle/run_diff.py) checks the [recorded cases](../oracle/phase3.jsonl).
Use the verification scripts in this checkout. They check that a wrapper
used for a deliberate corruption preserves write errors on other inputs.

## What the two programs share

The [reference entry point](../cli/src/reference.rt) calls `format::decode`.
The [scalar entry point](../cli/src/main.rt) calls `decoder::decode`. Both
use the [same file driver](../cli/src/driver.rt). Decoding succeeds before
the driver opens an output file. Neither path calls a separate inspector
or runs the decoder twice.

| Operation | Reference | Scalar |
| --- | --- | --- |
| Frame and output limit | `format::frame`, `format::budget` | Same |
| Counts, states, weights and sums | `steps::header`, `weights::decode`, `tables::valid` | Same |
| Codes, state bases and row lookup | `tables::code`, `tables::base`, `dictionary::lookup` | Same |
| Table rows | `tables::reference`, shift for each row | `tables::scalar`, split each symbol run |
| Starting position and padding | `backward::init` | Same |
| Literal states | `literals::reference`, individual bits | `literals::scalar`, cached bytes |
| Commands | `commands::reference`, `triples::read` | `commands::scalar`, `triples::cached` |
| Value and distance checks | `steps::unpack`, `steps::check` | Same |
| Match source | Growing output | Period in the pre-match output |

Agreement between the programs cannot expose a mistake they share.
The independent interpreter, the Apple library, the full table comparison
and the joint rule and code change below check those shared decisions.

The scalar decoder has no inspection argument. The reference path records
literal and command steps only for `lmd-stream`. The weight and row printer
uses the admitted block's own table data. Both inspection modes call
`format::inspect::step` with the remaining bytes and the current history.
Each iteration consumes the batch, writes every line, then checks the
status. A failed write returns an I/O error. A successful write followed
by a failed codec step preserves the committed records.

## Run the stronger comparison

Set `STARTER` to the original framing-only program and `EXTRA` to a
separate, previously unused corpus directory. The report destinations
must be new files outside the repository. Keep the Git revision, binary
hashes and complete reports. Run on the shared host with the same
coordinator used for the build.

```sh
export STARTER EXTRA
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- bash -ec '
  dir=$(mktemp -d)
  echo "$dir"
  git rev-parse HEAD
  test -z "$(git status --porcelain)"
  for name in reference rattle_lzfse
  do
    program=bazel-bin/cli/$name
    cmp "$program" "$program.verdict"
    sha256sum "$program"
    python3 -B oracle/verify_phase3.py --starter "$STARTER" --candidate "$program"
    python3 -B oracle/run_diff.py --candidate "$program" --timeout 40 \
      --extra-corpus "$EXTRA" --report "$dir/$name.jsonl"
  done
  tail -n +2 "$dir/reference.jsonl" | cmp - <(tail -n +2 "$dir/rattle_lzfse.jsonl")
'
```

Check each report header separately. The two candidate hashes should
differ. Check the same clean revision, manifest, library, seed and timeout.
The driver compares bytes, diagnostics, pre-existing outputs, all inspection
records and failed writes. It also checks that every required trial ran.
The [ledger](../COMPATIBILITY.md#phase-3-comparison-ledger) explains cases
where matching Apple's return value alone would give a wrong answer.

## Check the proofs independently

Inspect the Bazel actions for both linked programs and the separate
fixed examples using this query inside the same build slot.

```sh
bazel aquery 'mnemonic("Rattle(Verdict|Theorem|Typing)", deps(//cli:reference + //cli:rattle_lzfse + //format/claims))' --output=jsonproto
```

Check the theorem and typing actions for `//format/claims` separately.
Neither released program links this package.
Require both whole-program verdicts with optimization, disabled fallback
and the expected project typing proofs. Check the published bytes against
each verdict. Check for proof skips, extra axioms, foreign dependencies
and any unconfined code outside the file driver and entry points.

In disposable copies of the packages, change one implementation at a
time. Invert a bit in each match copy, move the table split by one row,
ignore the row offset, reverse an input bit, change the refill multiplier,
move the error anchor or flip a literal byte. Require a failure of the
affected proof. A parser or build error does not count.

For a different control, change both the command rule and the code to
return distance 65,535 when the validated distance and history length
are both 65,536. This shorter distance is in bounds. Both altered programs
should still prove the altered rule. The unchanged driver must reject
`past.65536.0.v1/decode` at byte 65,536. Rebuild and rerun with the
original sources afterward.

## Check memory

Use `oracle.fse_cases.dense(n)` for n equal to 1, 2, 16 and 64. Each stream
has one raw byte of output. Every FSE frame adds 40,000 literals and
10,000 commands to the inspection text. Run each command in a fresh process
with `--max-output 1`, send inspection output to a draining sink and record
the child's peak resident memory. Check status and the one decoded byte.
The separate comparison must read the entire trace and verify its hashes.
Only compare these measurements for the same build and host.
