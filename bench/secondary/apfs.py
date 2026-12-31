"""Build the untouched Go package and compare every byte before any timing."""

import argparse
import os
import subprocess
import tempfile
from pathlib import Path
from zipfile import ZipFile

from bench.development import load, pin
from bench.native.build import LOCK
from bench.qualify import qualify
from bench.requests import digest
from bench.secondary.modules import download

MODULE = "github.com/deploymenttheory/go-apfs-v2"
PACKAGE = "pkg/compression/lzfse"
PACKAGES = {
    "apfs3": ("github.com/deploymenttheory/go-apfs-v3/internal/codec/lzfse", "Decode(dst, src)"),
    "hfsplus": ("netztronaut.de/go-hfsplus/lzfse", "Decode(dst, src)"),
    "recovery": ("data-recovery/internal/apfs", "DecompressLZFSE(src, dst)"),
}


def adapter(code, module):
    if module == "apfs":
        return code
    package, call = PACKAGES[module]
    for old, new in [(MODULE + "/" + PACKAGE, package), ("codec.DecompressInto(dst, src)", "codec." + call)]:
        if code.count(old) != 1:
            raise ValueError("unexpected Go driver")
        code = code.replace(old, new)
    return code


def unpack(archive, root, record):
    if digest(archive) != record["sha256"]:
        raise ValueError("different Go archive")
    prefix = MODULE + "@v0.18.0/"
    folder = root / PACKAGE
    folder.mkdir(parents=True)
    with ZipFile(archive) as src:
        for entry in src.infolist():
            rel = entry.filename.removeprefix(prefix)
            if not entry.filename.startswith(prefix) or (
                rel != "go.mod" and str(Path(rel).parent) != PACKAGE
            ):
                continue
            if entry.is_dir() or entry.file_size > 2 << 20:
                continue
            if rel != "go.mod" and not rel.endswith((".go", "LICENSE")):
                continue
            with (root / rel).open("xb") as out:
                out.write(src.read(entry))
    for item in record["source"]:
        if digest(root / item["path"]) != item["sha256"]:
            raise ValueError("wrong decoder source")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("cache", "raw", "packets", "dest", "go"):
        parser.add_argument(key, type=Path)
    parser.add_argument("--module", choices=("apfs", *PACKAGES), default="apfs")
    parser.add_argument("--tool-cache", type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle profile")
    root = args.dest.resolve()
    root.mkdir()
    driver = Path(__file__).parent / "go"
    code = adapter((driver / "main.go").read_text(), args.module)
    name = args.module + "-go"
    if args.module == "apfs":
        record = next(r for r in load(LOCK)["records"] if r["id"] == "apfs")
        unpack(args.cache / "apfs.zip", root, record)
        source = {"archive": record["sha256"], "revision": record["revision"]}
    else:
        record = load(driver / "modules.json")[args.module]
        for path, h in record["files"].items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            url = f"https://raw.githubusercontent.com/{record['repo']}/{record['sha']}/{path}"
            download(target, url, h, False)
        source = {"files": record["files"], "revision": record["sha"]}
    (root / "main.go").write_text(code)
    cache = args.tool_cache.resolve() if args.tool_cache else root
    env = dict(
        os.environ,
        GOMAXPROCS="2",
        GOTOOLCHAIN="go1.27.1",
        GOAMD64="v4",
        CGO_ENABLED="0",
        GOFLAGS="",
        GOWORK="off",
        GOMODCACHE=str(cache / "modules"),
        GOCACHE=str(cache / "build-cache"),
    )
    cmd = [args.go, "build", "-trimpath", "-buildvcs=false", "-mod=readonly", "-o", name, "main.go"]
    subprocess.run(cmd, env=env, cwd=root, check=True)
    exe = root / name
    version = subprocess.check_output([args.go, "version", "-m", exe], env=env, cwd=root, text=True)
    if "go1.27.1" not in version or "GOAMD64=v4" not in version:
        raise ValueError("unexpected Go build")
    h = digest(exe)
    pin(
        root / "build.json",
        {
            "compiler": version,
            **source,
            "binary": h,
            "adapter": digest(root / "main.go"),
        },
    )
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        checked = qualify(args.raw, args.packets, Path(tmp) / "request", {name: (exe, h, None)})
    if digest(exe) != h:
        raise ValueError("binary changed")
    pin(root / "qualified.json", checked)
    row = checked["programs"][name]
    print(name, len(row["passed"]), "passed", len(row["errors"]), "failed")
    if row["errors"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
