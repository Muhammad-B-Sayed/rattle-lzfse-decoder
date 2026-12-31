"""Full-format comparison. Phase 2 stays independently reproducible."""

from __future__ import annotations

import hashlib
import json
import subprocess
from collections import Counter
from dataclasses import replace

from oracle.apple import HERE, MANIFEST, classify, digest, load_lib, observe, ref_encode
from oracle.cases import builtins, extra_cases, raw, verify_inventory
from oracle.checks import DECODE, FRAMES, OPS, IO, Mismatch, Trial, default_limit, invocations, run_trial
from oracle.framing import LIMIT, inspect
from oracle.fse_cases import RATTLE_COMMIT, SEED, conflicts, generated, samples
from oracle.fse_model import EXITS, TRACE_LIMIT, evaluate
from oracle.trace_check import storage_class

PINS = HERE / "phase3.jsonl"
TRACE_MODES = ("fse-tables", "lmd-stream")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def result_trial(t, error):
    if not error:
        return t
    reason, pos = error
    return replace(t, code=EXITS[reason], err=f"ERR {reason} {pos}\n".encode(), output=None)


def probes(result, limit=LIMIT, *, explicit=False):
    suffix = ("--max-output", str(limit)) if explicit else ()
    key = f".budget.{limit}" if explicit else ""
    for cmd, trace in zip(TRACE_MODES, (result.tables, result.commands)):
        yield result_trial(
            Trial(cmd + key, (cmd, "input") + suffix, trace=trace, budget=limit), result.error
        )


def operations(result, budget=LIMIT, *, explicit=False):
    suffix = ("--max-output", str(budget)) if explicit else ()
    key = f".budget.{budget}" if explicit else ""
    for label, layout in (("decode", "absent"), ("existing", "existing")):
        yield result_trial(
            Trial(label + key, DECODE + suffix, output=result.output, layout=layout, budget=budget),
            result.error,
        )
    yield result_trial(Trial("ops" + key, OPS + suffix, stdout=result.ops, budget=budget), result.error)
    yield from probes(result, budget, explicit=explicit)


def extra_checks(name, data, result):
    if name == "constant":
        for mode in TRACE_MODES:
            for n, args in enumerate(
                [
                    (),
                    ("input", "extra"),
                    ("--path",),
                    ("input", "--max-output"),
                    ("input", "--max-output=1"),
                    ("input", "--max-output", "-1"),
                    ("input", "--max-output", ""),
                    ("input", "--max-output", "+1"),
                    ("input", "--max-output", "30000000000000000000"),
                    ("input", "--max-output", "1", "--max-output", "2"),
                    ("input", "--other", "1"),
                    ("input", "--max-output", str(2**64)),
                    ("input", "--max-output", "4", "5"),
                ]
            ):
                yield Trial(f"usage.{mode}.{n}", (mode,) + args, 2, b"USAGE\n", layout="missing")
            yield Trial(mode + ".missing", (mode, "input"), layout="missing", **IO)
        for spelling in ("00", "0" * 100 + "4"):
            budget = int(spelling)
            for t in probes(evaluate(data, budget), budget, explicit=True):
                yield replace(t, label=t.label + ".leading", args=t.args[:-1] + (spelling,))
    if name == "batches":
        yield Trial("decode.broken-diagnostic", DECODE, layout="full-stderr", code=3)
    if name in ("batches", "batches-ok", "constant"):
        for t in probes(result):
            yield Trial(t.label + ".sink", t.args, layout="full", **IO)
            if name == "batches":
                yield replace(t, label=t.label + ".order", layout="order")
                yield Trial(
                    t.label + ".broken-diagnostic", t.args, layout="full-stderr", trace=t.trace, code=3
                )
                yield Trial(t.label + ".later-write", t.args, layout="later-write", trace=t.trace, **IO)
    if name in ("constant", "batches", "batches-ok", "paired.1.96.2.80", "pair.vn.v2"):
        frames, _ = inspect(data)
        total = sum(f.raw for f in frames)
        for limit in (0, total - 1, total, 2**64 - 1):
            yield from operations(evaluate(data, limit), limit, explicit=True)


def new_inputs(lib):
    for label, data, expected, size in samples():
        yield label, data, expected, size, 1 if label.startswith("dense.") else LIMIT
    for label, first, second, both, fixed, budget in conflicts():
        for shifted, prefix in (("", b""), (".shift", raw(b""))):
            yield "order." + label + shifted, prefix + both, first, 1024, budget
            yield "repair." + label + shifted, prefix + fixed, second, 1024, budget
    for label, data, expected, size in generated(lib):
        yield label, data, expected, size, LIMIT


