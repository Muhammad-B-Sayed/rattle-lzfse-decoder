"""Prepare the pinned source files. Never run a downloaded build script."""

import argparse
import shutil
import tarfile
from pathlib import Path
from urllib.request import urlopen

from bench.development import load
from bench.requests import digest


def download(path, url, expected, offline):
    if not path.exists() and not offline:
        if not url.startswith(("https://codeload.github.com/", "https://raw.githubusercontent.com/")):
            raise ValueError("unrecognized source URL")
        with urlopen(url, timeout=90) as f, path.open("xb") as out:
            shutil.copyfileobj(f, out, 128 * 1024)
    if digest(path) != expected:
        raise ValueError(f"unverified source {path.name}")


def archive_files(name, archive, dest):
    roots = (
        ("lib/core/", "lib/coding/", "lib/lzfse/")
        if name == "prax"
        else (
            "src/algo/lzfse/",
            "src/algo/sha/platforms/xx_sha_platform.h",
            "src/algo/crc/platforms/xx_crc64_platform.h",
            "src/memory/",
            "src/rt/",
            "src/data/",
            "src/global/",
            "include/xxfclib/",
        )
    )
    total = 0
    with tarfile.open(archive, "r|gz") as tar:
        for entry in tar:
            rel = entry.name.partition("/")[2]
            if (
                not entry.isfile()
                or not rel.startswith(roots)
                or not rel.endswith((".h", ".hpp", ".in", ".inc", ".c", ".cpp", "CMakeLists.txt"))
            ):
                continue
            total += entry.size
            if ".." in Path(rel).parts or total > 128 << 20 or entry.size > 2 << 20:
                raise ValueError(rel)
            path = dest / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(entry) as stream, path.open("xb") as out:
                shutil.copyfileobj(stream, out, 128 * 1024)


def prepare(cache, target, names, offline):
    pins = load(Path(__file__).with_name("embedded.json"))
    cache.mkdir(parents=True, exist_ok=True)
    target.mkdir()
    for name in names:
        rec = pins[name]
        root = target / name
        root.mkdir()
        if "archive" in rec:
            archive = cache / (name + ".tar.gz")
            download(archive, rec["archive"], rec["sha256"], offline)
            archive_files(name, archive, root)
        else:
            for file, url in rec["urls"].items():
                path = cache / name / file
                path.parent.mkdir(exist_ok=True, parents=True)
                download(path, url, rec["files"][file], offline)
                (root / file).parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(path, root / file)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    prepare(args.cache, args.target, load(Path(__file__).with_name("embedded.json")), False)
