#!/usr/bin/env python3
"""Reference self-test or non-vacuous candidate checks against the pinned Apple library."""
from __future__ import annotations

import argparse
from collections import Counter
from contextlib import nullcontext
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from oracle.apple import (HERE, LIB_LZFSE, MANIFEST, build_cases, bvx2_block_to_bvx1,
                          classify, digest, load_lib, observe, ref_decode, ref_encode)
from oracle.cases import builtins, extra_cases, raw, verify_inventory
from oracle.checks import Mismatch, default_limit, invocations, run_trial
from oracle.framing import EOS, EXIT, HEADERS, LIMIT, inspect


def validate_stream(lib, data, plain):
    frames, error = inspect(data)
    if error or not frames or sum(f.raw for f in frames) != len(plain):
        raise ValueError(f"invalid reference framing: {error}")
    if ref_decode(lib, data, len(plain)) != plain:
        raise ValueError("Apple byte mismatch")
    if not plain and ref_decode(lib, data[:-4] + raw(b"S") + EOS, 1) != b"S":
        raise ValueError("Apple empty-output sentinel failed")
    return frames


def selftest():
    lib = load_lib()
    seen = set()
    cases = build_cases(lib)
    for name, plain, stream in cases:
        frames = validate_stream(lib, stream, plain)
        seen.update(f.tag for f in frames)
        print(f"PASS [ref:{name}] {frames[0].tag} input={len(plain)} encoded={len(stream)}")
    if len(cases) < 7 or seen != {tag.decode() for tag in HEADERS}:
        raise ValueError("reference coverage dropped")
    print("Reference only. All tags observed:", *sorted(seen))
    return 0


def check_observations(case, rows):
    outcome = classify(rows)
    expected = MANIFEST["differences"].get(case.name)
    if expected is None and outcome in ("stable", "fill-dependent"):
        raise ValueError(f"{case.name}: unreviewed Apple difference ({outcome})")
    if expected is not None:
        observed = {"class": outcome, "input": digest(case.stream),
                    "error": list(case.error), "output": rows[0][-1]}
        if "results" in expected:
            del observed["output"]
            observed["results"] = [[n, sha] for _, _, n, sha in rows[:2]]
        if expected != observed or outcome not in ("stable", "fill-dependent"):
            raise ValueError(f"{case.name}: unreviewed Apple difference ({outcome})")
    return outcome


def check_phase(phase):
    if MANIFEST["phase"] != "2" or phase not in (None, "2", "full"):
        raise ValueError("phase mismatch: this suite requires Phase 2 or the full-format diagnostic")


def check_coverage(inventory, max_decoded_raw, observed_differences, full):
    if max_decoded_raw < 65536 or max_decoded_raw != inventory["max_valid_raw"]:
        raise ValueError("mandatory raw decode missing")
    if not full and observed_differences != set(MANIFEST["differences"]):
        raise ValueError("unused or missing difference entry")


def trial_key(case, trial):
    """Fingerprint required executions, including arguments, statuses and byte expectations."""
    return json.dumps([case.name, trial.label, trial.args, trial.layout, trial.code,
                       trial.err.hex(), digest(trial.stdout), trial.full_unsupported,
                       None if trial.output is None else digest(trial.output)]).encode() + b"\n"


def sparse_trace():
    return dict(trial="sparse/over-default", input=MANIFEST["sparse_input_sha256"],
                expected_exit=17, expected_error="ERR limit 0", budget=LIMIT)


