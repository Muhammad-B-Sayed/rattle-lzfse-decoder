"""Require exact output on the entire primary pool without measuring time."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess

from bench.requests import drivers, packet, verify
from bench.sources.partition import checked_pool
from bench.sources.verify import check


def qualify(raw_root, streams, request, programs):
    files, raw_hash = check(raw_root)
    records, packed, checked_hash, encoded_hash = checked_pool(streams)
    if records != files or raw_hash != checked_hash:
        raise ValueError("different manifest")
    rows = {key: dict(binary=spec[1], passed=[], errors={}) for key, spec in programs.items()}
    for entry in files:
        family = entry["family"]
        input_data = (streams / (family + ".lzfse")).read_bytes()
        expected = (raw_root / entry["output"]["path"]).read_bytes()
        record = packed[family]
        if (sha256(input_data).hexdigest() != record["sha256"]
                or sha256(expected).hexdigest() != record["raw_sha256"]):
            raise ValueError(f"changed packet or original for {family}")
        tags = {name for name, count in record["blocks"].items() if count}
        blob = packet(input_data, expected, count=3)
        for key, (exe, _, support) in programs.items():
            if support is not None and not tags <= support:
                rows[key]["errors"][family] = "unsupported tag"
                continue
            try:
                verify(exe, request, blob)
            except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
                rows[key]["errors"][family] = str(exc)
            else:
                rows[key]["passed"].append(family)
        print("Checked", family, flush=True)
    return dict(raw=raw_hash, encoded=encoded_hash, programs=rows, mode="untimed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("packets", type=Path)
    parser.add_argument("out", type=Path)
    with drivers(parser) as (args, file, programs):
        result = qualify(args.raw, args.packets, file, programs)
    with args.out.open("x") as out:
        print(json.dumps(result, sort_keys=True, indent=2), file=out)
    for name, record in result["programs"].items():
        print(name, len(record["passed"]), "passed,", len(record["errors"]), "failed")
    if any(row["errors"] for row in result["programs"].values()):
        raise SystemExit(1)
