"""Collect development-only calibration and paired measurements under the bench gate."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import random
import sys
import tempfile

from bench.calibration import decide
from bench.measure import Machine
from bench.native.panel import EXTENDED, FIELD, NATIVE, RATTLE, native_set, panel_args
from bench.requests import Mode, digest, packet
from bench.sources.partition import BASE, assign, parse_seed
from bench.sources.verify import locked_json

SPLIT = "01f44c94caaab3cec3b829800818aaacce84c463d9837b4c0299e2da38eb3cb9"
STAGES = {"blank": 100, "calibration": 30, "development": 30}


def load(path):
    return json.loads(path.read_bytes())


def locked_inputs():
    raw, raw_hash = locked_json(BASE / "manifest.json")
    encoded, compressed_hash = locked_json(BASE / "encoded.json")
    seed = parse_seed((BASE / "partition.seed").read_bytes())
    splits = assign(raw["inputs"], encoded["files"], seed)
    if (digest(BASE / "partition.json") != SPLIT
            or load(BASE / "partition.json") != dict(manifest_sha256=raw_hash, seed=seed.hex(),
                                                    encoded_sha256=compressed_hash, splits=splits)):
        raise ValueError("wrong split")
    files = {item["family"]: item["output"]["path"] for item in raw["inputs"]}
    return splits["development"], files, encoded["files"], raw_hash, compressed_hash


def programs(args, files, raw_hash, compressed_hash):
    report = load(args.qualified)
    if (report["mode"], report["raw"], report["encoded"]) != ("untimed", raw_hash, compressed_hash):
        raise ValueError("wrong qualification pool")
    rt = load(args.rattle_audit)["programs"]
    native = load(args.native_audit)
    expected = native_set(args)
    if (set(rt) != {f"//probe/timing:{k}" for k in RATTLE} or set(native) != expected
            or set(report["programs"]) != RATTLE | expected):
        raise ValueError("incomplete audit or qualification")
    result = {}
    for name, row in sorted(report["programs"].items()):
        if row["errors"] or sorted(row["passed"]) != sorted(files):
            raise ValueError(f"incomplete success for {name}")
        if name in RATTLE:
            exe = Path("bazel-bin/probe/timing") / name
            audit = rt[f"//probe/timing:{name}"]
            if not audit["blank_loop"] or digest(f"{exe}.verdict") != row["binary"]:
                raise ValueError(f"unproved or unaudited {name}")
        else:
            exe = args.native / name
            audit = native[name]
            if set(audit["loops"]) != {"real", "blank"}:
                raise ValueError(f"missing loops for {name}")
        if digest(exe) != row["binary"] or audit["binary"] != row["binary"]:
            raise ValueError(f"wrong executable {name}")
        result[name] = (exe.resolve(), row["binary"])
    return result


def plan(stage, index, seed, families, keys):
    rng = random.Random(bytes.fromhex(seed))
    names = sorted(keys)
    if stage == "blank":
        files = [families[index % len(families)]]
        modes = [Mode.CLOCK_PAIR, Mode.BLANK]
    elif stage in ("calibration", "development"):
        files = list(families)
        modes = [Mode.WARM]
    else:
        raise ValueError("unsupported stage")
    rng.shuffle(files)
    for family in files:
        rng.shuffle(modes)
        for mode in modes:
            order = names.copy()
            rng.shuffle(order)
            yield family, mode, order


def emit(stream, row):
    print(json.dumps(row, sort_keys=True, separators=(",", ":")), file=stream, flush=True)


def check_pass(path):
    if path.with_suffix(".sha256").read_text() != digest(path) + "\n":
        raise ValueError("changed measurement file")


def run_pass(args, machine, drivers, families, files, records, folder, count, stage, index, tmp):
    final = folder / f"{stage}-{index:03}.jsonl"
    partial = final.with_suffix(".partial")
    if partial.exists():
        raise RuntimeError(f"incomplete observation in {partial.name}, stop for review")
    if final.exists():
        check_pass(final)
        return
    if final.with_suffix(".sha256").exists():
        raise RuntimeError("missing pass with a recorded digest")
    with partial.open("x") as out:
        state = machine.snapshot()
        seed = os.urandom(32).hex()
        schedule = list(plan(stage, index, seed, families, drivers))
        emit(out, dict(stage=stage, index=index, count=count, seed=seed, state=state,
                       order=[[f, m.name, keys] for f, m, keys in schedule]))
        for family, mode, keys in schedule:
            raw = (args.raw / files[family]).read_bytes()
            source = (args.packets / (family + ".lzfse")).read_bytes()
            row = records[family]
            if (sha256(raw).hexdigest() != row["raw_sha256"]
                    or sha256(source).hexdigest() != row["sha256"]):
                raise ValueError("input digest changed")
            blob = packet(source, raw, count, mode=mode)
            request_digest = sha256(blob).hexdigest()
            tmp.write_bytes(blob)
            if digest(tmp) != request_digest:
                raise ValueError("request write failed")
            for key in keys:
                sample = machine.run(*drivers[key], tmp, blob, request_digest)
                emit(out, dict(key=key, family=family, mode=mode.name, **sample))
        os.fsync(out.fileno())
    with final.with_suffix(".sha256").open("x") as out:
        print(digest(partial), file=out)
    partial.rename(final)
    if stage != "blank" or index % 10 == 9:
        print(f"{count} calls, {stage} pass {index+1} complete", flush=True)


def replay(folder, stage, n, count, families, keys):
    for i in range(n):
        path = folder / f"{stage}-{i:03}.jsonl"
        check_pass(path)
        with path.open() as src:
            meta = json.loads(next(src))
            expected = list(plan(stage, i, meta["seed"], families, keys))
            if ((meta["stage"], meta["index"], meta["count"]) != (stage, i, count)
                    or meta["order"] != [[f, m.name, order] for f, m, order in expected]):
                raise ValueError("schedule changed")
            for family, mode, order in expected:
                for key in order:
                    row = json.loads(next(src))
                    if (row["mode"], row["key"], row["family"]) != (mode.name, key, family):
                        raise ValueError("wrong order")
                    if type(row["ns"]) is not int or row["ns"] <= 0:
                        raise ValueError("invalid duration")
                    yield mode.name, key, family, row["ns"]
            if src.read():
                raise ValueError("extra observations")


def pin(path, contents):
    encoded = json.dumps(contents, sort_keys=True, indent=2) + "\n"
    if path.exists():
        if path.read_text() != encoded:
            raise ValueError(f"different run parameters or results for {path.name}")
    else:
        with path.open("x") as stream:
            stream.write(encoded)


def pass_count(stage, stop_after, through):
    """A planned pause can only happen after a complete paired pass."""
    count = STAGES[stage]
    if stop_after != stage or through is None:
        return count
    if type(through) is not int or not 1 <= through <= count:
        raise ValueError(f"expected 1 to {count} passes for {stage}")
    return through


def collect(args):
    pass_count(args.stop_after, args.stop_after, args.through_pass)
    machine = Machine(args.cpu, args.host)
    families, files, records, raw_hash, compressed_hash = locked_inputs()
    drivers = programs(args, files, raw_hash, compressed_hash)
    args.out.mkdir(exist_ok=True)
    code = {str(p): digest(p) for p in [*Path("bench").glob("*.py"),
                                       Path("bench/native/panel.py"),
                                       Path("bench/statistics/development.py")]}
    pin(args.out / "run.json", dict(machine=machine.identity(), raw=raw_hash, encoded=compressed_hash,
                                   split=SPLIT, python=sys.version, controller=code, families=families,
                                   programs={k: v[1] for k, v in drivers.items()},
                                   receipts=[digest(p) for p in
                                             (args.qualified, args.rattle_audit, args.native_audit)]))
    with tempfile.TemporaryDirectory(dir="/dev/shm") as temp:
        request = Path(temp) / "request"
        count = 1
        while (count + 1) * (2 * max(r["raw_bytes"] for r in records.values()) + 255) <= 128 << 20:
            folder = args.out / str(count)
            folder.mkdir(exist_ok=True)
            rows = []
            for stage, n in STAGES.items():
                stop = pass_count(stage, args.stop_after, args.through_pass)
                for index in range(stop):
                    run_pass(args, machine, drivers, families, files, records, folder,
                             count, stage, index, request)
                if stop < n:
                    print(f"Paused {stage} after pass {stop} of {n}. No score.", flush=True)
                    return
                rows.extend(replay(folder, stage, n, count, families, drivers))
                if stage == "calibration":
                    decision = decide(rows, drivers, families)
                    pin(folder / "calibration.json", decision)
                    print("Calibration", decision["passed"], flush=True)
                    if not decision["passed"]:
                        break
                if args.stop_after == stage:
                    return
            else:
                return
            count *= 2
    raise RuntimeError("no passing count within the output cap")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("raw", "packets", "native", "qualified", "rattle-audit", "native-audit", "host", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--cpu", type=int, required=True)
    panel_args(parser)
    parser.add_argument("--stop-after", choices=STAGES, required=True)
    parser.add_argument("--through-pass", type=int, help="absolute last complete pass in the stop stage")
    collect(parser.parse_args())
