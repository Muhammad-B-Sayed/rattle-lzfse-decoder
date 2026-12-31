"""Bind the complete development selection to the program IDs in a later run.

The caller verifies measurements, machine state and the locked file split.
Never infer membership from the programs present in a results directory.
"""

from hashlib import sha256
import json
import re

from bench.native.panel import ENGINES, FIELD, RATTLE, engine
from bench.statistics.score import score


def _hash(value):
    if not isinstance(value, str) or not re.fullmatch("[a-f0-9]{64}", value):
        raise ValueError("invalid digest")
    return value


def _validate(chosen):
    if set(chosen) != ENGINES.keys() | {"rattle"}:
        raise ValueError("wrong selected engines")
    for family, row in chosen.items():
        if engine(row["key"]) != family:
            raise ValueError(f"wrong decoder for {family}")
        _hash(row["binary"])
    if len({row["binary"] for row in chosen.values()}) != len(chosen):
        raise ValueError("repeated engine binary")


def selection(run, report, recheck, pool, final):
    """Use the result of replaying the 30 development passes and a fresh untimed check."""
    if (report["stage"] != "development" or not report["calibration"]["passed"]
            or set(report["files"]) != set(run["families"]) or len(report["files"]) != 33):
        raise ValueError("need a complete development run")
    keys = RATTLE | FIELD
    if set(run["programs"]) != keys or set(report["builds"]) != keys:
        raise ValueError("incomplete development panel")
    if (len(pool) != 55 or not set(run["families"]) <= set(pool)
            or len(final) != 11 or len(set(final)) != 11
            or not set(final) <= set(pool) - set(run["families"])
            or recheck["mode"] != "untimed" or recheck["raw"] != run["raw"]
            or recheck["encoded"] != run["encoded"]):
        raise ValueError("different qualification pool")
    selected = {}
    for family, key in report["chosen"].items():
        if key not in keys or key not in recheck["programs"]:
            raise ValueError(f"{family}: unknown or unchecked build")
        check = recheck["programs"][key]
        binary = run["programs"][key]
        if (check["binary"] != binary or check["errors"] or sorted(check["passed"]) != sorted(pool)):
            raise ValueError(f"{key}: missing or different recheck")
        selected[family] = dict(key=key, binary=binary)
    _validate(selected)
    return dict(programs=selected, final=sorted(final), split=_hash(run["split"]), raw=_hash(run["raw"]),
                encoded=_hash(run["encoded"]), development=_hash(report["run_sha256"]))


def lock_development(root, packets, recheck):
    """Recompute the winners from the exact integer products, before integration."""
    from bench.development import SPLIT, load, locked_inputs
    from bench.requests import digest
    from bench.sources.partition import BASE
    from bench.statistics.development import analyze

    before = digest(root / "run.json")
    run = load(root / "run.json")
    report = analyze(root, packets, selection=True)
    if before != report["run_sha256"] or digest(root / "run.json") != before:
        raise ValueError("development record changed")
    _, files, _, _, _ = locked_inputs()
    split = (BASE / "partition.json").read_bytes()
    if sha256(split).hexdigest() != SPLIT:
        raise ValueError("changed partition")
    return selection(run, report, load(recheck), files, json.loads(split)["splits"]["final"])


def fingerprint(lock):
    """Record this digest independently before collecting observations."""
    return sha256(json.dumps(lock, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def score_locked(lock, expected, files, samples):
    """Each observation identifies the actual configuration and executable digest."""
    if fingerprint(lock) != _hash(expected):
        raise ValueError("changed field lock")
    for name in ("split", "raw", "encoded", "development"):
        _hash(lock[name])
    if sorted(files) != lock["final"]:
        raise ValueError("changed final families")
    selected = lock["programs"]
    _validate(selected)
    by_key = {row["key"]: (family, row["binary"]) for family, row in selected.items()}

    def observations():
        for index, family, key, binary, calls, duration in samples:
            if key not in by_key or binary != by_key[key][1]:
                raise ValueError("unselected or changed executable")
            yield index, family, by_key[key][0], calls, duration

    return score(files, tuple(sorted(ENGINES)), observations())
