"""Check the Rust callers with allocation guards in disposable, untimed copies."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from bench.development import locked_inputs, pin
from bench.requests import Mode, digest, packet, verify
from bench.reserved.prepare import request
from bench.reserved.validator_controls import change

# Use the original allocation pointer for guard access. The returned Vec sees
# exactly the requested size. The driver constructs slots on a single thread.
ALLOC = """
static LAST: std::sync::atomic::AtomicPtr<u8> =
    std::sync::atomic::AtomicPtr::new(std::ptr::null_mut());
unsafe impl GlobalAlloc for Allocator {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let pad = layout.align().max(64);
        let Some(bytes) = layout.size().checked_add(pad).and_then(|n| n.checked_add(64))
            else { return std::ptr::null_mut(); };
        let mut p = std::ptr::null_mut();
        // SAFETY: pad is a power of two. posix_memalign returns a writable block of the requested size.
        unsafe {
            if posix_memalign(&mut p, pad, bytes) != 0 { return std::ptr::null_mut(); }
            let data = p.cast::<u8>().add(pad);
            data.sub(64).write_bytes(0xda, 64);
            data.add(layout.size()).write_bytes(0xda, 64);
            if RESERVING.load(Ordering::Relaxed) { LAST.store(data, Ordering::Relaxed); }
            data
        }
    }
    unsafe fn dealloc(&self, p: *mut u8, layout: Layout) {
        // SAFETY: alloc placed the returned pointer exactly one pad past the base.
        unsafe { free(p.sub(layout.align().max(64)).cast()) }
    }
}
"""


def instrument(path):
    src = path.read_text()
    src = src[:src.index("unsafe impl GlobalAlloc")] + ALLOC + src[src.index("struct Slot {"):]
    path.write_text(change(src, [
        ("struct Slot {", "struct Slot {\n    original: *mut u8,"),
        ("let address = buf.as_ptr().addr();", """
        let original = LAST.swap(std::ptr::null_mut(), Ordering::Relaxed);
        assert_eq!(original, buf.as_mut_ptr());
        let address = buf.as_ptr().addr();"""),
        ("Self {\n            buf,", "Self {\n            original,\n            buf,"),
        ("&& self.buf.capacity() == cap", """&& self.buf.capacity() == cap
            // SAFETY: the caller checks the original allocation and capacity
            // first. These two guard regions are outside the Vec's elements.
            && unsafe {
                std::slice::from_raw_parts(self.original.sub(64),64) == [0xda;64]
                && std::slice::from_raw_parts(self.original.add(cap),64) == [0xda;64]
            }"""),
        ("let before = if mode == VERIFY { 0 } else { stamp() };", """
    if mode != VERIFY || count != 3 { return Err(3); }
    // SAFETY: alter a byte in a known guard before any possible reallocation.
    match std::env::var("LBT_CONTROL").unwrap().as_str() {
        "left" => unsafe { out[1].original.sub(1).write(0); }
        "right" => unsafe { out[1].original.add(cap).write(0); }
        "clean" => {}
        _ => return Err(3),
    }
    let before = 0;"""),
    ]))


def build(base, out):
    native = base / "full-native-1"
    (out / "sources").symlink_to(native / "sources")
    (out / "src").symlink_to(base / "remaining/src")
    for name, feature in (("rust", "rust"), ("crushhead-clang", "crush"),
                          ("kerhead", "ker"), ("ferro1", "ferro"), ("compcol", "compcol"),
                          ("rust/debar", None), ("rust/apfs_mac", None),
                          ("rust/rushido", None), ("ruvm", None)):
        if feature:
            original, filename = native / (name+"-app"), "driver.rs"
        elif name == "ruvm":
            original, filename = base / "hidden-embed-2", "ruvm-rustc.rs"
        else:
            original, filename = base / "remaining" / name, "main.rs"
        work = out / name
        work.mkdir(parents=True)
        for file in original.iterdir():
            if file.suffix == ".rs" or file.name in ("Cargo.lock", "Cargo.toml"):
                shutil.copyfile(file, work / file.name)
        instrument(work / filename)
        if (work / "Cargo.toml").is_file():
            flags = "-C target-cpu=native -C embed-bitcode=yes"
            env = dict(os.environ, CARGO_TARGET_DIR=str(work / "target"), RUSTFLAGS=flags)
            cmd = ["cargo", "build", "--frozen", "--release", "-j2"]
            if feature:
                cmd.extend(["--features", feature])
            if feature == "crush":
                env["CC"] = "clang"
                env["CFLAGS"] = "-O3 -march=native -DNDEBUG -flto"
                env["RUSTFLAGS"] += " -C linker=clang -C link-arg=-fuse-ld=lld"
            subprocess.run(cmd, cwd=work, check=True, env=env)
            exe = work / "target/release" / ("lbt" if feature else "debar-bench")
        else:
            exe = work / "checked"
            subprocess.run(["rustc", "--edition=2024", "--crate-name=lbt", "-Copt-level=3",
                            "-Ctarget-cpu=native", "-Clto=fat", "-Cembed-bitcode=yes",
                            "-Ccodegen-units=1", filename, "-o", exe], cwd=work, check=True)
        yield name, exe


def check(base, out):
    names, files, records, *_ = locked_inputs()
    blob = request(base, files, records, names[0], Mode.VERIFY)
    size = records[names[0]]["raw_bytes"]
    blob = packet(blob[24:-size], blob[-size:], count=3)
    results = {}
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        for name, exe in build(base, out):
            for fault in ("clean", "left", "right"):
                os.environ["LBT_CONTROL"] = fault
                verify(exe, Path(tmp)/"request", blob, 0 if fault == "clean" else 4)
            results[name] = digest(exe)
            print(name, "passed clean and detected both guard changes", flush=True)
    pin(out / "results.json", {"checked": results, "family": names[0], "slot": 1})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the project gate")
    args.out.mkdir()
    check(args.base.resolve(), args.out.resolve())
