"""Build pinned C and Rust candidates in a private output directory under the gate."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

if __package__:
    from . import additional, panel
else:  # Keep the documented python3 bench/native/build.py entry point.
    import additional
    import panel

HERE = Path(__file__).resolve().parent
LOCK = HERE.parent / "alternatives/decoders.json"
C_FAMILIES = ("apple", "ex", "crush", "zazz")
RUST = {"rust": "lzfse_rust", "ferro2": "ferrosys-lzfse"}
EXTRA = {"compcol": "compcol", "crush": "crushlzfse", "crushhead": "crushlzfse"}
FORKS = ("anay", "verg", "nabil")
KER = ("keramics", "kerhead")
OTHER = {**dict.fromkeys(FORKS, "lzfse_rust"), **dict.fromkeys(KER, "keramics-compression"),
         "ferro1": "ferrosys-lzfse"}


def digest(path):
    with path.open("rb") as stream:
        import hashlib
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unpack(cache, root, row):
    name = row["id"]
    archive = cache / (name + ".tar.gz")
    if digest(archive) != row["sha256"]:
        raise ValueError("wrong archive " + name)
    directory = root / name
    directory.mkdir()
    total = 0
    with tarfile.open(archive, "r|gz") as tar:
        for item in tar:
            if not item.isfile():
                continue
            rel = Path(item.name.partition("/")[2])
            # The Keramics workspace includes unrelated binary fixtures.
            if name == "kerhead" and rel.suffix != ".rs" and rel.name not in (
                    "Cargo.toml", "Cargo.lock", "LICENSE", "README.md"):
                continue
            total += item.size
            if (not rel.parts or rel.is_absolute() or ".." in rel.parts
                    or total > (96 if name == "kerhead" else 64) << 20 or item.issparse()):
                raise ValueError(item.name)
            path = directory / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(item) as src, path.open("xb") as dst:
                shutil.copyfileobj(src, dst, 128 << 10)
    for f in row["source"]:
        if digest(directory / f["path"]) != f["sha256"]:
            raise ValueError("wrong source " + f["path"])
    return directory


def run(cmd, cwd, log, env=None):
    cmd = [str(x) for x in cmd]
    with log.open("ab") as output:
        print(json.dumps(cmd), flush=True)
        output.write((json.dumps(cmd) + "\n").encode())
        output.flush()
        subprocess.run(cmd, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT, check=True)
    return cmd


def version(tool):
    return subprocess.check_output([tool, "--version"], text=True).splitlines()[0]


def c_build(src, dest, row, cc, status):
    name = row["id"]
    key = name + ("-status" if status else "") + "-" + cc
    exe = dest / key
    sub = "csrc" if name in ("crush", "crushhead") else "src"
    if name == "crushhead":
        src = src / "crates/crushlzfse"
    flags = ["-std=gnu11", "-O3", "-march=native", "-DNDEBUG", "-flto", "-fno-strict-aliasing"]
    if cc == "clang":
        flags += ["-fuse-ld=lld"]
    if name == "zazz":
        flags += ["-DZAZZ", "-Iinclude", "-pthread"]
        objects = sorted(p.relative_to(src) for p in (src / sub).glob("*.c"))
    else:
        if status:
            flags += ["-DEX_STATUS"]
        objects = [f"{sub}/{f}.c" for f in ("lzfse_decode", "lzfse_decode_base",
                                             "lzfse_fse", "lzvn_decode_base")]
    cmd = run([cc, *flags, "-I" + sub, HERE / "driver.c", *objects, "-o", exe],
              src, dest / (key + ".log"))
    return dict(key=key, compiler=version(cc), command=cmd, binary=digest(exe),
                adapter=digest(HERE / "driver.c"))


def rust_adapter(name):
    data = (HERE / "driver.rs").read_bytes()
    if name in EXTRA:
        data += b"\n" + (HERE / "extra.rs").read_bytes()
    if name in KER:
        data += b"\n" + (HERE / "keramics.rs").read_bytes()
    return data


def cargo_lock(name):
    lock = "fork" if name in FORKS else "crush" if name == "crushhead" else name
    return HERE / "locks" / (lock + ".lock")


def rust_build(src, dest, row, cc=None):
    name = row["id"]
    tag = name + ("-" + cc if cc else "")
    key = "nabil-comments-rustc" if name == "nabil" else tag + "-rustc"
    work = dest / (tag + "-app")
    work.mkdir()
    package = (RUST | EXTRA | OTHER)[name]
    feature = {"lzfse_rust": "rust", "ferrosys-lzfse": "ferro",
               "crushlzfse": "crush", "compcol": "compcol", "keramics-compression": "ker"}[package]
    sub = {"crushhead": "/crates/crushlzfse", "kerhead": "/keramics-compression"}.get(name, "")
    relative = "../sources/" + name + sub
    options = ', default-features = false, features = ["lzfse"]' if name == "compcol" else ""
    features = "crush = []\ncompcol = []\n" if name in EXTRA else ""
    if name in OTHER:
        features = "ker = []\n"
    config = f"""[package]