def agree(name, result, expected):
    if expected is None:  # Seeded changes are classified by the independent interpreter.
        return
    if isinstance(expected, bytes):
        actual = result.output
    elif isinstance(expected, str):
        actual = result.error[0] if result.error else None
    else:
        actual = result.error
    if actual != expected:
        raise ValueError(f"{name}: fixed label disagrees with model ({result.error})")


def fingerprint(trials):
    h = hashlib.sha256()
    labels = set()
    for t in trials:
        if t.label in labels or t.code == 10 or t.full_unsupported is not None:
            raise ValueError(f"invalid Phase 3 trial {t.label}")
        labels.add(t.label)
        trace = (
            None if t.trace is None else [t.trace.size, t.trace.lines, t.trace.sha256, t.trace.batches]
        )
        h.update(
            encode(
                [
                    t.label,
                    t.args,
                    t.layout,
                    t.budget,
                    t.code,
                    t.err.hex(),
                    digest(t.stdout),
                    digest(t.output) if t.output is not None else None,
                    trace,
                ]
            )
            + b"\n"
        )
    return h.hexdigest()


def fixture(lib, name, data, expected, size, limit, timeout):
    result = evaluate(data, limit)
    agree(name, result, expected)
    frames, error = inspect(data)
    trials = [Trial("frames", FRAMES, stdout=b"".join(f.line() for f in frames)).rejection(error)]
    if name.startswith("dense."):
        # The cap probe is separate from this mandatory, streamed CLI check.
        if sum(f.raw for f in frames) != 1:
            raise ValueError("dense stream changed")
        trials.extend(operations(result, 1, explicit=True))
    else:
        trials.extend(operations(result, limit, explicit=limit != LIMIT))
    trials.extend(extra_checks(name, data, result))
    rows = observe(lib, data, size, timeout)
    outcome = classify(rows)
    if result.output is not None:
        answer = (len(result.output), digest(result.output))
        if any(row[2:] != answer or row[2] == row[0] for row in rows):
            raise ValueError(f"{name}: successful model differs from Apple")
        if not result.output:
            from oracle.run_diff import validate_stream

            validate_stream(lib, data, b"")
    # Store all four outcomes compactly. The first two columns are capacity and fill.
    info = dict(
        name=name,
        bytes=len(data),
        input=digest(data),
        budget=limit,
        error=result.error,
        output=digest(result.output) if result.output is not None else None,
        apple=outcome,
        observations=rows,
        trials=fingerprint(trials),
        tables=result.tables.sha256,
        commands=result.commands.sha256,
        command_bytes=result.commands.size,
        command_lines=result.commands.lines,
    )
    return info, trials


def migrate(case, old, mapping):
    """Replace exactly the former unsupported trials. Everything else keeps its pin."""
    cache = {}
    for t in old:
        if t.code != 10:
            yield t
            continue
        if t.budget not in cache:
            cache[t.budget] = evaluate(case.stream, t.budget)
        result = cache[t.budget]
        new = result_trial(
            replace(
                t,
                code=0,
                err=b"",
                stdout=result.ops if t.args[0] == "lzvn-ops" else b"",
                output=result.output if t.args[0] == "decode" else None,
            ),
            result.error,
        )
        mapping[case.name + "/" + t.label] = [new.code, new.err.decode().strip()]
        yield new
    if cache:
        for limit, answer in cache.items():
            yield from probes(answer, limit, explicit=limit != LIMIT)
    elif case.name in ("end", "one", "prefix-error", "vn.overlap", "err.end.4"):
        yield from probes(evaluate(case.stream))


