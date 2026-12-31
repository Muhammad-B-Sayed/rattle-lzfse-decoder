#!/usr/bin/env python3
"""Check the locked member boundaries, hashes, notice files and family counts."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
if __package__:
    from .fetch import BASE, digest
else:
    from fetch import BASE, digest


def locked_json(path):
    content = path.read_bytes()
    actual = hashlib.sha256(content).hexdigest()
    if path.with_suffix(".sha256").read_bytes() != f"{actual}  {path.name}\n".encode():
        raise ValueError(f"changed {path.name} or invalid checksum file")
    return json.loads(content), actual


def check(root):
    manifest, checksum = locked_json(BASE / "manifest.json")
    fields = ("family", "source hash", "raw hash")
    unique = {k: set() for k in fields}
    count, sizes, owners = Counter(), Counter(), {}
    for entry in manifest["inputs"]:
        key = entry["family"]
        group = entry["class"]
        out = entry["output"]
        for k, v in zip(fields, (key, entry["artifact"]["sha256"], out["sha256"])):
            if v in unique[k]:
                raise ValueError("duplicate " + k)
            unique[k].add(v)
        idx = root / out["index"]
        if digest(idx) != out["index_sha256"]:
            raise ValueError("member list mismatch for " + key)
        rows = json.loads(idx.read_text(encoding="utf-8"))
        if len(rows) != out["members"] or not 2**21 <= out["bytes"] <= 6*2**20:
            raise ValueError("count or size mismatch for " + key)
        h = hashlib.sha256()
        with (root / out["path"]).open("rb") as f:
            for name, n, expected in rows:
                data = f.read(n)
                if len(data) != n or hashlib.sha256(data).hexdigest() != expected:
                    raise ValueError("bad member " + key + "/" + name)
                if n >= 65536 and owners.setdefault(expected, key) != key:
                    raise ValueError("shared large member in " + key)
                h.update(data)
            if f.tell() != out["bytes"] or f.read(1) or h.hexdigest() != out["sha256"]:
                raise ValueError("raw input mismatch for " + key)
        if not entry["license"] or not (entry["notice_members"] or entry.get("license_url")):
            raise ValueError("missing license record for " + key)
        for i, _ in enumerate(entry["notice_members"]):
            if not (root / "notices" / f"{key}-{i}.txt").stat().st_size:
                raise ValueError("empty notice for " + key)
        if entry.get("license_url"):
            if digest(root / "notices" / f"{key}-upstream.txt") != entry["license_record_sha256"]:
                raise ValueError("license record mismatch for " + key)
        count[group] += 1
        sizes[group] += out["bytes"]
    for group in sorted(count):
        print(group, count[group], sizes[group])
    print("Total", sum(count.values()), sum(sizes.values()))
    return manifest["inputs"], checksum

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=BASE)
    check(parser.parse_args().root)
