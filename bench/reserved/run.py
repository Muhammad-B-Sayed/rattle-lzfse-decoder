"""Collect once and replay the reviewed integration and final comparisons."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from math import prod
import os
from pathlib import Path
from statistics import geometric_mean
import sys
import tempfile

from bench.development import SPLIT, emit, load, locked_inputs, pin
from bench.measure import Machine
from bench.remaining.export import aggregate
from bench.remaining.roster import Observation, check_roster, score_review_copy
from bench.requests import Mode, digest
from bench.reserved import clock
from bench.reserved.prepare import (
    ADMISSION, CALLS, PASSES, PROOF, RECHECK, REPLAY,
    controller, dependencies, loaded, request,
)
from bench.secondary.panel import completed, schedule
from bench.secondary.report import read_batch, sensitivity
from bench.sources.partition import BASE
from bench.statistics.field import fingerprint
from bench.statistics.score import GRID, N


def approved(root, expected):
    """The operator retains the approval digest separately after reading both reviews."""
    receipt = root / "approval.json"
    if digest(receipt) != expected:
        raise ValueError("different approval")
    plan = load(root / "proposal.json")
    reviews = {}
    for label in ("implementation", "measurement"):
        path = root / (label + ".md")
        if not path.read_text().strip():
            raise ValueError("empty review")
        reviews[label] = digest(path)
    if len(set(reviews.values())) != 2 or load(receipt) != {
        "decision": "approved", "proposal": fingerprint(plan), **reviews
    }:
        raise ValueError("need separate reviews of this proposal")
    return plan


def check_plan(plan, development, raw, encoded):
    inv = plan["inventory"]
    check_roster(inv)
    selected = plan["chosen"]
    split = load(BASE / "partition.json")["splits"]
    if (
        (plan["proof"], plan["admission"], plan["replay"], plan["recheck"])
        != (PROOF, ADMISSION, REPLAY, RECHECK)
        or (plan["raw"], plan["encoded"], plan["split"]) != (raw, encoded, SPLIT)
        or inv["families"] != development
        or plan["integration"] != split["integration"]
        or plan["files"] != dict.fromkeys(split["final"], CALLS)
        or plan["passes"] != PASSES or plan["thresholds"] != list(GRID)
        or selected.keys() != set(inv["groups"].values())
        or any(inv["groups"][key] != family for family, key in selected.items())
        or plan["program_paths"].keys() != set(selected.values())
        or plan["libraries"].keys() != set(selected.values())
        or plan["controller"] != controller() or plan["python"] != sys.version
    ):
        raise ValueError("different programs, inputs or protocol")


def check_selection(plan, folder):
    report = folder / "crosscheck.json"
    if (digest(report) != REPLAY or load(report)["chosen"] != plan["chosen"]
            or digest(folder / "ready.json") != ADMISSION
            or digest(folder / "inventory.json") != load(report)["inventory"]
            or load(folder / "inventory.json") != plan["inventory"]
            or digest(folder / "rechecked.json") != RECHECK):
        raise ValueError("different selection or admission evidence")


class Field:
    def __init__(self, base, plan):
        if clock.isolate() != plan["clock_policy"]:
            raise ValueError("different clock policy")
        development, self.paths, self.info, raw, encoded = locked_inputs()
        check_plan(plan, development, raw, encoded)
        check_selection(plan, base / "remaining/all")
        self.plan = plan
        self.base = base
        self.host = base / "full-native-1/host"
        self.drivers = {
            k: (Path(p), plan["inventory"]["programs"][k])
            for k, p in plan["program_paths"].items()
        }
        self.verify()
        probe = request(base, self.paths, self.info, development[0], Mode.VERIFY)
        if loaded(self.drivers, probe) != plan["libraries"]:
            raise ValueError("different runtime libraries")

    def verify(self):
        meta = self.plan["inventory"]
        if (digest(self.host) != meta["machine"]["host_probe"]
                or any(digest(p) != h for p, h in self.drivers.values())
                or dependencies(self.base / "remaining", self.plan["libraries"],
                                meta["support_files"]) != self.plan["dependencies"]):
            raise ValueError("changed executable or dependency")

    def packet(self, family):
        return request(self.base, self.paths, self.info, family, Mode.WARM)


def stage_info(plan, stage, approval, prior):
    if (stage == "integration") != (prior is None):
        raise ValueError("wrong rehearsal reference")
    files = plan["integration"] if stage == "integration" else sorted(plan["files"])
    return dict(stage=stage, passes=PASSES[stage], files=files, calls=CALLS,
                approval=approval, proposal=fingerprint(plan), prior=prior)


def collect(field, folder, info, seen):
    clock.install(field.plan["clock_policy"])
    machine = Machine(6, field.host)
    if json.loads(json.dumps(machine.identity())) != field.plan["inventory"]["machine"]:
        raise ValueError("different CPU, OS or frequency policy")
    # A partial run, failed call or second invocation must never redraw a pass.
    folder.mkdir()
    pin(folder / "run.json", info)
    stamp = digest(folder / "run.json")
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        path = Path(tmp) / "request"
        for index in range(info["passes"]):
            partial = folder / f"pass-{index:03}.partial"
            with partial.open("x") as out:
                state = machine.snapshot()
                seed = os.urandom(32).hex()
                if seed in seen:
                    raise ValueError("repeated seed")
                seen.add(seed)
                order = schedule(seed, info["files"], field.drivers)
                emit(out, dict(run=stamp, index=index, seed=seed, state=state, order=order))
                os.fsync(out.fileno())
                for family, keys in order:
                    blob = field.packet(family)
                    h = sha256(blob).hexdigest()
                    path.write_bytes(blob)
                    if digest(path) != h:
                        raise ValueError("packet changed")
                    for key in keys:
                        exe, binary = field.drivers[key]
                        result = machine.run(exe, binary, path, blob, h)
                        emit(out, dict(family=family, key=key, binary=binary, **result))
                os.fsync(out.fileno())
            field.verify()
            machine.snapshot()
            partial.with_suffix(".sha256").write_text(digest(partial) + "\n")
            partial.rename(partial.with_suffix(".jsonl"))
            print(info["stage"], index + 1, "of", info["passes"], flush=True)
    manifest = {p.name: digest(p) for p in folder.iterdir()}
    pin(folder / "receipt.json", manifest)
    return digest(folder / "receipt.json")


def check_state(state):
    ticks = state["sibling_ticks"]
    if (len(ticks) < 4 or any(type(x) is not int or x < 0 for x in ticks)
            or any(type(state[k]) is not int or state[k] <= 0
                   for k in ("at_ns", "khz", "temperature_mC"))):
        raise ValueError("invalid host observation")


def replay(field, folder, info, expected, seen):
    receipt = folder / "receipt.json"
    if (digest(receipt) != expected or load(receipt) != {
        p.name: digest(p) for p in folder.iterdir() if p != receipt
    } or load(folder / "run.json") != info
            or completed(folder, info["passes"]) != info["passes"]):
        raise ValueError("changed or incomplete measurement")
    stamp = digest(folder / "run.json")
    binaries = {k: h for k, (_, h) in field.drivers.items()}
    requests = {}
    for name in info["files"]:
        blob = field.packet(name)
        requests[name] = (sha256(blob).hexdigest(), blob[:24])
    for index in range(info["passes"]):
        with (folder / f"pass-{index:03}.jsonl").open() as stream:
            check_state(json.loads(stream.readline())["state"])
            stream.seek(0)
            rows = read_batch(stream, index, stamp, binaries, info["files"], requests, seen)
            for family, key, row in rows:
                check_state(row["before"])
                check_state(row["after"])
                if any(type(row[k]) is not int or row[k] < 0
                       for k in ("voluntary", "involuntary", "minor", "major", "migrations", "peak_kib")):
                    raise ValueError("invalid process counters")
                yield index, family, key, row


def score(field, info, rows):
    support = fingerprint(field.plan["inventory"]["support_files"])
    cells = defaultdict(list)

    def observations():
        for index, family, key, row in rows:
            cells[key, family].append((index + 1, row["ns"], row["peak_kib"]))
            yield Observation(index, family, key, row["binary"], support, CALLS, row["ns"])

    result = score_review_copy(field.plan, info["proposal"], observations())
    result["per_file"] = {}
    for (key, family), values in sorted(cells.items()):
        rate, median, p95, peak = aggregate(values, N, CALLS, field.info[family]["raw_bytes"])
        result["per_file"].setdefault(key, {})[family] = dict(
            geometric_GB_s=rate, median_ns=median, p95_ns=p95, peak_kib=peak
        )
    result["GB_s"] = {
        key: geometric_mean(v["geometric_GB_s"] for v in files.values())
        for key, files in result["per_file"].items()
    }
    candidate = field.plan["chosen"]["rattle"]
    rates = result["per_file"]
    ratios = {}
    result["nonwins"] = {}
    for key in sorted(set(rates) - {candidate}):
        ratios[key] = []
        result["nonwins"][key] = []
        for family in info["files"]:
            ratios[key].append(rates[candidate][family]["geometric_GB_s"]
                               / rates[key][family]["geometric_GB_s"])
            if prod(t[1] for t in cells[candidate, family]) >= prod(t[1] for t in cells[key, family]):
                result["nonwins"][key].append(family)
    # Descriptive only. The decision above uses integer products, never resampling.
    result["sensitivity"] = sensitivity(ratios, seed=info["proposal"])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("integration", "final", "score"))
    parser.add_argument("base", type=Path)
    parser.add_argument("root", type=Path)
    parser.add_argument("approval")
    parser.add_argument("--integration")
    parser.add_argument("--final")
    args = parser.parse_args()
    if (os.environ.get("COORD_GATE_ACTIVE") != "1"
            or bool(args.integration) != (args.action != "integration")
            or bool(args.final) != (args.action == "score")):
        parser.error("use the host gate and supply exactly the preceding receipts")
    root = args.root
    plan = approved(root, args.approval)
    field = Field(args.base.resolve(), plan)
    integration = stage_info(plan, "integration", args.approval, None)
    seen = set()
    if args.action == "integration":
        args.integration = collect(field, root / "integration", integration, seen.copy())
    # The rehearsal must validate in full. No speeds are reported or used here.
    for _ in replay(field, root / "integration", integration, args.integration, seen):
        pass
    print("Rehearsal verified", args.integration)
    if args.action == "integration":
        return
    final = stage_info(plan, "final", args.approval, args.integration)
    if args.action == "final":
        seal = collect(field, root / "final", final, seen)
        print("Final receipt", seal)
        return
    rows = replay(field, root / "final", final, args.final, seen)
    result = score(field, final, rows)
    pin(root / "score.json", {"run": final, "receipt": args.final, "result": result})
    print("Verified all final passes. Review required before publication.")


if __name__ == "__main__":
    main()
