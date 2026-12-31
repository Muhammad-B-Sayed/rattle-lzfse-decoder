"""Run supplementary comparisons exclusively on the pinned development split."""

import argparse
import json
import os
import random
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from bench.development import check_pass, emit, load, locked_inputs, pin, programs
from bench.measure import Machine
from bench.native.panel import ENGINES, RATTLE, engine
from bench.requests import Mode, digest, packet, validate
from bench.sources.partition import BASE, COUNTS
from bench.statistics.development import analyze

PASSES = {"cold": 30, "practice": 64}
CPU = 6


def subset(kind, development, classes):
    if len(development) != 33 or len(set(development)) != 33:
        raise ValueError("incomplete development split")
    if kind == "practice":
        # Use the original seeded order within each class. Never select by speed.
        chosen = []
        for group, (expected, _, needed) in COUNTS.items():
            rows = [f for f in development if classes[f] == group]
            if len(rows) != expected:
                raise ValueError("wrong development classes")
            chosen.extend(rows[:needed])
        return chosen
    if kind in ("cold", "buffers"):
        return list(development)
    raise ValueError("unknown development check")


def schedule(seed, families, keys):
    if not isinstance(seed, str) or len(seed) != 64 or bytes.fromhex(seed).hex() != seed:
        raise ValueError("invalid shuffle seed")
    rng = random.Random(bytes.fromhex(seed))
    order = list(families)
    rng.shuffle(order)
    result = []
    for family in order:
        drivers = sorted(keys)
        rng.shuffle(drivers)
        result.append([family, drivers])
    return result


class Pool:
    def __init__(self, args):
        self.kind = args.kind
        self.raw = args.raw
        self.packets = args.packets
        self.out = args.out
        self.host = args.native / "host"
        root = args.field
        receipts = root / "receipts"
        meta = load(root / "run.json")
        families, self.files, self.records, a, b = locked_inputs()
        classes = {r["family"]: r["class"] for r in load(BASE / "manifest.json")["inputs"]}
        self.families = subset(self.kind, families, classes)
        paths = SimpleNamespace(
            native=args.native,
            field=True,
            extended=False,
            qualified=receipts / "qualified.json",
            rattle_audit=receipts / "rattle.json",
            native_audit=receipts / "native-actions.json",
        )
        if meta["receipts"] != [
            digest(p) for p in (paths.qualified, paths.rattle_audit, paths.native_audit)
        ]:
            raise ValueError("different qualification or audit")
        all_drivers = programs(paths, self.files, a, b)
        if meta["programs"] != {k: h for k, (_, h) in all_drivers.items()}:
            raise ValueError("different development programs")
        result = analyze(root, args.packets, selection=True)
        if result != load(root / "summary.json") or result["calls"] != 1:
            raise ValueError("wrong development replay or batch size")
        selected = result["chosen"]
        if set(selected) != set(ENGINES) | {"rattle"} or any(
            engine(k) != v for v, k in selected.items()
        ):
            raise ValueError("incomplete selection")
        check = load(root / "rechecked.json")
        if (check["raw"], check["encoded"], check["mode"]) != (a, b, "untimed"):
            raise ValueError("different recheck inputs")
        self.drivers = {}
        for key in selected.values():
            row = check["programs"][key]
            path, h = all_drivers[key]
            if row["errors"] or row["binary"] != h or sorted(row["passed"]) != sorted(self.files):
                raise ValueError("recheck did not pass")
            self.drivers[key] = (path, h)
        self.meta = {
            "scope": "development only",
            "kind": self.kind,
            "families": self.families,
            "development": result["run_sha256"],
            "receipt": digest(root / "rechecked.json"),
            "programs": {k: h for k, (_, h) in self.drivers.items()},
            "machine": meta["machine"],
            "source": digest(Path(__file__)),
            "classes": {k: classes[k] for k in self.families},
        }
        if any(digest(p) != h for p, h in meta["controller"].items()):
            raise ValueError("development controller changed")

    def request(self, family, *, spare=None, src=0):
        if family not in self.families:
            raise ValueError("outside development experiment")
        raw = (self.raw / self.files[family]).read_bytes()
        source = (self.packets / (family + ".lzfse")).read_bytes()
        record = self.records[family]
        if (
            sha256(raw).hexdigest() != record["raw_sha256"]
            or sha256(source).hexdigest() != record["sha256"]
        ):
            raise ValueError("different input")
        mode = {"cold": Mode.COLD, "practice": Mode.WARM, "buffers": Mode.VERIFY}[self.kind]
        return packet(
            source, raw, mode=mode, capacity=None if spare is None else len(raw) + spare, src=src
        )


