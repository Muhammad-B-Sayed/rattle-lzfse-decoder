"""Supplement the original field on development files only. No release selection."""

import argparse
import contextlib
import json
import os
import tempfile
from hashlib import sha256
from math import prod
from pathlib import Path
from statistics import geometric_mean
from types import SimpleNamespace

from bench.calibration import decide
from bench.development import (
    STAGES,
    load,
    locked_inputs,
    pin,
    programs,
    replay,
    run_pass,
)
from bench.measure import Machine
from bench.native.panel import FIELD, RATTLE, engine
from bench.qualify import qualify
from bench.requests import Mode, digest, packet, validate
from bench.secondary.audit import audit
from bench.secondary.history import check_history
from bench.smoke import check
from bench.statistics.development import describe, profile

ADDITIONS = {
    "apfs3-go": "go-apfs",
    "hfsplus-go": "go-hfsplus",
    "apfs-go": "go-apfs",
    "bytes-swift": "BytesCompression",
    "ruvm-rustc": "ruvm",
}
for group in (
    "graphyx",
    "prax",
    "xxfclib",
    "bitten",
    "scion",
    "cloke",
    "refract",
    "gaster",
    "cgo",
    "ote",
):
    for compiler in ("gcc", "clang"):
        ADDITIONS[f"{group}-{compiler}"] = group
        if group == "cgo":
            ADDITIONS[f"{group}-status-{compiler}"] = group


def registration(original, folders, files, raw, encoded):
    """Account for each proposed build, including fails. Never silently replace a duplicate."""
    status = {}
    new = {}
    for folder in folders:
        checkfile = folder / "qualified.json"
        report = load(checkfile)
        if (report["raw"], report["encoded"], report["mode"]) != (raw, encoded, "untimed"):
            raise ValueError("different qualification pool")
        for key, row in report["programs"].items():
            if key not in ADDITIONS or key in status or key in original:
                raise ValueError("unknown or duplicate candidate")
            path = (folder / key).resolve(strict=True)
            h = digest(path)
            if h != row["binary"] or sorted(row["passed"] + list(row["errors"])) != sorted(files):
                raise ValueError("missing trials or changed binary")
            status[key] = {
                "binary": h,
                "qualification": digest(checkfile),
                "failed": row["errors"],
                "passed": len(row["passed"]),
                "engine": ADDITIONS[key],
            }
            # Refract requires readable data beyond the supplied source. Keep the
            # padded-source result separate until the interface has been reviewed.
            if key.startswith("refract-"):
                status[key]["excluded"] = "input padding required"
            elif not row["errors"]:
                new[key] = (path, h)
    if not new:
        raise ValueError("no additional eligible programs")
    return status, new


def inventory(args):
    families, files, records, a, b = locked_inputs()
    field = args.field
    old = load(field / "run.json")
    receipts = field / "receipts"
    original = SimpleNamespace(
        field=True,
        extended=False,
        native=args.native,
        qualified=receipts / "qualified.json",
        rattle_audit=receipts / "rattle.json",
        native_audit=receipts / "native-actions.json",
    )
    drivers = programs(original, files, a, b)
    if (
        {k: h for k, (_, h) in drivers.items()} != old["programs"]
        or old["families"] != families
        or [digest(x) for x in (original.qualified, original.rattle_audit, original.native_audit)]
        != old["receipts"]
        or any(digest(p) != h for p, h in old["controller"].items())
    ):
        raise ValueError("primary program, controller or audit mismatch")
    status, new = registration(drivers, args.add, files, a, b)
    drivers.update(new)
    groups = {k: engine(k) if k in FIELD | RATTLE else ADDITIONS[k] for k in drivers}
    metadata = {
        "scope": "expanded development only",
        "development": digest(field / "run.json"),
        "machine": old["machine"],
        "families": families,
        "groups": groups,
        "screen": status,
        "programs": {k: h for k, (_, h) in drivers.items()},
        "controller": {
            p.name: digest(p)
            for p in (
                Path(__file__),
                Path(__file__).with_name("audit.py"),
                Path(__file__).with_name("history.py"),
            )
        },
    }
    return families, files, records, drivers, metadata


