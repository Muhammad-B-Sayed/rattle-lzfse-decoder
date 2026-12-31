"""Collect only pinned source files. No upstream installer or build script is run here."""

import argparse
import os
import tarfile
from pathlib import Path

from bench.development import load
from bench.requests import digest
from bench.secondary.modules import download


def prepare(work, offline):
    pins = load(Path(__file__).with_name("inputs.json"))
    leads = {p["project"]: p for p in load(Path("bench/secondary/leads.json"))}
    for project, row in pins.items():
        repo, rev = row["repo"], row["revision"]
        primary = leads[project]
        prefix = f"https://github.com/{repo}/blob/{rev}/"
        path = primary["source"].removeprefix(prefix)
        if row["files"][path] != primary["sha256"]:
            raise ValueError("different lead revision")
        root = work / "src" / str(row["directory"])
        for filename, h in row["files"].items():
            target = root / filename
            target.parent.mkdir(parents=True, exist_ok=True)
            url = f"https://raw.githubusercontent.com/{repo}/{rev}/{filename}"
            download(target, url, h, offline)
        if "archive" in row:
            tarball = work / "deps/debar.tar.gz"
            tarball.parent.mkdir(exist_ok=True)
            download(
                tarball,
                f"https://codeload.github.com/{repo}/tar.gz/{rev}",
                row["archive"],
                offline,
            )
            tree = work / "src/5full"
            with tarfile.open(tarball, "r|gz") as archive:
                for member in archive:
                    if not member.isfile():
                        continue
                    filename = Path(member.name.partition("/")[2])
                    if (
                        filename.is_absolute()
                        or ".." in filename.parts
                        or member.size > 8 << 20
                    ):
                        raise ValueError(member.name)
                    target = tree / filename
                    with archive.extractfile(member) as stream:
                        data = stream.read()
                    if not target.exists() and not offline:
                        target.parent.mkdir(parents=True, exist_ok=True)
                        with target.open("xb") as out:
                            out.write(data)
                    if target.read_bytes() != data:
                        raise ValueError(f"changed {filename}")
            if digest(tree / path) != primary["sha256"]:
                raise ValueError("different archived decoder")
        print(project, len(row["files"]), "pinned files")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path)
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle gate")
    prepare(args.work, args.offline)
