"""Validate public decoder source and license records without executing them."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import tarfile
from urllib.parse import urlsplit
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
HOSTS = {"codeload.github.com", "static.crates.io", "proxy.golang.org"}
MAX_BYTES = 220_000_000
MAX_MEMBER = 4_000_000


def require(ok, description):
    if not ok:
        raise ValueError(description)


def fetch(row, cache, offline):
    name = row["id"]
    url = row["archive"]
    require(url.startswith("https://") and urlsplit(url).netloc in HOSTS, name)
    path = cache / (name + (".zip" if url.endswith(".zip") else ".tar.gz"))
    if not path.exists():
        if offline:
            raise FileNotFoundError(path)
        part = path.with_suffix(".part")
        try:
            with urllib.request.urlopen(url, timeout=40) as response, part.open("xb") as out:
                final = urlsplit(response.geturl())
                allowed = HOSTS | ({"storage.googleapis.com"} if name == "apfs" else set())
                require(final.scheme == "https" and final.netloc in allowed, name)
                while chunk := response.read(256 * 1024):
                    require(out.tell() + len(chunk) <= MAX_BYTES, name)
                    out.write(chunk)
            with part.open("rb") as f:
                require(hashlib.file_digest(f, "sha256").hexdigest() == row["sha256"], name)
            part.replace(path)
        finally:
            part.unlink(missing_ok=True)
    require(path.stat().st_size <= MAX_BYTES, name)
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == row["sha256"], name)
    return path


def verify(row, cache, offline):
    name = row["id"]
    require(re.fullmatch("[a-z0-9]+", name), "invalid ID")
    wanted = {}
    for item in row["source"] + row["license_evidence"]:
        key, digest = item["path"], item["sha256"]
        path = PurePosixPath(key)
        require(not path.is_absolute() and ".." not in path.parts and key, name)
        require(re.fullmatch("[0-9a-f]{64}", digest), key)
        require(wanted.setdefault(key, digest) == digest, key)
    count = len(wanted)
    archive = fetch(row, cache, offline)

    def check(key, stream):
        require(hashlib.file_digest(stream, "sha256").hexdigest() == wanted[key], name + "/" + key)
        del wanted[key]

    if archive.suffix == ".zip":
        require(name == "apfs", "unknown Go module layout")
        module = row["repo"].removeprefix("https://")
        version = row["version"]
        require(row["archive"] == f"https://proxy.golang.org/{module}/@v/{version}.zip", name)
        prefix = f"{module}@{version}/"
        with zipfile.ZipFile(archive) as z:
            for key in sorted(wanted):
                obj = z.getinfo(prefix + key)
                require(obj.file_size <= MAX_MEMBER, name)
                with z.open(obj) as stream:
                    check(key, stream)
    else:
        with tarfile.open(archive, mode="r|gz") as tar:
            for obj in tar:
                key = obj.name.partition("/")[2]
                if key not in wanted:
                    continue
                require(obj.isfile() and obj.size <= MAX_MEMBER, name)
                with tar.extractfile(obj) as stream:
                    check(key, stream)
                if not wanted:
                    break
    require(not wanted, f"{name}: missing {sorted(wanted)}")
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / "checked")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    rows = json.loads((ROOT / "decoders.json").read_text())["records"]
    require(len({r["id"] for r in rows}) == len(rows), "duplicate ID")
    args.cache.mkdir(parents=True, exist_ok=True)
    checked = 0
    for row in rows:
        checked += verify(row, args.cache, args.offline)
    print(len(rows), "records,", len({r['sha256'] for r in rows}), "distinct archives,",
          checked, "source and license files checked")


if __name__ == "__main__":
    main()