def verify(args, drivers, filename):
    with tempfile.TemporaryDirectory(dir="/dev/shm") as temp:
        result = qualify(
            args.raw,
            args.packets,
            Path(temp) / "request",
            {k: (p, h, None) for k, (p, h) in drivers.items()},
        )
    pin(args.out / filename, result)
    for k, (path, h) in drivers.items():
        row = result["programs"][k]
        if row["errors"] or len(row["passed"]) != 55 or digest(path) != h:
            raise ValueError(f"failed qualification for {k}")


def prepare(args, drivers, meta):
    args.out.mkdir()
    pin(args.out / "inventory.json", meta)
    loops = {}
    for key, (path, _) in drivers.items():
        if key in ADDITIONS:
            try:
                loops[key] = audit(key, path)
            except (ValueError, IndexError) as error:
                loops[key] = {"error": str(error)}
                print("inspect", key, error, flush=True)
    pin(args.out / "loops.json", loops)
    verify(args, drivers, "qualified.json")
    check_history(args.out, drivers)
    extras = {k: (p, h, None) for k, (p, h) in drivers.items() if k in ADDITIONS}
    with (
        tempfile.TemporaryDirectory(dir="/dev/shm") as temp,
        (args.out / "formats.json").open("x") as out,
        contextlib.redirect_stdout(out),
    ):
        try:
            check(Path(temp) / "request", extras)
        except SystemExit as e:
            if e.code != 1:
                raise
    smoke = load(args.out / "formats.json")
    if set(smoke["programs"]) != set(extras) or any(
        name == "validator" for _, name, _ in smoke["failures"]
    ):
        raise ValueError("failed validation control")
    for k, error, _ in smoke["failures"]:
        print("secondary case failed", k, error)
    if any("error" in item for item in loops.values()):
        raise ValueError("check the timing loops before drawing conclusions")
    pin(
        args.out / "ready.json",
        {
            name: digest(args.out / name)
            for name in (
                "inventory.json",
                "qualified.json",
                "formats.json",
                "cross-block.json",
                "loops.json",
            )
        },
    )
    print("Ready", len(drivers), "builds", len(set(meta["groups"].values())), "engines")


def resolved(root, meta):
    if load(root / "inventory.json") != meta or load(root / "ready.json") != {
        name: digest(root / name)
        for name in (
            "inventory.json",
            "qualified.json",
            "formats.json",
            "cross-block.json",
            "loops.json",
        )
    }:
        raise ValueError("different field, qualification or controls")


def collect(args, families, files, records, drivers, meta):
    resolved(args.out, meta)
    if args.through is None or not 1 <= args.through <= STAGES[args.phase]:
        raise ValueError("state a stopping point")
    machine = Machine(6, args.native / "host")
    if json.loads(json.dumps(machine.identity())) != meta["machine"]:
        raise ValueError("changed host")
    with tempfile.TemporaryDirectory(dir="/dev/shm") as temp:
        count = 1
        while (count + 1) * (2 * max(r["raw_bytes"] for r in records.values()) + 255) <= 128 << 20:
            folder = args.out / str(count)
            folder.mkdir(exist_ok=True)
            if any(folder.glob("*.partial")):
                raise ValueError("incomplete pass")
            rows = []
            for stage, n in STAGES.items():
                stop = args.through if stage == args.phase else n
                for i in range(stop):
                    run_pass(
                        args,
                        machine,
                        drivers,
                        families,
                        files,
                        records,
                        folder,
                        count,
                        stage,
                        i,
                        Path(temp) / "request",
                    )
                if stop < n:
                    return
                rows.extend(replay(folder, stage, n, count, families, drivers))
                if stage == "calibration":
                    decision = decide(rows, drivers, families)
                    pin(folder / "calibration.json", decision)
                    print("Calibration", decision["passed"], flush=True)
                    if not decision["passed"]:
                        break
                if stage == args.phase:
                    return
            count *= 2
    raise ValueError("could not calibrate within memory limit")