def retained(lib, timeout, mapping, header):
    from oracle.run_diff import check_observations, sparse_trace, trial_key, validate_stream

    cases = list(builtins(lib))
    verify_inventory(cases)
    original = hashlib.sha256()
    seen = set()
    for c in cases:
        info = dict(name=c.name, input=digest(c.stream), category=c.kind)
        if c.kind == "valid":
            validate_stream(lib, c.stream, c.plain)
        elif c.kind == "malformed":
            outcome = observe(lib, c.stream, c.source_size, timeout)
            info["apple"] = check_observations(c, outcome)
            info["observations"] = outcome
            if info["apple"] in ("stable", "fill-dependent"):
                seen.add(c.name)
        old = list(invocations(c))
        for t in old:
            original.update(trial_key(c, t))
        trials = list(migrate(c, old, mapping))
        if c.kind == "valid" and trials[0].output != c.plain:
            raise ValueError(f"{c.name}: model did not reproduce the original")
        info["trials"] = fingerprint(trials)
        yield info, c.stream, trials
    original.update(json.dumps(sparse_trace(), sort_keys=True).encode())
    if original.hexdigest() != MANIFEST["executions"]["2"] or seen != set(MANIFEST["differences"]):
        raise ValueError("legacy trial or difference coverage changed")
    if len(mapping) != 85 or sum(v[0] == 0 for v in mapping.values()) != 49:
        raise ValueError("Phase 2 migration coverage changed")
    header["retained"] = original.hexdigest()


def suites(lib, timeout, manifest):
    mapping = manifest["migration"]
    retained_hash = hashlib.sha256()
    new = iter(new_inputs(lib))

    def add(args):
        name, data = args[:2]
        info, trials = fixture(lib, *args, timeout)
        if name in manifest["cases"]:
            raise ValueError("duplicate Phase 3 case " + name)
        manifest["cases"][name] = info
        return info, data, trials

    for info, data, trials in retained(lib, timeout, mapping, manifest):
        retained_hash.update(encode(info) + b"\n")
        yield info, data, trials
        if info["name"] == "vn.overlap":
            # Keep the real corruption controls near the front.
            yield add(next(new))
            yield add(next(new))
            yield add(next(new))
    manifest["retained_results"] = retained_hash.hexdigest()
    for args in new:
        yield add(args)


def extra_inputs(lib, folder):
    for c in extra_cases(folder):
        for prefix, data in (("raw.", c.stream), ("apple.", ref_encode(lib, c.plain))):
            result = evaluate(data)
            agree(c.name, result, c.plain)
            from oracle.run_diff import validate_stream

            frames = validate_stream(lib, data, c.plain)
            trials = [Trial("frames", FRAMES, stdout=b"".join(f.line() for f in frames))]
            trials.extend(operations(result))
            yield dict(name=prefix + c.name, input=digest(data), trials=fingerprint(trials)), data, trials


def blank():
    return dict(
        phase="3",
        seed=SEED,
        source=MANIFEST["source"],
        rattle=RATTLE_COMMIT,
        library=MANIFEST["library_sha256"],
        generator=digest((HERE / "fse_cases.py").read_bytes()),
        cap=TRACE_LIMIT,
        migration={},
        cases={},
        trace_limit=0,
    )


def draft(path, timeout=10):
    """Offline maintainer tool. No candidate access. Writes a NEW file outside the repo."""
    if path.resolve().is_relative_to(HERE.parent):
        raise ValueError("review the draft outside the checkout")
    manifest = blank()
    from oracle.run_diff import sparse_trace

    expected = hashlib.sha256()
    for info, _, trials in suites(load_lib(), timeout, manifest):
        for trial in trials:
            expected.update(encode(report_row(info["name"], trial)) + b"\n")
    expected.update(encode(sparse_trace()) + b"\n")
    manifest["executed"] = expected.hexdigest()
    with path.open("x") as file:
        for key, value in manifest.items():
            if key != "cases":
                file.write(json.dumps([key, value], sort_keys=True) + "\n")
        for row in manifest["cases"].values():
            file.write(json.dumps(["case", row], sort_keys=True) + "\n")


def load_pins():
    frozen = {"cases": {}}
    with PINS.open() as file:
        for line in file:
            key, value = json.loads(line)
            group = frozen
            if key == "case":
                group = frozen["cases"]
                key = value["name"]
            if key in group:
                raise ValueError("duplicate fixture pin " + key)
            group[key] = value
    return frozen


def verify_pins(actual, pins):
    if list(actual["cases"]) != list(pins["cases"]):
        raise ValueError("missing, reordered or additional Phase 3 cases")
    if encode(actual) != encode(pins):
        for key in pins:
            if encode(pins[key]) != encode(actual.get(key)):
                raise ValueError("Phase 3 changed evidence: " + key)
        raise ValueError("unexpected Phase 3 evidence")


def report_row(name, t):
    row = dict(
        trial=name + "/" + t.label,
        expected_exit=t.code,
        expected_error=t.err.decode().strip(),
        budget=t.budget,
    )
    if t.trace:
        row.update(lines=t.trace.lines, size=t.trace.size, sha256=t.trace.sha256)
    return row


