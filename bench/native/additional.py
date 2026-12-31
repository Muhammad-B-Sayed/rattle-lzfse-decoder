"""Source preparation and 7-Zip adapter for the full development panel."""

import difflib
from hashlib import sha256
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
ORIGINAL = "f31395f752346a8b9f64506096debf57feed70421bea5008f07d20ff381c46cd"
REPAIRED = "9931f6ca5cd63e38dcf28f4952fad257461146c280db5bd09de6b8f8c1e8cfa2"
PATCH = "59c20a390d9421fbf1ee8829cdfed16ae7089c9ec7146be7941fa2063c847351"


def repair_comments(src, dest):
    """The pinned fork has five literal diff markers in Rust documentation."""
    path = src / "src/ring/object.rs"
    original = path.read_bytes()
    if sha256(original).hexdigest() != ORIGINAL:
        raise ValueError("unexpected Nabil source")
    lines = original.splitlines(keepends=True)
    for i in range(19, 24):
        if not lines[i].startswith(b"+    ///"):
            raise ValueError("unexpected documentation marker")
        lines[i] = lines[i][1:]
    fixed = b"".join(lines)
    patch = "".join(difflib.unified_diff(
        original.decode().splitlines(True), fixed.decode().splitlines(True),
        "a/src/ring/object.rs", "b/src/ring/object.rs")).encode()
    if sha256(fixed).hexdigest() != REPAIRED or sha256(patch).hexdigest() != PATCH:
        raise ValueError("unexpected Nabil patch")
    (dest / "restore-comments.diff").write_bytes(patch)
    path.write_bytes(fixed)
    return dict(original=ORIGINAL, modified=REPAIRED, patch=PATCH)


def seven_driver():
    """Use the same request, timing and output checks as the other C drivers."""
    driver = (HERE / "driver.c").read_text()
    return driver[:driver.index("#if defined(ZAZZ)")] + """
typedef struct Context Context;
Context *prepare(void);
void release(Context *);
size_t decode(Context *, const uint8_t *, size_t, uint8_t *, size_t);

""" + driver[driver.index("enum { VERIFY"):]


def seven_build(src, dest, cc, run, version, digest):
    key = "seven-" + cc
    cxx = {"gcc": "g++", "clang": "clang++"}[cc]
    work = dest / (key + "-app")
    work.mkdir()
    (work / "driver.c").write_text(seven_driver())
    shutil.copyfile(HERE / "seven.cpp", work / "seven.cpp")
    log = dest / (key + ".log")
    flags = ["-O3", "-flto", "-march=native", "-DNDEBUG", "-fno-strict-aliasing",
             "-D_FILE_OFFSET_BITS=64", "-D_LARGEFILE_SOURCE", "-fPIC", "-I" + str(src)]
    units = ["Common/InBuffer", "Common/OutBuffer", "Common/StreamObjects", "Common/StreamUtils",
             "Compress/LzfseDecoder", "Compress/LzOutWindow"]
    files = [src / "CPP/7zip" / (unit + ".cpp") for unit in units]
    objects, compile_commands = [], []
    for path in (work / "driver.c", src / "C/Alloc.c", src / "C/CpuArch.c"):
        obj = work / (path.stem + ".o")
        compile_commands.append(run([cc, *flags, "-std=gnu11", "-c", path, "-o", obj], work, log))
        objects.append(obj)
    exe = dest / key
    link = ["-fuse-ld=lld"] if cc == "clang" else []
    cmd = run([cxx, *flags, *link, "-std=c++17", work / "seven.cpp", *files, *objects,
               "-o", exe], work, log)
    return dict(key=key, compiler=version(cxx), cc=version(cc), command=cmd,
                compile_commands=compile_commands, binary=digest(exe),
                adapter=digest(work / "driver.c"), bridge=digest(work / "seven.cpp"))
