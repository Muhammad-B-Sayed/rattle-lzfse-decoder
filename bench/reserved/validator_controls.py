"""Build disposable fault controls for the extra Go, managed and vector validators."""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
import tempfile

from bench.development import load, locked_inputs, pin
from bench.remaining.native import driver
from bench.requests import Mode, digest, packet, validate
from bench.reserved.prepare import request
from bench.secondary.apfs import adapter


# Execute normal warmups and both adjacent calls. Only slot 1 changes. The
# skipped byte retains the original complement pattern. Clock controls feed
# fixed timestamps to the normal interval checks and produce no timings.
GO = """
            if i == 1 && fault == "byte" {
                copy(out[i].data[:n/2], raw[:n/2])
                copy(out[i].data[n/2+1:], raw[n/2+1:])
                out[i].result = n
            } else {
                out[i].result = decode(out[i].data, input.data)
                if i == 1 && fault == "count" { out[i].result = n-1 }
                if i == 1 && fault == "guard" { out[i].base[out[i].start+capacity] = 0 }
            }
"""
KT = """
        for (i in 0 until count) {
            val s = out[i]
            if (i == 1 && fault == "byte") {
                raw.copyInto(s.data, s.start, 0, n/2)
                raw.copyInto(s.data, s.start+n/2+1, n/2+1, n)
                results[i] = n
            } else {
                results[i] = decode(input, s)
                if (i == 1 && fault == "count") results[i] = n-1
                if (i == 1 && fault == "guard") s.data[s.start-1] = 0
            }
        }
"""
CS = """
            for (int i=0; i<count; i++) {
                var s = outputs[i];
                if (i == 1 && fault == "byte") {
                    raw[..(n/2)].CopyTo(s.View);
                    raw[(n/2+1)..].CopyTo(s.View[(n/2+1)..]);
                    s.Result = n;
                } else {
                    s.Result = Decode(source, s);
                    if (i == 1 && fault == "count") s.Result = n-1;
                    if (i == 1 && fault == "guard") s.Data[s.Start+s.Size] = 0;
                }
            }
"""
IOS = """
            if (i == 1 && !strcmp(fault, "byte")) {
                memcpy(out[i].data, raw, n/2);
                memcpy(out[i].data+n/2+1, raw+n/2+1, n-n/2-1);
                shrink_slot(out[i].base, n);
                out[i].observed = n;
            } else {
                out[i].observed = decode(out[i].base, input.data, size, out[i].data, cap);
                if (i == 1 && !strcmp(fault, "count")) out[i].observed = n-1;
                if (i == 1 && !strcmp(fault, "guard")) change_guard(cap);
            }
"""
# The checked build reserves red zones outside vector capacity. Track the
# original allocation separately so a delete also works on a moved vector.
GUARDS = """
#include <cstring>
static unsigned char *allocations[4];
static int used;
extern "C" void shrink_slot(void *slot, size_t n) {
    static_cast<ipa::Bytes *>(slot)->resize(n);
}
extern "C" void change_guard(size_t n) { allocations[1][64+n] = 0; }
static bool intact(const uint8_t *ptr, size_t n) {
    for (auto p: allocations) if (p && p+64 == ptr) {
        for (size_t i=0; i<64; ++i)
            if (p[i]!=0xda || p[n+64+i]!=0xda) return false;
        return true;
    }
    return false;
}
static void release(void *ptr) {
    for (auto &p: allocations) if (p && p+64 == ptr) {
        std::free(p); p = nullptr; return;
    }
    std::free(ptr);
}
"""


def change(text, pairs):
    for old, new in pairs:
        if text.count(old) != 1:
            raise ValueError("changed control insertion point: " + old)
        text = text.replace(old, new)
    return text


def build_go(base, out):
    cache = base / "hidden-go-1"
    tool = cache / "modules/golang.org/toolchain@v0.0.1-go1.27.1.linux-amd64/bin/go"
    env = dict(os.environ, GOAMD64="v4", CGO_ENABLED="0", GOWORK="off", GOFLAGS="",
               GOCACHE=str(cache / "build-cache"), GOPROXY="off", GOTOOLCHAIN="local",
               GOMAXPROCS="2", GOMODCACHE=str(cache / "modules"))
    code = Path("bench/secondary/go/main.go").read_text()
    for name, suffix in [("apfs", "1"), ("apfs3", "apfs3"), ("hfsplus", "hfsplus")]:
        original = base / ("hidden-go-" + suffix)
        source = adapter(code, name)
        if sha256(source.encode()).hexdigest() != load(original / "build.json")["adapter"]:
            raise ValueError("changed Go driver")
        folder = out / name
        folder.mkdir()
        for child in original.iterdir():
            if child.name in {"go.mod", "pkg", "internal", "lzvn", "lzfse"}:
                (folder / child.name).symlink_to(child)
        text = change(source, [
            ("var before time.Time", 'fault := os.Getenv("LBT_CONTROL")\nvar before time.Time'),
            ("out[i].result = decode(out[i].data, input.data)", GO),
            ("before = time.Now()", "before = time.Unix(1, 0)"),
            ("elapsed = time.Since(before).Nanoseconds()",
             'elapsed = before.Sub(before).Nanoseconds()\nif fault == "reverse" { elapsed = -1 }'),
        ])
        (folder / "main.go").write_text(text)
        subprocess.run([tool, "build", "-trimpath", "-buildvcs=false", "-mod=readonly",
                        "-o", out / "bin" / (name+"-go"), "main.go"], cwd=folder, check=True, env=env)


