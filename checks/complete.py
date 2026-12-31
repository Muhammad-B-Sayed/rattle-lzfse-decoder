"""Run and bind five independent correctness checks to one clean checkout."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys

from checks.window_faults import clean_revision
from checks.wide_audit import COMPARISONS, PROGRAMS, identify
from checks.short_fse import sites, snapshots
from checks.ordered_cases import counts, ordered

STAGES = ("windows", "commands", "copies", "joint", "full")
# Keep these lists independent of the scripts that inject the faults.
COMMAND_FAULTS = {
    "word-position", "literal-mask", "next-m", "sticky", "too-near", "match-origin",
    "stale", "stride", "final-write", "anchor", "pending", "double-count", "returned-pos",
}
WINDOW_FAULTS = {
    "four-scale", "four-short-input", "four-word-start", "four-lookahead", "four-swap",
    "four-mask", "four-cursor", "four-restore", "four-store", "four-state",
    "frequency-513", "skip-width-check", "packed-build", "packed-width", "packed-mask",
    "literal-base", "distance-value", "stored-mask", "combined-width", "builder",
    "index", "reader-width", "lookup-mask", "apply-mask", "weights", "sum-error",
    "trim", "boundary", "empty-group", "joined-zero", "joined-order", "joined-split",
    "joined-m", "advance", "lane", "anchor", "distance", "no-match", "fresh-literals",
    "overdraw-first", "overrun-kind", "exact-fit",
    "pair-source", "pair-literals", "pair-empty", "pair-length", "pair-room", "pair-overlap",
}
COPY_FAULTS = {
    "empty-pair", "literal-tail", "literal-count", "pair-end", "match32-end",
    "match32-overlap", "match64-overlap", "match64-range", "match64-end",
    "match-end", "match-overlap", "snapshot", "boundary", "period", "load",
}


def digest(path):
    h = sha256()
    with path.open("rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def revision_matches(path, revision):
    if (path / "revision").read_text() != revision + "\n":
        raise ValueError(f"wrong revision in {path}")


def paired_report(files, report):
    samples = list(snapshots())
    expected = {s.name: list(counts(s)) for s in samples + ordered()}
    if len(expected) != 254:
        raise ValueError("missing or duplicate cases")
    rejected = [s.name for s in samples if s.hits32 or s.hits64]
    if report["control"] != dict(prior_calls=1707, rejected=rejected):
        raise ValueError("wrong FSE fault evidence")
    programs = report["programs"]
    if report["apple"] != 158 or report["malformed"] != 96 or set(programs) != {"scalar", "avx2", "avx512"}:
        raise ValueError("incomplete FSE coverage")
    for variant, result in programs.items():
        info = files["//probe:" + variant]
        if result["binary"] != info["binary"] or result["calls"] != 1016:
            raise ValueError(f"{variant}: wrong FSE probe or call count")
        if variant != "scalar" and (result["counts"] != expected or result["stores"] != sites(info)
                                    or result["lzvn"] != [0, 0, 1, 1] + [0] * 6):
            raise ValueError(f"{variant}: incomplete paired stores")
    return report


def reports(path, revision, files):
    # Compare all five reports again during collection. The digest skips
    # the per-program header, which is checked separately.
    runs = {"baseline/reference": "reference", "baseline/rattle_lzfse": "rattle_lzfse",
            "baseline/decoder": "scalar", "avx2": "avx2", "avx512": "avx512"}
    common = None
    for report, name in runs.items():
        with (path / (report + ".jsonl")).open("rb") as f:
            header = json.loads(next(f))
            candidate = header.pop("candidate")
            if common is None:
                common = header
            if (header != common or header["dirty"] or header["revision"] != revision
                    or candidate != files["//cli:" + name]["binary"]):
                raise ValueError(f"{name}: unexpected report header")
            rows = sha256()
            for line in f:
                rows.update(line)
        if rows.hexdigest() != "9d3fb2586f529259bcd38fe0db9a187ef4f1a5d1bae74436715a09bc9d63f538":
            raise ValueError(f"{name}: unexpected comparison results")
    calls = (path / "short-lzvn.log").read_text().splitlines()
    for name in ("scalar", "avx2", "avx512"):
        report = path / ("baseline/probe.json" if name == "scalar" else name + "-probe.json")
        if (read(report)["binary"] != files["//probe:" + name]["binary"]
                or calls.count(f"{name} passed 112 LZVN calls with adjacent opcode bytes") != 1):
            raise ValueError(f"{name}: missing probe result")


def coverage(path, stage, revision):
    revision_matches(path, revision)
    if stage == "commands":
        report = read(path / "summary.json")
        names = [item["name"] for item in report["checks"]]
        if (sorted(names) != sorted(COMMAND_FAULTS) or report["restored"] is not True
                or not all(item["ok"] is True for item in report["checks"])):
            raise ValueError("incomplete command rejections")
        source = Path("lmd")
        files = {str(p.relative_to(source)): digest(p) for p in source.rglob("*") if p.is_file()}
        if not files or report["files"] != files:
            raise ValueError("different command sources")
        for name in [*names, "baseline", "restored"]:
            if not (path / (name + ".log")).stat().st_size:
                raise ValueError(f"empty command log for {name}")
        return {"rejected": sorted(names)}
    if stage in ("windows", "copies"):
        report = path / "rejections.jsonl" if stage == "windows" else path.parent / "copies.log"
        expected = (WINDOW_FAULTS if stage == "windows" else
                    [f"{f}-{v}" for f in COPY_FAULTS for v in ("avx2", "avx512")])
        with report.open() as rows:
            names = [json.loads(line)["name"] for line in rows if line.startswith("{")]
        if sorted(names) != sorted(expected):
            raise ValueError(f"incomplete {stage} rejections")
        return {"rejected": sorted(names)}
    if stage == "joint":
        wrong = {}
        for v in ("avx2", "avx512"):
            root = path / v
            revision_matches(root, revision)
            probe = read(root / "probe-rejection.json")
            with (root / "rejection.jsonl").open() as rows:
                start, row, end = map(json.loads, rows)
            if (probe["revision"] != revision or start["revision"] != revision or start["dirty"]
                    or probe["binary"] != digest(root / "wrong-probe")
                    or start["candidate"] != digest(root / f"wrong-{v}")
                    or probe["failure"] != "period.65536.v1: prefix at call 1"
                    or row["trial"] != "past.65536.0.v1/decode"
                    or row["failure"] != "bytes byte=65536" or end["summary"]["mismatches"] != 1):
                raise ValueError(f"{v}: wrong joint result")
            wrong[v] = dict(probe=probe["binary"], cli=start["candidate"], rejected=row["trial"])
        return wrong
    if stage != "full":
        raise ValueError(stage)
    revision_matches(path / "baseline", revision)
    actions = read(path / "actions.json")
    files = actions["programs"] | actions["comparisons"]
    if set(files) != PROGRAMS | COMPARISONS.keys():
        raise ValueError("missing audited program")
    if (actions["standalone"] != ["capacity", "fastclaims", "format/claims"]
            or actions["swap"]["rejection"] != ["real-scalar", "linkage", 0]):
        raise ValueError("missing standalone proofs or processor swap")
    reports(path, revision, files)
    for label, value in files.items():
        identify(Path("bazel-bin") / label[2:].replace(":", "/"), value["binary"])
    return {"binaries": {key: value["binary"] for key, value in files.items()},
            "short_fse": paired_report(files, read(path / "short-fse.json"))}


def receipt(root, stage, revision):
    path = root / stage
    files = [root / f"{stage}.log", *path.rglob("*")]
    if path.is_symlink() or any(f.is_symlink() for f in files):
        raise ValueError(f"{stage}: unexpected link")
    hashes = {str(f.relative_to(root)): digest(f) for f in files if not f.is_dir()}
    return dict(stage=stage, revision=revision, passed=True, evidence=hashes,
                results=coverage(path, stage, revision))


def collect(root, revision):
    records = {}
    for stage in STAGES:
        record = read(root / f"{stage}.json")
        if record != receipt(root, stage, revision):
            raise ValueError(f"{stage}: evidence changed")
        records[stage] = record
    return dict(revision=revision, checks=records)


def write(path, value):
    with path.open("x") as out:
        json.dump(value, out, indent=2, sort_keys=True)
        out.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=(*STAGES, "collect"))
    parser.add_argument("root", type=Path)
    parser.add_argument("inputs", nargs="*")
    args = parser.parse_args()
    stage = args.stage
    root = args.root.resolve(strict=True)
    if (os.environ.get("COORD_GATE_ACTIVE") != "1" or Path.cwd() != Path(__file__).resolve().parents[1]
            or root.is_relative_to(Path.cwd()) or not root.is_dir()):
        parser.error("use an external directory and run at the project root under the rattle gate")
    if len(args.inputs) != (2 if stage == "full" else 0):
        parser.error("only full takes a starter binary and extra corpus")
    revision = clean_revision()
    if stage == "collect":
        result = collect(root, revision)
        name = "manifest"
    else:
        path = root / stage
        python = [sys.executable, "-B", "-m"]
        command = {
            "commands": [*python, "checks.command_faults", path],
            "windows": [*python, "checks.window_faults", path],
            "copies": [*python, "checks.wide_faults", path, "mutate"],
            "joint": [*python, "checks.wide_faults", path, "joint"],
            "full": ["bash", "checks/wide.sh", path, *args.inputs],
        }[stage]
        with (root / f"{stage}.log").open("xb") as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=True)
        result = receipt(root, stage, revision)
        name = stage
    if clean_revision() != revision:
        raise ValueError("checkout changed")
    write(root / f"{name}.json", result)
    print(name, revision, "passed")


if __name__ == "__main__":
    main()
