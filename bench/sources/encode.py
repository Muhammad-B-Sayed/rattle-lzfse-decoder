"""Make the unsplit Apple fixtures once. No candidates, timers or seed."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path

from bench.sources.verify import check
from oracle import apple
from oracle.framing import HEADERS, inspect


def describe(packet, size):
    frames, failure = inspect(packet)
    if failure or sum(f.raw for f in frames) != size:
        raise ValueError(f"invalid frame sequence or declared size: {failure}")
    tags = dict.fromkeys((tag.decode() for tag in HEADERS), 0)
    tags.update(Counter(f.tag for f in frames))
    return dict(bytes=len(packet), sha256=sha256(packet).hexdigest(), blocks=tags)


def prepare(raw_root, destination):
    inputs, source_hash = check(raw_root)
    lib = apple.load_lib()
    destination.mkdir()
    records = {}
    totals = Counter()
    ineligible = []
    for entry in inputs:
        family, out = entry["family"], entry["output"]
        raw = (raw_root / out["path"]).read_bytes()
        if len(raw) != out["bytes"] or sha256(raw).hexdigest() != out["sha256"]:
            raise ValueError(f"changed input for {family}")
        packet = apple.ref_encode(lib, raw)
        if apple.ref_decode(lib, packet, len(raw)) != raw:
            raise ValueError(f"wrong Apple round trip for {family}")
        info = describe(packet, len(raw))
        if not info["blocks"]["bvx2"]:
            ineligible.append(family)
        totals.update(info["blocks"])
        records[family] = dict(raw_sha256=out["sha256"], raw_bytes=len(raw), **info)
        with (destination / (family + ".lzfse")).open("xb") as f:
            f.write(packet)
    if ineligible:
        raise ValueError(f"replace before drawing any seed: {ineligible}")
    data = dict(manifest_sha256=source_hash, apple_commit=apple.MANIFEST["source"],
                library_sha256=apple.MANIFEST["library_sha256"], files=records)
    payload = (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()
    (destination / "encoded.json").write_bytes(payload)
    checksum = sha256(payload).hexdigest()
    (destination / "encoded.sha256").write_text(f"{checksum}  encoded.json\n")
    print(len(records), "verified Apple streams,", sum(v["bytes"] for v in records.values()),
          "compressed bytes,", dict(totals))
    print("Encoded inventory", checksum)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw_root", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle gate")
    if args.destination.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        parser.error("choose a new directory outside the checkout")
    prepare(args.raw_root, args.destination)