def build_others(base, out):
    work = base / "remaining"
    for entry in ("deps", "src", "java.path"):
        (out / entry).symlink_to(work / entry)
    folder = out / "bench/remaining"
    folder.mkdir(parents=True)
    src = Path("bench/remaining").resolve()
    kt = change((src / "Mach.kt").read_text(), [
        ("val begin = if (mode != 0) stamp() else 0L",
         'val fault = System.getenv("LBT_CONTROL")\n    val begin = 100L'),
        ("for (i in 0 until count) results[i] = decode(input,out[i])", KT),
        ("stamp()-begin", '(if (fault == "reverse") 99L else 100L)-begin'),
    ])
    cs = change((src / "Managed.cs").read_text(), [
        ("long begin = mode == 0 ? 0 : Stopwatch.GetTimestamp();",
         'var fault = Environment.GetEnvironmentVariable("LBT_CONTROL");\n        long begin = 100;'),
        ("for (int i=0; i<count; i++) outputs[i].Result = Decode(source, outputs[i]);", CS),
        ("Stopwatch.GetTimestamp() - begin", '(fault == "reverse" ? 99 : 100) - begin'),
    ])
    (folder / "Mach.kt").write_text(kt)
    (folder / "Managed.cs").write_text(cs)
    for name in ("hashido", "workbench", "machlator"):
        subprocess.run(["bash", src / "build_managed.sh", out, name], cwd=out, check=True)
    cpp = change((src / "ios.cpp").read_text(), [
        ("static bool reserving;", GUARDS+"\nstatic volatile bool reserving;"),
        ("if (!posix_memalign(&p, 64, n)) return p;", """if (used < 4 && !posix_memalign(&p, 64, n+128)) {
            std::memset(p, 0xda, n+128);
            allocations[used++] = static_cast<unsigned char *>(p);
            return static_cast<unsigned char *>(p)+64;
        }"""),
        ("return v.data() == original && v.capacity() == cap && v.size() == n;",
         "return intact(original,cap) && v.data() == original && v.capacity() == cap && v.size() == n;"),
    ]).replace("{ std::free(p); }", "{ release(p); }")
    (folder / "ios.cpp").write_text(cpp)
    c = change(driver("ios"), [
        ("int main(int argc", "extern void shrink_slot(void *,size_t);\n"
            "extern void change_guard(size_t);\nint main(int argc"),
        ("uint64_t start = mode == VERIFY ? 0 : stamp();",
         'const char *fault = getenv("LBT_CONTROL");\n    uint64_t start = 100;'),
        ("out[i].observed = decode(out[i].base, input.data, size, out[i].data, cap);", IOS),
        ("uint64_t end = mode == VERIFY ? 0 : stamp();",
         'uint64_t end = !strcmp(fault, "reverse") ? 99 : 100;'),
    ])
    if (work / "bin/ios.c").read_text() != driver("ios") + "\n":
        raise ValueError("different vector adapter")
    (folder / "native.py").write_text("print(" + repr(c) + ")\n")
    subprocess.run(["bash", src / "build_native.sh", out, "ios"], cwd=out, check=True)


def verify(base, out):
    names, files, records, *_ = locked_inputs()
    programs = ("apfs-go", "apfs3-go", "hfsplus-go", "ios-clang", "ios-gcc",
                "hashido", "workbench", "machlator")
    original = request(base, files, records, names[0], Mode.VERIFY)
    n = records[names[0]]["raw_bytes"]
    samples = []
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        path = Path(tmp) / "request"
        for name in programs:
            for fault, status in (("clean", 0), ("byte", 4), ("count", 4), ("guard", 4),
                                  ("zero", 5), ("reverse", 5)):
                # Fixed timestamps in the disposable copies. Real decodes use no timer.
                mode = Mode.VERIFY if status != 5 else Mode.WARM
                blob = packet(original[24:-n], original[-n:], count=3, mode=mode)
                path.write_bytes(blob)
                run = subprocess.run([out / "bin" / name, path], capture_output=True,
                                     env=dict(os.environ, LBT_CONTROL=fault), timeout=60)
                if (run.returncode != status or run.stderr or (status and run.stdout)
                        or digest(path) != sha256(blob).hexdigest()):
                    raise ValueError((name, fault, run.returncode, run.stderr[:128]))
                if not status:
                    validate(run.stdout, blob)
                samples.append(dict(key=name, control=fault, exit=status, packet=digest(path)))
            print(name, "passed all six controls", flush=True)
    pin(out / "results.json", dict(family=names[0], slot=1, byte=n//2, original_length=n,
                                  controls=samples, binaries={f.name:digest(f) for f in (out/"bin").iterdir()}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the project gate")
    root = args.out.resolve()
    root.mkdir()
    (root / "bin").mkdir()
    build_go(args.base.resolve(), root)
    build_others(args.base.resolve(), root)
    verify(args.base.resolve(), root)