def validate_rows(args, folder, count, families, files, records):
    requests = {}
    for family in families:
        source = (args.packets / (family + ".lzfse")).read_bytes()
        raw = (args.raw / files[family]).read_bytes()
        if (
            sha256(raw).hexdigest() != records[family]["raw_sha256"]
            or sha256(source).hexdigest() != records[family]["sha256"]
        ):
            raise ValueError("different input")
        for mode in [Mode.BLANK, Mode.CLOCK_PAIR, Mode.WARM]:
            blob = packet(source, raw, count, mode=mode)
            requests[family, mode.name] = sha256(blob).hexdigest(), blob[:24]
    seen = set()
    for stage, n in STAGES.items():
        for i in range(n):
            with (folder / f"{stage}-{i:03}.jsonl").open() as stream:
                seed = json.loads(next(stream))["seed"]
                if seed in seen:
                    raise ValueError("reused seed")
                seen.add(seed)
                for line in stream:
                    row = json.loads(line)
                    h, header = requests[row["family"], row["mode"]]
                    if (
                        row["request"] != h
                        or row["migrations"]
                        or validate((row["reply"] + "\n").encode(), header) != row["ns"]
                    ):
                        raise ValueError("wrong timing or output record")


def report(args, families, files, records, drivers, meta):
    resolved(args.out, meta)
    keys = sorted(drivers)
    groups = meta["groups"]
    count = 1
    while True:
        folder = args.out / str(count)
        if any(folder.glob("*.partial")):
            raise ValueError("incomplete run")
        blanks = list(replay(folder, "blank", 100, count, families, keys))
        calibration = list(replay(folder, "calibration", 30, count, families, keys))
        decision = decide(blanks + calibration, keys, families)
        if decision != load(folder / "calibration.json"):
            raise ValueError("different calibration result")
        if decision["passed"]:
            break
        count *= 2
    validate_rows(args, folder, count, families, files, records)
    rows = list(replay(folder, "development", 30, count, families, keys))
    result = describe(rows, keys, profile(args.packets, families, records), count, False)
    cells = {k: {f: [] for f in families} for k in keys}
    for _, key, f, ns in rows:
        cells[key][f].append(ns)
    totals = {k: prod(v for times in driver.values() for v in times) for k, driver in cells.items()}
    chosen = {
        g: min((k for k in keys if groups[k] == g), key=lambda k: (totals[k], k))
        for g in sorted(set(groups.values()))
    }
    verify(args, {k: drivers[k] for k in chosen.values()}, "rechecked.json")
    r = chosen["rattle"]
    ratios = {}
    for k in keys:
        if groups[k] == "rattle":
            continue
        per_file = {f: [v / u for v, u in zip(cells[k][f], cells[r][f], strict=True)] for f in families}
        passes = [geometric_mean(col) for col in zip(*per_file.values(), strict=True)]
        ratios[k] = {
            "passes": passes,
            "ratio": geometric_mean(passes),
            "files": {f: geometric_mean(col) for f, col in per_file.items()},
            "losses": [f for f in families if prod(cells[k][f]) < prod(cells[r][f])],
        }
    joint = [min(record["passes"][i] for record in ratios.values()) for i in range(30)]
    result.update(
        scope=meta["scope"],
        chosen=chosen,
        comparisons=ratios,
        worst=min(joint),
        observations=len(rows),
        joint_wins=sum(x > 1 for x in joint),
        qualification=digest(args.out / "ready.json"),
    )
    pin(args.out / "summary.json", result)
    for k in sorted(chosen.values(), key=totals.get):
        print(k, round(1 / result["builds"][k]["geometric_ns_per_byte"], 5))
    print("Worst pass versus all builds", min(joint))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=["prepare", "report", *STAGES])
    for arg in ("field", "raw", "packets", "native", "out"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("add", type=Path, nargs="+")
    parser.add_argument("--through", type=int)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the host gate")
    data = inventory(args)
    if args.phase == "prepare":
        prepare(args, data[3], data[4])
    elif args.phase == "report":
        report(args, *data)
    else:
        collect(args, *data)


if __name__ == "__main__":
    main()