def buffers(pool):
    # A rejected fit is a result, not permission to time a changed allocation.
    pool.out.mkdir()
    pin(pool.out / "run.json", pool.meta)
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp, (pool.out / "cases.jsonl").open("x") as out:
        path = Path(tmp) / "request"
        for family in pool.families:
            for spare, src in [(None, 0), (64, 0), (64, 63), (None, 63)]:
                blob = pool.request(family, spare=spare, src=src)
                h = sha256(blob).hexdigest()
                path.write_bytes(blob)
                for key, (exe, binary) in pool.drivers.items():
                    proc = subprocess.run(
                        [exe, path],
                        check=False,
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        timeout=45,
                    )
                    if digest(exe) != binary or digest(path) != h:
                        raise ValueError("changed binary or request")
                    if not proc.returncode:
                        validate(proc.stdout, blob)
                    if proc.stderr or proc.returncode not in (0, 4) or (proc.returncode and proc.stdout):
                        raise ValueError(f"unexpected response {family}/{key}: {proc.returncode}")
                    emit(
                        out,
                        {
                            "family": family,
                            "key": key,
                            "spare": spare,
                            "src": src,
                            "status": proc.returncode,
                            "request": h,
                            "reply": proc.stdout.decode().strip(),
                        },
                    )
                    if proc.returncode and (spare is None or key in RATTLE):
                        raise ValueError(f"failed required check: {family}/{key}")
    print("Completed buffer checks", digest(pool.out / "cases.jsonl"))


def completed(folder, limit):
    """Require an unbroken prefix of complete, sealed passes."""
    paths = sorted(folder.glob("pass-*"))
    expected = []
    for i in range(limit):
        path = folder / f"pass-{i:03}.jsonl"
        if not path.is_file():
            break
        check_pass(path)
        expected.extend([path, path.with_suffix(".sha256")])
    if paths != sorted(expected):
        raise ValueError("interrupted, extra or missing pass")
    return len(expected) // 2


def measure(pool, through):
    limit = PASSES[pool.kind]
    if not 1 <= through <= limit:
        raise ValueError("bad stopping point")
    machine = Machine(CPU, pool.host)
    if json.loads(json.dumps(machine.identity())) != pool.meta["machine"]:
        raise ValueError("different machine or policy")
    pool.out.mkdir(exist_ok=True)
    pin(pool.out / "run.json", pool.meta)
    done = completed(pool.out, limit)
    if done > through:
        raise ValueError("cannot move the stopping point backwards")
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        request = Path(tmp) / "request"
        for i in range(done, through):
            path = pool.out / f"pass-{i:03}.jsonl"
            partial = path.with_suffix(".partial")
            with partial.open("x") as out:
                state = machine.snapshot()
                seed = os.urandom(32).hex()
                order = schedule(seed, pool.families, pool.drivers)
                emit(
                    out,
                    {
                        "index": i,
                        "state": state,
                        "seed": seed,
                        "order": order,
                        "run": digest(pool.out / "run.json"),
                    },
                )
                for family, keys in order:
                    blob = pool.request(family)
                    h = sha256(blob).hexdigest()
                    request.write_bytes(blob)
                    if digest(request) != h:
                        raise ValueError("wrong request on disk")
                    for key in keys:
                        exe, binary = pool.drivers[key]
                        row = machine.run(exe, binary, request, blob, h)
                        emit(out, dict(family=family, key=key, binary=binary, **row))
                os.fsync(out.fileno())
            with path.with_suffix(".sha256").open("x") as out:
                print(digest(partial), file=out)
            partial.rename(path)
            print(pool.kind, i + 1, "of", limit, "complete", flush=True)


def arguments(parser):
    parser.add_argument("kind", choices=(*PASSES, "buffers"))
    for arg in ("field", "raw", "packets", "native", "out"):
        parser.add_argument(arg, type=Path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    parser.add_argument("--through", type=int)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the project gate")
    if args.kind == "buffers":
        if args.through is not None:
            parser.error("buffer checks are untimed")
        subprocess.run([args.native / "host", "wide"], check=True, stdout=subprocess.DEVNULL)
        buffers(Pool(args))
    else:
        measure(Pool(args), args.through if args.through is not None else PASSES[args.kind])


if __name__ == "__main__":
    main()
