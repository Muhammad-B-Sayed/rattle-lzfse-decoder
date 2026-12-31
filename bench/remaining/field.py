"""Add the ten follow-up leads to the complete, unmodified development schedule."""

import argparse
import contextlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

from bench.development import load, pin
from bench.requests import digest
from bench.secondary import extended
from bench.secondary.audit import native
from bench.secondary.crosscheck import check as replay_all
from bench.secondary.history import check_history
from bench.smoke import check as smoke

NAMES = {
    "rushido": "Rushido",
    "debar": "Debar",
    "apfs_mac": "apfs-mac",
    "hashido": "Hashido",
    "workbench": "CompressionWorkbench",
    "machlator": "Machlator",
    "pascal": "FreePascalOS",
    "granny-gcc": "Granny Smith",
    "granny-clang": "Granny Smith",
    "ios-gcc": "iOSStore",
    "ios-clang": "iOSStore",
    "orbis-clang": "Orbiscrude",
    "orbis-relaxed-gcc": "Orbiscrude",
}
PROJECT = Path(__file__).parent
ANCILLARY = (
    "bin/mach.jar",
    "bin/hashido.dll",
    "bin/hashido.runtimeconfig.json",
    "bin/workbench.dll",
    "bin/workbench.runtimeconfig.json",
    "pascal/libport.so",
    "deps/kotlin-stdlib.jar",
    "deps/deps.sha256",
)
OLD_DIRS = (
    "hidden-cpp-3",
    "hidden-embed-2",
    "hidden-embed-4",
    "hidden-go-1",
    "hidden-go-hfsplus",
    "hidden-go-apfs3",
    "hidden-native/swift",
)


def inventory(args):
    base, work = args.base, args.work
    args.raw, args.packets = base / "sources", base / "apple-pool"
    args.native = base / "full-native-1"
    args.add = [base / p for p in OLD_DIRS]
    families, files, records, drivers, meta = extended.inventory(args)
    extended.resolved(base / "expanded-90b", meta)
    if len(drivers) != 55:
        raise ValueError("previous family missing")
    failed = load(work / "orbischeck/qualified.json")["programs"]["orbis-gcc"]
    if (
        sorted(failed["errors"]) != sorted(files)
        or digest(work / "bin/orbis-gcc") != failed["binary"]
    ):
        raise ValueError("different initial GCC result")
    meta["orbis_gcc"] = {"binary": failed["binary"], "failed": len(failed["errors"])}
    for key, name in NAMES.items():
        exe = work / "bin" / key
        h = digest(exe)
        drivers[key] = (exe.resolve(), h)
        meta["programs"][key] = h
        meta["groups"][key] = name
    meta["support_files"] = {p: digest(work / p) for p in ANCILLARY}
    meta["followup"] = {
        p.name: digest(p)
        for p in (
            PROJECT / "field.py",
            PROJECT / "inputs.json",
            PROJECT / "Mach.kt",
            PROJECT / "Managed.cs",
            Path("bench/secondary/crosscheck.py"),
        )
    }
    meta["scope"] = "68 builds on 33 development files only"
    return families, files, records, drivers, meta


def native_check(key, exe, folder):
    text = subprocess.check_output(
        ["objdump", "-Cd", "-Mintel", "--no-show-raw-insn", exe], text=True
    )
    listing = folder / (key + ".asm")
    listing.write_text(text)
    # Preserve original listings, with exact register and symbol choices.
    if key.startswith("ios-"):
        landmarks = {
            "ios-gcc": [
                "cmp    r11,0x3",
                "mov    QWORD PTR [r11+0x10],rax",
                "add    r11,0x18",
                "mov    QWORD PTR [rax+0x8],rcx",
                "add    rax,0x18",
            ],
            "ios-clang": [
                "mov    QWORD PTR [r14+r12*1+0x10],rax",
                "add    r12,0x18",
                "mov    QWORD PTR [r8+rcx*1+0x10],rsi",
                "add    rcx,0x18",
            ],
        }[key]
        for marker in landmarks:
            if marker not in text:
                raise ValueError(f"inspect {key} again")
        return {"listing": digest(listing), "manual_loop_review": landmarks}
    if key == "debar":
        text = text.replace("<debar_bench::decode>", "<lbt::decode>")
    if key in ("rushido", "apfs_mac", "debar"):
        key += "-rustc"
    if key == "pascal":
        key += "-gcc"
    return dict(native(key, text), listing=digest(listing))


def prepare(args, drivers, meta):
    out = args.out
    out.mkdir()
    pin(out / "inventory.json", meta)
    folder = out / "listings"
    folder.mkdir()
    new = {
        k: (*drivers[k], {"bvx1", "bvx2", "bvx$"} if k.startswith("orbis") else None)
        for k in NAMES
    }
    loops = {}
    for k in new:
        if k in ("hashido", "workbench", "machlator"):
            continue
        loops[k] = native_check(k, drivers[k][0], folder)
    with (
        tempfile.TemporaryDirectory(dir="/dev/shm") as tmp,
        (out / "formats.json").open("x") as stream,
        contextlib.redirect_stdout(stream),
    ):
        try:
            smoke(Path(tmp) / "request", new)
        except SystemExit as error:
            if error.code != 1:
                raise
    results = load(out / "formats.json")
    if set(results["programs"]) != set(new) or any(
        case == "validator" for _, case, _ in results["failures"]
    ):
        raise ValueError("negative control failed")
    for k in ("hashido", "workbench", "machlator"):
        path = (
            args.work / "controls" / (k + (".compile" if k == "machlator" else ".asm"))
        )
        text = path.read_text()
        if k == "machlator":
            required = (
                "ObjectAlignmentInBytes",
                "UseCompressedClassPointers",
                "Lzfse::block",
                "MachKt::run",
            )
        else:
            required = (
                "Driver:Decode",
                "Interop+Sys:GetTimestamp",
                "mov      dword ptr [rsi+0x18], eax",
            )
        if not all(marker in text for marker in required):
            raise ValueError("managed listing mismatch")
        loops[k] = {
            "runtime_listing": digest(path),
            "manual_loop_review": list(required),
        }
    pin(out / "loops.json", loops)
    check_history(out, {k: drivers[k] for k in NAMES})
    extended.verify(args, drivers, "qualified.json")
    pin(
        out / "ready.json",
        {
            f: digest(out / f)
            for f in (
                "inventory.json",
                "formats.json",
                "qualified.json",
                "cross-block.json",
                "loops.json",
            )
        },
    )
    print(
        "Qualified",
        len(drivers),
        "builds,",
        len(set(meta["groups"].values())),
        "families",
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "phase", choices=("prepare", "blank", "calibration", "development", "report")
    )
    for a in ("base", "field", "out"):
        p.add_argument(a, type=Path)
    p.add_argument("--through", type=int)
    args = p.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        p.error("use the host gate")
    args.work = args.base / "remaining"
    data = inventory(args)
    if args.phase == "prepare":
        prepare(args, *data[3:])
    elif args.phase == "report":
        extended.report(args, *data)
        checked = replay_all(args.out, args.raw, args.packets)
        pin(args.out / "crosscheck.json", checked)
        print(json.dumps(checked["wins_at_percent"]))
    else:
        extended.collect(args, *data)


if __name__ == "__main__":
    main()
