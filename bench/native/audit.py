"""Extract and check the optimized driver loops for the pinned x86-64 builds."""

from collections import deque
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from bench.requests import digest
from bench.native import additional, panel
from bench.native.build import LOCK, cargo_lock, rust_adapter
from checks.audit import require

HERE = Path(__file__).resolve().parent


def parse(text):
    result = {}
    for line in text.splitlines():
        m = re.match(r"^\s*([0-9a-f]+):\s+(\S.*)$", line)
        if m:
            result[int(m[1], 16)] = " ".join(m[2].split())
    return result


def path(ops, start, end):
    """Return a branch witness through straight-line code without any other calls."""
    following = dict(zip(ops, list(ops)[1:]))
    pending = deque([(start, [])])
    seen = set()
    while pending:
        i, jumps = pending.popleft()
        if i == end:
            return [hex(x) for x in jumps]
        if i in seen or i not in following:
            continue
        seen.add(i)
        ins = ops[i].split()
        if ins[0].startswith("j"):
            if re.fullmatch("[a-f0-9]+", ins[1]):
                pending.append((int(ins[1], 16), jumps + [i]))
            if ins[0] == "jmp":
                continue
        if i != start and ins[0] in {"call", "ret", "ud2", "int3"}:
            continue
        pending.append((following[i], jumps))
    raise ValueError(f"no direct route from {start:x} to {end:x}")


def inspect(name, text):
    ops = parse(text)
    addr, code = list(ops), list(ops.values())
    rust = name.endswith("-rustc")
    gcc = name.endswith("-gcc")
    clocks = [i for i, op in ops.items() if op.startswith("call ") and "<clock_gettime@" in op]
    stamps = clocks if rust else [i for i, op in ops.items() if op.endswith(" <stamp>") and op.startswith("call ")]
    decodes = [i for i, op in ops.items() if re.match(r"call [0-9a-f]+ <(?:lbt::)?decode>$", op)]
    require(len(clocks) == (2 if rust else 1) and len(stamps) == (2 if rust else 3), name)
    for i in clocks:
        pos = addr.index(i)
        require("mov edi,0x1" in code[pos-10:pos], "expected monotonic clock")
    require(len(decodes) == (2 if gcc else 4), "inspect warmup sites " + name)
    if gcc:
        pos = addr.index(decodes[0])
        require("cmp rbx,0x3" in code[pos:pos+9], "warmup count changed")
    timed = decodes[-1]
    end = stamps[1] if gcc else stamps[-1]
    start = stamps[0]
    pos = addr.index(timed)
    stride = "0x28" if rust else "0x18"
    stores = [j for j in range(pos+1, pos+4) if re.fullmatch(r"mov QWORD PTR \[r[^]]+\],rax", code[j])]
    require(len(stores) == 1 and "[rsp" not in code[stores[0]], "missing per-slot result")
    blank_op = ("mov QWORD PTR [rax+0x20],rsi" if rust else
                "mov QWORD PTR [rax+0x8],rcx" if gcc else "mov QWORD PTR [rax],rsi")
    blank = [i for i, op in ops.items() if op == blank_op and start < i < start + 512]
    require(len(blank) == 1, "inspect blank status write " + name)
    loops = {}
    for key, call in [("real", timed), ("blank", blank[0])]:
        k = addr.index(call)
        branches = [j for j in range(k+1, k+9) if re.match(r"(jne|jb) [0-9a-f]+ ", code[j])]
        require(branches, f"{name} {key} loop lost back edge")
        j = branches[0]
        head = int(code[j].split()[1], 16)
        require(call - 96 <= head < call and
                any(re.fullmatch(r"add \w+," + stride, op) for op in code[k:j]),
                f"{name} {key} inspect loop")
        loops[key] = dict(start_jumps=path(ops, start, head), end_jumps=path(ops, addr[j+1], end),
                          body=[f"{addr[i]:x} {code[i]}" for i in range(addr.index(head), j+1)])
    return dict(clock="CLOCK_MONOTONIC via glibc", calls=list(map(hex, decodes)),
                start=hex(start), end=hex(end), loops=loops)


def c_binding(exe, text):
    """Follow the Rust shim's indirect call through the executable's relocation."""
    body = text.split("<lbt::decode>:\n", 1)[1].split("\n\n", 1)[0]
    slot, = re.findall(r"call\s+QWORD PTR \[rip[^]]+\]\s+# ([0-9a-f]+) ", body)
    relocations = subprocess.check_output(["readelf", "-Wr", exe], text=True)
    target, = re.findall(rf"^0*{slot}\s+\w+\s+R_X86_64_RELATIVE\s+([0-9a-f]+)$",
                         relocations, re.MULTILINE)
    require(re.search(rf"^0*{target} <crushlzfse_decode_buffer>:$", text, re.MULTILINE),
            "Rust wrapper calls a different C function")
    return dict(slot=slot, target=target, symbol="crushlzfse_decode_buffer")


def check_source(native, row, sources):
    name = row["key"]
    src = row["source"]
    require(name in panel.FIELD and src == name.split("-", 1)[0], f"{name}: source ID")
    require(row["archive"] == sources[src]["sha256"] and
            row["revision"] == sources[src]["revision"], f"{name}: source revision")
    if src == "seven":
        work = native / (name + "-app")
        driver = additional.seven_driver().encode()
        require((work / "driver.c").read_bytes() == driver and
                digest(work / "seven.cpp") == digest(HERE / "seven.cpp") == row["bridge"],
                f"{name}: 7-Zip driver")
    elif name.endswith("-rustc"):
        work = native / ((src if src == "nabil" else name.removesuffix("-rustc")) + "-app")
        driver = rust_adapter(src)
        require((work / "driver.rs").read_bytes() == driver and
                digest(work / "Cargo.lock") == digest(cargo_lock(src)) == row["lock"] and
                digest(work / "Cargo.toml") == row["config"], f"{name}: Rust build")
        if src == "nabil":
            require(row["original"] == additional.ORIGINAL and
                    digest(native / "restore-comments.diff") == additional.PATCH == row["patch"] and
                    digest(native / "sources/nabil/src/ring/object.rs") ==
                    additional.REPAIRED == row["modified"], "unexpected change to Nabil")
    else:
        driver = (HERE / "driver.c").read_bytes()
    require(sha256(driver).hexdigest() == row["adapter"], f"{name}: driver")


def main(native, out):
    require(os.environ.get("COORD_GATE_ACTIVE") == "1", "use the rattle profile")
    out.mkdir()
    records = {}
    sources = {row["id"]: row for row in json.loads(LOCK.read_bytes())["records"]}
    for line in (native / "builds.jsonl").read_text().splitlines():
        row = json.loads(line)
        name = row["key"]
        require(re.fullmatch("[a-z0-9-]+", name) and name not in records, "configuration id")
        check_source(native, row, sources)
        exe = native / name
        require(row["binary"] == digest(exe), name)
        asm = out / (name + ".asm")
        with asm.open("xb") as f:
            subprocess.run(["objdump", "-Cd", "-Mintel", "--no-show-raw-insn", exe], stdout=f, check=True)
        text = asm.read_text()
        records[name] = dict(binary=row["binary"], assembly=digest(asm), **inspect(name, text))
        if name.endswith("-rustc") and row["source"] in ("crush", "crushhead"):
            records[name]["binding"] = c_binding(exe, text)
        print("Checked", name, flush=True)
    require(set(records) in (panel.NATIVE, panel.EXTENDED, panel.FIELD), "incomplete native panel")
    with (out / "actions.json").open("x") as f:
        print(json.dumps(records, sort_keys=True, indent=2), file=f)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