name = "lbt"
version = "0.1.0"
edition = "2024"

[features]
rust = []
ferro = []
{features}
[dependencies]
{package} = {{path = "{relative}"{options}}}

[[bin]]
name = "lbt"
path = "driver.rs"

[profile.release]
opt-level = 3
lto = "fat"
codegen-units = 1
strip = false
"""
    (work / "Cargo.toml").write_text(config)
    (work / "driver.rs").write_bytes(rust_adapter(name))
    env = os.environ.copy()
    for var in ("CARGO_ENCODED_RUSTFLAGS", "RUSTC_WRAPPER", "RUSTC_WORKSPACE_WRAPPER"):
        env.pop(var, None)
    env["CARGO_TARGET_DIR"] = str(work / "target")
    env["RUSTFLAGS"] = "-C target-cpu=native -C embed-bitcode=yes"
    extra = additional.repair_comments(src, dest) if name == "nabil" else {}
    link = []
    if cc:
        flags = "-O3 -flto -march=native -DNDEBUG"
        env.update(CC=cc, AR="gcc-ar" if cc == "gcc" else "llvm-ar", CFLAGS=flags,
                   CRUSHLZ_SIMD_PORTABLE="1", CC_ENABLE_DEBUG_OUTPUT="1")
        # The stock build script otherwise appends -march=x86-64-v3.
        env["RUSTFLAGS"] += " -C linker=" + cc
        if cc == "clang":
            env["RUSTFLAGS"] += " -C link-arg=-fuse-ld=lld"
        else:
            # rustc's bundled rlib omits slim GCC LTO symbols from its
            # archive index. Resolve them through the original gcc-ar index.
            # Apply only to the final binary. The build script itself
            # must link before it can compile that archive.
            link = ["--", "-C", "link-arg=-lcrushlzfse_c", "-C", "link-arg=-flto",
                    "-C", "link-arg=-O3", "-C", "link-arg=-march=native"]
        extra.update(cc=version(cc), cflags=flags, archive_tool=env["AR"], portable="1")
    log = dest / (key + ".log")
    shutil.copyfile(cargo_lock(name), work / "Cargo.lock")
    cmd = run(["cargo", "rustc" if link else "build", "--frozen", "--release",
               "--features", feature, "-vv", *link],
              work, log, env)
    exe = dest / key
    shutil.copy2(work / "target/release/lbt", exe)
    return dict(key=key, compiler=version("rustc"), cargo=version("cargo"), command=cmd, **extra,
                flags=env["RUSTFLAGS"], lock=digest(work / "Cargo.lock"), binary=digest(exe),
                adapter=digest(work / "driver.rs"), config=sha256(config.encode()).hexdigest())


def configurations(extended, field):
    c_families = C_FAMILIES + (("crushhead",) if extended or field else ())
    for name in c_families:
        for cc in ("gcc", "clang"):
            yield name, cc, False
            if name == "ex":
                yield name, cc, True
    for name in RUST:
        yield name, None, None
    if extended or field:
        yield "compcol", None, None
        for name in ("crush", "crushhead"):
            for cc in ("gcc", "clang"):
                yield name, cc, None
    if field:
        for name in OTHER:
            yield name, None, None
        for cc in ("gcc", "clang"):
            yield "seven", cc, False


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("dest", type=Path)
    panel.panel_args(parser)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the rattle gate")
    dest = args.dest.resolve()
    dest.mkdir()
    (dest / "sources").mkdir()
    rows = {row["id"]: row for row in json.loads(LOCK.read_text())["records"]}
    tasks = list(configurations(args.extended, args.field))
    sources = {name: unpack(args.cache, dest / "sources", rows[name])
               for name in sorted({task[0] for task in tasks})}
    failed = []
    completed = set()
    with (dest / "builds.jsonl").open("x") as output:
        for name, cc, status in tasks:
            row = rows[name]
            try:
                if name == "seven":
                    info = additional.seven_build(sources[name], dest, cc, run, version, digest)
                elif status is not None:
                    info = c_build(sources[name], dest, row, cc, status)
                else:
                    info = rust_build(sources[name], dest, row, cc)
            except subprocess.CalledProcessError as err:
                failed.append((name, cc, status, err.returncode))
                continue
            completed.add(info["key"])
            print(json.dumps(dict(**info, source=name, archive=row["sha256"],
                                  revision=row["revision"]), sort_keys=True), file=output, flush=True)
    if failed:
        raise SystemExit(f"failed builds: {failed}")
    if completed != panel.native_set(args) or len(completed) != len(tasks):
        raise SystemExit("wrong native build inventory")
    print(len(tasks), "builds complete")


if __name__ == "__main__":
    main()
