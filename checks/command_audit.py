"""Verify the packed fallback reader, assembly entry and ordered stores."""

import re
import subprocess
from hashlib import sha256

from checks.audit import require

ENTRY = "lmd::driver::prefix"
CODE = ENTRY + "::asm-code"
GPR64 = r"r(?:[a-d]x|[sd]i|[bs]p|[89]|1[0-5])"
# This exact function passed all four unit tests, the proof, and the replay of
# 9,018,098 commands. It contains only local branches and no address constants.
SIZE = 704
DIGEST = "862d399e138cf1373a5d17b8af2aa6aa91956a86f27aa7951b03f0db92254817"
STORES = [f"vmovups YMMWORD PTR [r8+{reg}*1],ymm14" for reg in ("rcx", "rbp", "r11")]
STORES.append("mov QWORD PTR [rcx+0x40],rax")


def read_code(binary):
    listing = subprocess.check_output(
        ["objdump", "--disassemble=" + CODE, "-M", "intel", "--insn-width=16", binary],
        text=True,
    )
    blob = bytearray()
    start = None
    for line in listing.splitlines():
        if not re.match(r"^\s*[0-9a-f]+:\t", line):
            continue
        loc, raw, _ = line.strip().split("\t")
        pc = int(loc.rstrip(":"), 16)
        if start is None:
            start = pc
        require(pc == start + len(blob), "noncontiguous command code")
        blob.extend(bytes.fromhex(raw))
    require(
        len(blob) == SIZE and sha256(blob).hexdigest() == DIGEST,
        "command instructions differ from the proved replay function",
    )


def wrapper(bodies):
    target = bodies[CODE][0][0]
    fail = bodies["_overflow"][0][0]
    expected = [
        "sub rsp,0x28",
        "cmp rsp,r15",
        f"jl {fail} <_overflow>",
        "mov r11,QWORD PTR [rsp+0x30]",
        "mov r10,QWORD PTR [rsp+0x38]",
        "mov rax,QWORD PTR [rsp+0x40]",
        "mov QWORD PTR [rsp],r11",
        "mov QWORD PTR [rsp+0x8],r10",
        "mov QWORD PTR [rsp+0x10],rax",
        f"call {target} <{CODE}>",
        "add rsp,0x28",
        "ret",
    ]
    ops = [op for _, op in bodies[ENTRY]]
    require(
        ops[: len(expected)] == expected and all(op == "int3" for op in ops[len(expected) :]),
        "wrong stack layout for the command loop",
    )
    return bodies[ENTRY][: len(expected)]


def sites(body):
    found = []
    for expected in STORES:
        (pc,) = [pc for pc, op in body if op == expected]
        found.append(int(pc, 16))
    require(found == sorted(set(found)), "missing or reordered command stores")
    return found


def register(dst):
    # A write to a 32-bit register replaces all 64 bits.
    if re.fullmatch(r"e(?:[a-d]x|[sd]i|[bs]p)", dst):
        return "r" + dst[1:]
    if re.fullmatch(r"r(?:[89]|1[0-5])d", dst):
        return dst[:-1]
    return dst


def command_path(body, window, incoming):
    """Trace the word load back to its unique guard, including the outlined file path."""
    # The five instructions before shlx round the bit position up to a byte
    # and load the input base. A full window requires pos - 64 >= 64.
    target = window - 5
    require(target >= 4, "missing command guard")
    addr, first = body[target]
    rounded = re.fullmatch(r"lea \w+,\[(\w+)\+0x7\]", first)
    require(
        rounded and not any(incoming.get(pc) for pc, _ in body[target + 1 : window + 1]),
        "unexpected command cursor or bypass",
    )
    guard = target - 1
    edges = incoming.get(addr, [])
    if body[guard][1].startswith("jmp "):
        require(len(edges) == 1, "ambiguous command entry")
        guard = edges[0]
        require(
            3 <= guard < target and body[guard][1].startswith(f"jae {addr} "),
            "unexpected branch to command window",
        )
    else:
        require(not edges and body[guard][1].startswith("jb "), "unguarded command window")
    offset = re.fullmatch(r"lea (\w+),\[" + rounded[1] + r"-0x40\]", body[guard - 2][1])
    require(
        offset
        and body[guard - 1][1] == f"cmp {offset[1]},0x40"
        and body[guard - 3][1].startswith("je "),
        "wrong command window guard",
    )
    return guard


