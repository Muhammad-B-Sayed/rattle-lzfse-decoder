"""Certify the bounded validity adapter against every frozen Phase 3 invocation."""

import hashlib
from collections import Counter

from oracle import phase3
from oracle.apple import digest, load_lib
from oracle.framing import LIMIT, inspect
from oracle.fse_model import EXITS, evaluate
from oracle.run_diff import sparse_trace

CAP = 1 << 32
MANIFEST = "6ee13a57ebe90393fa52b1f6aa0db282bdc8aecb8ed1bfd1248931a81c32cc51"
# Number of data frames, declared output size, number of capped decode calls.
LARGE = {
    "one": (1, 1, 1),
    "constant": (1, 4, 2),
    "batches": (5, 20, 2),
    "batches-ok": (5, 19, 2),
    "paired.1.96.2.80": (3, 14, 2),
    "pair.vn.v2": (2, 7, 2),
}


def certify(name, data, trial):
    if name not in LARGE or trial.budget != 2**64 - 1:
        raise ValueError("uncertified budget")
    frames, issue = inspect(data)
    if issue or (len(frames) - 1, sum(f.raw for f in frames)) != LARGE[name][:2]:
        raise ValueError("large stream changed")
    full = evaluate(data, trial.budget)
    capped = evaluate(data, CAP)
    if capped.error and capped.error[0] == "limit":
        raise ValueError("limit at cap")
    if full != capped:
        raise ValueError("changed answer")
    error = ("raw_count", 952) if name == "batches" else None
    if full.error != error:
        raise ValueError("wrong large stream result")
    code, err = (EXITS[error[0]], ("ERR %s %d\n" % error).encode()) if error else (0, b"")
    if (trial.code, trial.err, trial.output) != (code, err, full.output):
        raise ValueError("changed scored result")


def destination(trial):
    if trial.args[:1] != ("decode",) or trial.layout == "missing":
        return None
    # Several forced write errors have no scored budget. They still
    # invoke the decoder with the default before attempting the write.
    if trial.budget is None:
        if len(trial.args) != 3 or trial.code != 3:
            raise ValueError("unknown implicit budget")
        return LIMIT
    return min(CAP, trial.budget)


def preflight(timeout=40):
    if digest(phase3.PINS.read_bytes()) != MANIFEST:
        raise ValueError("wrong Phase 3 manifest")
    evidence = phase3.blank()
    executed, capacities = hashlib.sha256(), hashlib.sha256()
    large, direct = [], Counter()
    count = undefined = 0

    def add(row, stream, capacity):
        executed.update(phase3.encode(row) + b"\n")
        capacities.update(phase3.encode([row["trial"], stream, row["budget"], capacity]) + b"\n")

    for info, data, trials in phase3.suites(load_lib(), timeout, evidence):
        name = info["name"]
        if info["input"] != digest(data):
            raise ValueError("stream hash " + name)
        phase3.charge(trials, info)
        for t in trials:
            row = phase3.report_row(name, t)
            decode = t.args[:1] == ("decode",)
            capacity = destination(t)
            add(row, info["input"], capacity)
            count += 1
            if row["trial"] == "vn.undefined/budget.4294967295":
                if capacity != CAP - 1 or t.err != b"ERR undefined 12\n" or t.code != 18:
                    raise ValueError("lost the 32-bit boundary case")
                undefined += 1
            if t.budget is None or t.budget <= CAP:
                continue
            if decode:
                certify(name, data, t)
                direct[name] += 1
            elif not t.args or t.args[0] not in ("lzvn-ops", *phase3.TRACE_MODES):
                raise ValueError("unrecognized large-budget mode")
            large.append(dict(row, input=info["input"], capacity=capacity, mode=t.args[0]))
    sparse = sparse_trace()
    add(sparse, sparse["input"], sparse["budget"])
    evidence["executed"] = executed.hexdigest()
    phase3.verify_pins(evidence, phase3.load_pins())
    if count + 1 != 10512 or undefined != 1 or len(large) != 27 or direct != {
        name: counts[2] for name, counts in LARGE.items()
    }:
        raise ValueError("incomplete capacity checks")
    return dict(manifest=MANIFEST, trials=count + 1, executed=evidence["executed"],
                capacities=capacities.hexdigest(), direct=dict(direct), large=large)


if __name__ == "__main__":
    print(phase3.encode(preflight()).decode())
