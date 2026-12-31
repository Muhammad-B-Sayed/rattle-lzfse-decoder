"""Freeze and verify Phase 4 test equipment. Never report a native verdict here."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from oracle.apple import HERE, digest
from oracle.checks import Mismatch as TrialMismatch, run_trial
from oracle.phase3 import encode, operations
from oracle.phase4.cases import cases
from oracle.phase4.controls import VARIANTS, controls, malformed
from oracle.phase4.preflight import preflight
from oracle.phase4.protocol import DOUBLE, Mismatch, run

PINS = HERE / "phase4.json"


def summarize(result):
    def trace(records):
        return records.size, records.lines, records.sha256, records.batches

    output = (len(result.output), digest(result.output)) if result.output is not None else None
    return output, result.error, digest(result.ops), trace(result.tables), trace(result.commands)


def allocating_control(binary, request, expected):
    """Confirm the frozen answers on a Phase 3 CLI, including intermediate steps."""
    for packet, result in zip(request.calls, expected, strict=True):
        for trial in operations(result, request.capacity, explicit=True):
            if trial.label.startswith("decode.") or (
                trial.args[0] == "lmd-stream" and result.commands.lines
            ):
                run_trial(binary, packet, trial, 40)


def suite(binary=None, exercise=run):
    """A row enters the completed hash only after every call has passed."""
    keys, counts, calls = set(), Counter(), Counter()
    completed = hashlib.sha256()
    groups = {}
    for case in cases():
        if case.name in keys:
            raise ValueError("duplicate " + case.name)
        keys.add(case.name)
        group = case.name.partition(".")[0]
        expected = case.expectations()
        fingerprint = encode([case.name, digest(case.request.encode()),
                              [summarize(r) for r in expected]]) + b"\n"
        if binary:
            try:
                exercise(binary, case.request, expected)
            except (Mismatch, TrialMismatch) as exc:
                raise ValueError(f"{case.name}: {exc}") from exc
        counts[group] += 1
        calls[group] += len(expected)
        completed.update(fingerprint)
        groups.setdefault(group, hashlib.sha256()).update(fingerprint)
    return dict(requests=sum(counts.values()), calls=sum(calls.values()),
                completed=completed.hexdigest(),
                groups={g: [counts[g], calls[g], h.hexdigest()] for g, h in groups.items()})


def certificate():
    evidence = preflight()
    return dict(trials=evidence["trials"], manifest=evidence["manifest"],
                executed=evidence["executed"], capacities=evidence["capacities"],
                large=digest(encode(evidence["large"])), direct=evidence["direct"])


def summary(rows):
    records = list(rows)
    names = [row[0] for row in records]
    if len(set(names)) != len(records) or not records:
        raise ValueError("missing or duplicate control")
    return dict(count=len(records), sha256=digest(encode(records)))


def same(name, actual, expected):
    if encode(actual) != encode(expected):
        raise ValueError(f"changed {name}: {actual}")


def checked_suite(binary, pins):
    same("variant names and widths", VARIANTS, pins["variants"])
    same("invalid requests", summary(malformed(binary)), pins["malformed"])
    result = suite(binary)
    same("memory checks", result, pins["memory"])
    return result


def verify_budget():
    """Run before every validity adapter. Never change a Phase 3 expectation."""
    pins = json.loads(PINS.read_text())
    result = certificate()
    same("budgets", result, pins["budget"])
    return result


def identity(binary):
    with binary.open("rb") as file:
        header = file.read(20)
        if header[:6] != b"\x7fELF\x02\x01" or header[18:20] != b"\x3e\x00":
            raise ValueError("expected an x86-64 Linux executable")
        file.seek(0)
        return hashlib.file_digest(file, "sha256").hexdigest()


def candidate(path):
    """Run only after separate processor and OS checks for the selected target."""
    binary = path.resolve(strict=True)
    if binary.samefile(DOUBLE):
        raise ValueError("the Python double cannot qualify as a candidate")
    before = identity(binary)
    pins = json.loads(PINS.read_text())
    result = checked_suite(binary, pins)
    if identity(binary) != before:
        raise ValueError("candidate changed during run")
    return dict(memory_only=True, variant_audit_required=True, binary=before,
                memory=result, malformed=pins["malformed"]["count"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--draft", type=Path, help="create new evidence outside the checkout")
    action.add_argument("--selftest", action="store_true", help="test the checker with the double")
    action.add_argument("--preflight", action="store_true", help="check the complete budget inventory")
    action.add_argument("--control", type=Path, help="compare answers with a Phase 3 CLI")
    action.add_argument("--candidate", type=Path, help="memory only, after host feature checks")
    args = parser.parse_args()
    if args.draft:
        if args.draft.resolve().is_relative_to(HERE.parent):
            parser.error("choose a new file outside the repository")
        # Only the fixed answers and the model supply positive expectations.
        # Use the double solely for the separate malformed and fault controls.
        evidence = dict(variants=VARIANTS, budget=certificate(), memory=suite(),
                        malformed=summary(malformed(DOUBLE)), controls=summary(controls()))
        with args.draft.open("x") as out:
            print(json.dumps(evidence, sort_keys=True, indent=2), file=out)
        print("Review before installing", args.draft)
    elif args.preflight:
        print(json.dumps(verify_budget(), sort_keys=True))
    elif args.candidate:
        try:
            print(json.dumps(candidate(args.candidate), sort_keys=True))
        except (ValueError, Mismatch, OSError) as error:
            parser.error(str(error))
    elif args.control:
        pins = json.loads(PINS.read_text())
        binary = args.control.resolve(strict=True)
        result = suite(binary, allocating_control)
        same("allocating control", result, pins["memory"])
        print(json.dumps(dict(allocating_only=True, binary=digest(binary.read_bytes()),
                              memory=result), sort_keys=True))
    else:
        pins = json.loads(PINS.read_text())
        result = checked_suite(DOUBLE, pins)
        negative = summary(controls())
        same("checker controls", negative, pins["controls"])
        print(json.dumps(dict(double_only=True, memory=result,
                              malformed=pins["malformed"]["count"], controls=negative["count"]),
                         sort_keys=True))


if __name__ == "__main__":
    main()