def encode_smoke(lib, binary, timeout):
    # Preserve the existing encoder smoke command separately from all phase verdicts.
    for name, plain, _ in build_cases(lib):
        with tempfile.TemporaryDirectory() as tmp:
            src, out = Path(tmp) / "in", Path(tmp) / "out"
            src.write_bytes(plain)
            status = subprocess.run([binary, "encode", src, out], cwd=tmp,
                                    timeout=timeout, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if status.returncode or not out.is_file() or out.stat().st_size > len(plain) + 65536:
                raise ValueError(f"encode smoke failed: {name}")
            validate_stream(lib, out.read_bytes(), plain)
    print("Encoder smoke only. No decoder evidence.")
    return 0


def run_candidate(binary, args, report):
    if args.mode != "encode" and args.phase in (None, "3", "full"):
        from oracle.phase3 import run
        return run(binary, args, report)
    if args.phase == "2-full":
        args.phase = "full"
    check_phase(args.phase)
    lib = load_lib()
    if args.mode == "encode":
        return encode_smoke(lib, binary, args.timeout)
    cases = list(builtins(lib))
    inventory = verify_inventory(cases)
    full = args.phase == "full"
    mode = "full" if full else "2"
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=HERE, capture_output=True, text=True)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=HERE, capture_output=True)
    with binary.open("rb") as file:
        identity = hashlib.file_digest(file, "sha256").hexdigest()
    counts = Counter(dict(passes=0, mismatches=0, unsupported=0, unexpected_unsupported=0,
                          timeouts=0, crashes=0, fallbacks=0, decoded=0))
    errors = Counter()
    apple = Counter()
    decoded_blocks = Counter()
    executed = hashlib.sha256()
    observations = hashlib.sha256()
    observed_differences = set()
    max_decoded_raw = 0
    complete = False

    def log(record, display=False):
        line = json.dumps(record, sort_keys=True)
        if report:
            print(line, file=report)
        if display:
            print(line, flush=True)

    def failed(diff, evidence):
        counts["mismatches"] += 1
        bucket = {"timeout": "timeouts", "crash": "crashes",
                  "unexpected-unsupported": "unexpected_unsupported",
                  "unsupported": "unsupported", "fallback": "fallbacks"}.get(diff.kind)
        if bucket:
            counts[bucket] += 1
        log(dict(evidence, failure=str(diff)), True)

    log(dict(phase=mode, suite=MANIFEST["phase"], revision=revision.stdout.strip() or "unknown",
             dirty=bool(status.stdout) if status.returncode == 0 else None,
             candidate=identity, library=MANIFEST["library_sha256"], timeout=args.timeout,
             seed=MANIFEST["seed"], mutations=MANIFEST["mutations"], **inventory), True)

    def exercise(c, extra=False):
        nonlocal max_decoded_raw
        trace = {"case": c.name, "category": c.kind, "input": digest(c.stream)}
        if c.kind == "valid":
            validate_stream(lib, c.stream, c.plain)
            trace["apple"] = "valid"
        elif c.kind == "malformed":
            rows = observe(lib, c.stream, c.source_size, args.timeout)
            trace["observations"] = rows
            trace["apple"] = check_observations(c, rows)
            if trace["apple"] in ("stable", "fill-dependent"):
                observed_differences.add(c.name)
        else:
            trace["apple"] = "framing-only"
        apple[trace["apple"]] += 1
        observations.update(json.dumps(trace, sort_keys=True).encode())
        log(trace)
        for trial in invocations(c, full):
            key = f"{c.name}/{trial.label}"
            evidence = dict(trial=key, expected_exit=trial.code, expected_error=trial.err.decode().strip(),
                            budget=trial.budget)
            try:
                run_trial(binary, c.stream, trial, args.timeout)
            except Mismatch as diff:
                failed(diff, evidence)
                if not (full and diff.kind == "unsupported"):
                    return False
            else:
                if trial.code == 10:
                    counts["unsupported"] += 1
                else:
                    counts["passes"] += 1
                if trial.label == "decode" and not trial.code:
                    counts["decoded"] += 1
                    if not extra and c.kind == "valid":
                        for frame in inspect(c.stream)[0]:
                            if frame.tag in ("bvx-", "bvxn") and frame.raw:
                                decoded_blocks[frame.tag] += 1
                            if frame.tag == "bvx-":
                                max_decoded_raw = max(max_decoded_raw, frame.raw)
                if trial.code >= 10:
                    errors[trial.err.split()[1].decode()] += 1
                log(dict(evidence, matched=True))
            if not extra:
                executed.update(trial_key(c, trial))
        return True

    for case in cases:
        if full and case.kind != "valid":
            continue
        if not exercise(case):
            break
    else:
        check_coverage(inventory, max_decoded_raw, observed_differences, full)
        if not full:
            # Large, sparse CLI-only input. Never keep it in the in-memory inventory.
            trace = sparse_trace()
            try:
                default_limit(binary, args.timeout, lib=lib)
            except Mismatch as diff:
                failed(diff, trace)
            else:
                log(dict(trace, matched=True))
                counts["passes"] += 1
                errors["limit"] += 1
            executed.update(json.dumps(trace, sort_keys=True).encode())
        if executed.hexdigest() != MANIFEST["executions"][mode]:
            raise ValueError("mandatory execution inventory mismatch")
        if not counts["decoded"] or not all(decoded_blocks[k] for k in ("bvx-", "bvxn")):
            raise ValueError("no successful nonempty raw or LZVN decodes")
        if not full and (set(errors) != set(EXIT) - {"unsupported_bvxn"} or set(apple) != {"valid", "zero", "capacity", "stable", "fill-dependent", "framing-only"}):
            raise ValueError("mandatory outcome coverage dropped")
        complete = True
        if args.extra_corpus:
            for case in extra_cases(args.extra_corpus, lib):
                if not exercise(case, extra=True):
                    complete = False
                    break
    with binary.open("rb") as file:
        if identity != hashlib.file_digest(file, "sha256").hexdigest():
            raise ValueError("candidate changed during run")
    log(dict(summary=dict(counts), reasons=dict(errors), apple=dict(apple), decoded_blocks=dict(decoded_blocks),
             full_only_unsupported=full and complete and 0 < counts["unsupported"] == counts["mismatches"],
             max_decoded_raw=max_decoded_raw, observed_differences=sorted(observed_differences),
             multi_block_raw=inventory["multi_block_raw"], mixed_valid=inventory["mixed_valid"],
             observations=observations.hexdigest(), executed=executed.hexdigest()), True)
    return int(counts["mismatches"] != 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--selftest", action="store_true")
    modes.add_argument("--candidate", type=Path, metavar="BIN")
    parser.add_argument("--mode", choices=["decode", "encode"])
    parser.add_argument("--phase", choices=["1", "2", "2-full", "3", "full"])
    parser.add_argument("--timeout", type=float, default=5.0)
    parser.add_argument("--report", type=Path, help="write a new JSON Lines evidence file")
    parser.add_argument("--extra-corpus", type=Path, metavar="DIR")
    args = parser.parse_args()
    if not math.isfinite(args.timeout) or not 0 < args.timeout <= 600:
        parser.error("timeout must be positive and at most 600 seconds")
    try:
        if args.selftest:
            if args.phase or args.mode or args.report or args.extra_corpus:
                parser.error("selftest is reference-only")
            return selftest()
        if args.mode == "encode" and (args.phase or args.extra_corpus or args.report):
            parser.error("encoder smoke does not support decoder options")
        binary = args.candidate.resolve(strict=True)
        if not binary.is_file() or not os.access(binary, os.X_OK):
            parser.error("candidate must be an executable file")
        with args.report.open("x") if args.report else nullcontext() as report:
            return run_candidate(binary, args, report)
    except (OSError, ValueError, KeyError, EOFError, subprocess.TimeoutExpired) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
