"""Replay the reviewed source split using a previously recorded seed."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import os
import re

from bench.sources.encode import describe
from bench.sources.verify import BASE, locked_json
from oracle.apple import MANIFEST as APPLE

COUNTS = {"source": (7, 3, 2), "elf": (6, 2, 3), "text": (7, 2, 2),
          "json": (6, 2, 2), "other": (7, 2, 2)}
SPLITS = ("development", "integration", "final")


def parse_seed(data):
    if not re.fullmatch(rb"[0-9a-f]{64}\n?", data):
        raise ValueError("expected 64 lowercase hex digits and an optional final LF")
    return bytes.fromhex(data.decode("ascii"))


def eligible(inputs, records):
    for field in (lambda e: e["family"], lambda e: e["output"]["sha256"],
                  lambda e: e["artifact"]["sha256"]):
        if len({field(x) for x in inputs}) != len(inputs):
            raise ValueError("duplicate family, content or upstream archive")
    if {x["class"] for x in inputs} != COUNTS.keys():
        raise ValueError("unexpected class inventory")
    for group, counts in COUNTS.items():
        if sum(x["class"] == group for x in inputs) != sum(counts):
            raise ValueError(f"unexpected number of {group} families")
    if {x["family"] for x in inputs} != records.keys():
        raise ValueError("incomplete encoded inventory")
    if len({r["sha256"] for r in records.values()}) != len(inputs):
        raise ValueError("duplicate encoded input")
    for entry in inputs:
        key, out = entry["family"], entry["output"]
        row = records[key]
        if (type(out["bytes"]) is not int or not 2**21 <= out["bytes"] <= 6 * 2**20
                or row["raw_bytes"] != out["bytes"] or row["raw_sha256"] != out["sha256"]):
            raise ValueError(f"raw size or digest mismatch for {key}")
        if (type(row["blocks"]["bvx2"]) is not int or row["blocks"]["bvx2"] < 1
                or row["blocks"]["bvx$"] != 1):
            raise ValueError(f"ineligible stream for {key}")


def checked_pool(directory):
    raw, raw_hash = locked_json(BASE / "manifest.json")
    compressed, compressed_hash = locked_json(BASE / "encoded.json")
    if (compressed["manifest_sha256"] != raw_hash
            or compressed["apple_commit"] != APPLE["source"]
            or compressed["library_sha256"] != APPLE["library_sha256"]):
        raise ValueError("different source manifest or encoder")
    records = compressed["files"]
    eligible(raw["inputs"], records)
    for key, row in records.items():
        path = directory / (key + ".lzfse")
        if not 0 < row["bytes"] <= row["raw_bytes"] + 4096 or path.stat().st_size != row["bytes"]:
            raise ValueError(f"wrong packet size for {key}")
        packet = path.read_bytes()
        actual = describe(packet, row["raw_bytes"])
        if any(row[k] != v for k, v in actual.items()):
            raise ValueError(f"changed encoded bytes or block counts for {key}")
    return raw["inputs"], records, raw_hash, compressed_hash


def assign(inputs, records, seed):
    eligible(inputs, records)
    if len(seed) != 32:
        raise ValueError("expected a 32-byte seed")
    result = {stage: [] for stage in SPLITS}
    for group, counts in COUNTS.items():
        families = [x["family"] for x in inputs if x["class"] == group]
        families.sort(key=lambda family: (sha256(seed + family.encode()).digest(), family))
        cursor = 0
        for stage, count in zip(SPLITS, counts, strict=True):
            result[stage].extend(families[cursor:cursor + count])
            cursor += count
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="directory of verified Apple streams")
    parser.add_argument("--assign", nargs=2, type=Path, metavar=("SEED_FILE", "OUTPUT"))
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle gate")
    inputs, records, raw_hash, encoded_hash = checked_pool(args.directory)
    if not args.assign:
        print(len(inputs), "eligible families, no split drawn")
        return
    seed_file, path = args.assign
    seed = parse_seed(seed_file.read_bytes())
    result = assign(inputs, records, seed)
    record = dict(manifest_sha256=raw_hash, encoded_sha256=encoded_hash, seed=seed.hex(), splits=result)
    with path.open("x") as output:
        print(json.dumps(record, indent=2, sort_keys=True), file=output)


if __name__ == "__main__":
    main()