def check_pending(body, reloads, end):
    """Keep the stack base fixed and each eight-byte state intact until its load."""
    for i in range(reloads[0][0], end + 1):
        op = body[i][1]
        name, _, operands = op.partition(" ")
        if name in {"cmp", "test"}:
            continue
        require(name in {"mov", "and", "shr", "cmove", "cmovb"},
                "inspect command state instruction " + op)
        dest = operands.partition(",")[0]
        spill = re.fullmatch(r"QWORD PTR \[rsp\+0x([0-9a-f]+)\]", dest)
        if spill:
            offset = int(spill[1], 16)
            require(name == "mov" and all(abs(offset - slot) >= 8
                                         for read, slot in reloads if i < read),
                    "overwritten pending command state")
        else:
            # register() recognizes full-width replacements only. Fail closed
            # on partial writes, implicit stack motion and unknown destinations.
            target = register(dest)
            require(target != "rsp" and re.fullmatch(GPR64, target),
                    "unknown command state write " + op)


def fallback(body, window, incoming):
    """Check three eight-byte loads and their high-word reloads on the executed path."""
    guard = command_path(body, window, incoming)
    load = re.compile(r"mov (\w+),(QWORD|DWORD) PTR \[(\w+)\+(\w+)\*8(?:\+0x([0-9a-f]+))?\]")
    sites = [(i, m) for i in range(max(0, guard - 128), guard) if (m := load.fullmatch(body[i][1]))]
    require(len(sites) >= 6, "missing packed command loads")
    sites = sites[-6:]
    base = sites[0][1][3]
    reloads = []
    for j, (i, m) in enumerate(sites):
        offset = 512 * (j // 2) + 4 * (j % 2)
        require(
            int(m[5] or "0", 16) == offset
            and m[2] == ("DWORD" if j % 2 else "QWORD")
            and m[3] == base
            and base != m[4],
            "wrong command table, width or displacement",
        )
        if j % 2 == 0:
            # The state reload is either adjacent or followed by the base reload.
            prev = i - 1
            if prev >= 0 and body[prev][1].startswith(f"mov {base},QWORD PTR [rsp+"):
                prev -= 1
            state = re.fullmatch(rf"mov {m[4]},QWORD PTR \[rsp\+0x([0-9a-f]+)\]", body[prev][1])
            require(prev >= 0 and state, "missing command state")
            reloads.append((prev, int(state[1], 16)))
        else:
            begin, whole = sites[j - 1]
            require(m[4] == whole[4] and i - begin <= 8, "row and symbol use different indices")
            for _, op in body[begin:i]:
                dest = register(op.partition(" ")[2].partition(",")[0])
                require(dest not in (base, m[4]), "replaced row pointer or index")
    slots = [slot for _, slot in reloads]
    require(slots == [slots[0], slots[0] + 8, slots[0] + 16], "wrong command state order")
    check_pending(body, reloads, sites[-1][0])
    start = reloads[0][0]
    for i in range(start + 1, guard + 1):
        pc, op = body[i]
        require(
            not incoming.get(pc)
            and not op.startswith(("call ", "jmp ", "ret"))
            and (not op.startswith("j") or i in (guard - 3, guard)),
            "branch bypasses command rows",
        )
        if sites[0][0] <= i < sites[-1][0] and not op.startswith(("cmp ", "test ")):
            dest = register(op.partition(" ")[2].partition(",")[0])
            require(dest != base, "replaced command table")
    return [body[i][0] for i, _ in sites]
