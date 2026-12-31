#!/usr/bin/env python3
"""Reproduce pinned uncompressed inputs. Never installs or executes package code."""
import argparse
import collections
import fnmatch
import hashlib
import json
from pathlib import Path
import re
from fetch import BASE, fetch
from members import members, MIB

MANIFEST = BASE / "manifest.json"

def encode(value):
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()

def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()

def matches(name, patterns):
    return any(fnmatch.fnmatchcase(name, pat) for pat in patterns)

def selected(entry, offline):
    spec = entry["selection"]
    artifact = entry["artifact"]
    source = fetch(artifact, offline)
    buf = bytearray()
    index = []
    notices = {}
    finished = False
    for name, size, stream in members(source, artifact["kind"]):
        if name in entry["notice_members"]:
            if size > 2*MIB:
                raise ValueError("notice too large")
            notices[name] = stream.read()
            continue
        if not matches(name, spec["include"]) or matches(name, spec.get("exclude", [])):
            continue
        if finished or len(buf) >= spec["limit"] or size == 0:
            continue
        # Take a prefix of the selected sequence, never a partial file.
        if size + len(buf) > spec["limit"]:
            finished = True
            continue
        data = stream.read()
        if len(data) != size:
            raise ValueError("short member")
        if data.startswith((b"\x1f\x8b", b"PK\x03\x04", b"\xfd7zXZ", b"BZh", b"\x28\xb5\x2f\xfd", b"wOFF", b"wOF2")):
            raise ValueError("archive or compressed member " + name)
        if entry["class"] == "elf" and data[:6] != b"\x7fELF\x02\x01":
            raise ValueError("not an ELF64 little-endian input")
        if entry["class"] == "json":
            json.loads(data)
        index.append([name, size, hash_bytes(data)])
        buf.extend(data)
    if len(notices) != len(entry["notice_members"]):
        raise ValueError("missing notice member")
    if not 2*MIB <= len(buf) <= 6*MIB:
        raise ValueError("outside 2-6 MiB: " + str(len(buf)))
    if entry["class"] == "elf" and len(index) != 1:
        raise ValueError("expected a single ELF")
    return bytes(buf), index, notices

def materialize(entry, offline, directory, freeze):
    key = entry["family"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]+", key):
        raise ValueError(key)
    raw, index, notices = selected(entry, offline)
    inventory = encode(index)
    values = {"path": "raw/"+key+".bin", "bytes": len(raw), "sha256": hash_bytes(raw),
              "members": len(index),
              "index": "files/"+key+".json", "index_sha256": hash_bytes(inventory)}
    if freeze:
        entry["output"] = values
    if entry["output"] != values:
        raise ValueError("output or member list changed")
    (directory / values["path"]).write_bytes(raw)
    (directory / values["index"]).write_bytes(inventory)
    if "license_url" in entry:
        license_record = fetch({"url": entry["license_url"], "sha256": entry["license_record_sha256"]}, offline)
        (directory / "notices" / f"{key}-upstream.txt").write_bytes(license_record.read_bytes())
    for num, name in enumerate(entry["notice_members"]):
        (directory / "notices" / f"{key}-{num}.txt").write_bytes(notices[name])

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--offline", action="store_true", help="require cache hits")
    p.add_argument("--output", type=Path, default=BASE)
    p.add_argument("--freeze", type=Path, help="maintainer mode: create a new lock from reviewed recipes")
    a = p.parse_args()
    if a.freeze and MANIFEST.exists():
        p.error("refusing to overwrite manifest.json")
    obj = json.loads((a.freeze or MANIFEST).read_text())
    if obj["version"] != 1:
        p.error("unknown manifest version")
    for sub in ("raw", "files", "notices"):
        (a.output / sub).mkdir(parents=True, exist_ok=True)
    families, sources, outputs = set(), set(), set()
    for x in obj["inputs"]:
        try:
            materialize(x, a.offline, a.output, a.freeze)
        except Exception as e:
            raise RuntimeError(x["family"] + ": " + str(e)) from e
        # A standalone public file has the same source and output digest.
        for index, value in ((families, x["family"]), (sources, x["artifact"]["sha256"]),
                             (outputs, x["output"]["sha256"])):
            if value in index:
                raise ValueError("duplicate family, artifact or output for " + x["family"])
            index.add(value)
    if a.freeze:
        MANIFEST.write_bytes(encode(obj))
    counts = collections.Counter(x["class"] for x in obj["inputs"])
    print(len(obj["inputs"]), "inputs", dict(sorted(counts.items())))
    print(sum(x["output"]["bytes"] for x in obj["inputs"]), "raw bytes")

if __name__ == "__main__":
    main()