def charge(completed, info):
    if not completed or fingerprint(completed) != info["trials"]:
        raise ValueError(info["name"] + ": missing or altered invocation")


def run(binary, args, report):
    lib = load_lib()
    pins, evidence = load_pins(), blank()
    for key in ("phase", "seed", "generator", "library", "source", "rattle", "cap", "trace_limit"):
        if evidence[key] != pins[key]:
            raise ValueError("Phase 3 preflight: " + key)
    with binary.open("rb") as file:
        identity = hashlib.file_digest(file, "sha256").hexdigest()
    counts = Counter(
        passes=0,
        decoded=0,
        unsupported=0,
        unexpected_unsupported=0,
        crashes=0,
        timeouts=0,
        mismatches=0,
        fallbacks=0,
        trace_limit=0,
        streamed_large=0,
        extra=0,
    )
    errors, tags, outcomes = Counter(), Counter(), Counter()
    runs = hashlib.sha256()

    def log(row, display=False):
        line = json.dumps(row, sort_keys=True)
        if report:
            print(line, file=report)
        if display:
            print(line, flush=True)

    def git(*cmd):
        return subprocess.check_output(["git", *cmd], cwd=HERE, text=True).strip()

    log(
        dict(
            phase="3",
            candidate=identity,
            revision=git("rev-parse", "HEAD"),
            dirty=bool(git("status", "--porcelain")),
            library=pins["library"],
            seed=pins["seed"],
            manifest=digest(PINS.read_bytes()),
            timeout=args.timeout,
        ),
        True,
    )

    def exercise(info, data, trials, extra=False):
        name = info["name"]
        completed = []
        log(info)
        if "apple" in info:
            outcomes[info["apple"]] += 1
        for t in trials:
            row = report_row(name, t)
            try:
                run_trial(binary, data, t, args.timeout)
            except Mismatch as error:
                log(dict(row, failure=str(error)), True)
                raise
            if t.trace and storage_class(t.trace) == "trace_limit":
                # No trace is skipped. The streaming path has just compared every batch.
                counts["streamed_large"] += 1
            counts["passes"] += 1
            completed.append(t)
            if extra:
                counts["extra"] += 1
            if t.code >= 10:
                errors[t.err.split()[1].decode()] += 1
            if t.label in ("decode", "decode.budget.1") and t.code == 0:
                counts["decoded"] += 1
                tags.update(f.tag for f in inspect(data)[0] if f.raw)
            runs.update(encode(row) + b"\n")
            log(dict(row, matched=True))
        charge(completed, info)

    try:
        for info, data, trials in suites(lib, args.timeout, evidence):
            name = info["name"]
            if name in evidence["cases"] and encode(info) != encode(pins["cases"].get(name)):
                raise ValueError(f"{name}: input, model, Apple or trial pin changed")
            exercise(info, data, trials)
        if set(tags) != {"bvx-", "bvxn", "bvx1", "bvx2"} or counts["streamed_large"] < 3:
            raise ValueError("required family or large trace missing")
        if set(errors) != {name for name, code in EXITS.items() if code != 10}:
            raise ValueError(f"reason coverage changed: {sorted(set(EXITS)-set(errors))}")
        from oracle.run_diff import sparse_trace

        row = sparse_trace()
        try:
            default_limit(binary, args.timeout, lib=lib)
        except Mismatch as error:
            log(dict(row, failure=str(error)), True)
            raise
        log(dict(row, matched=True))
        counts["passes"] += 1
        errors["limit"] += 1
        runs.update(encode(row) + b"\n")
        evidence["executed"] = runs.hexdigest()
        verify_pins(evidence, pins)
        if args.extra_corpus:
            for info, data, trials in extra_inputs(lib, args.extra_corpus):
                exercise(info, data, trials, extra=True)
    except Mismatch as error:
        counts["mismatches"] += 1
        bucket = {
            "unexpected-unsupported": "unexpected_unsupported",
            "fallback": "fallbacks",
            "crash": "crashes",
            "timeout": "timeouts",
        }.get(error.kind)
        if bucket:
            counts[bucket] += 1
    with binary.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != identity:
            raise ValueError("candidate changed during run")
    log(
        dict(
            summary=dict(counts),
            reasons=dict(errors),
            decoded_blocks=dict(tags),
            apple=dict(outcomes),
            executed=runs.hexdigest(),
        ),
        True,
    )
    return int(bool(counts["mismatches"]))
