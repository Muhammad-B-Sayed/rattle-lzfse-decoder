"""Check the decoded programs, including the instructions reached by real callers."""

from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from checks.audit import COMMON, require, sources
from checks import command_audit
from checks.command_audit import GPR64, register
from checks.prefix_audit import negative_controls, prefix_body, prefix_wrapper
from oracle.phase4.controls import Audit, VARIANTS, inventory, reject

CPU = {"scalar": "x86-64-v3", "avx2": "x86-64-v3", "avx512": "x86-64-v4+vbmi2+vnni+vpopcntdq"}
PROGRAMS = {f"//{p}:{v}" for p in ("cli", "probe") for v in CPU}
STANDALONE = {"capacity", "fastclaims"}
FILE_PROOFS = STANDALONE | {"format/claims"}
REFERENCE = (COMMON - {"sliced", "slicevn", "slicefse", "wide"}) | {"args"}
COMPARISONS = {
    "//cli:reference": REFERENCE,
    "//cli:rattle_lzfse": REFERENCE | {"decoder", "lzvn", "fse"},
}
# Canonical objdump offsets for the aligned, nonoverlapping saved words.
SPILL = r"QWORD PTR \[rsp\+0x(?:[1-9a-f][0-9a-f]*)?[08]\]"


def dependencies(package, variant):
    """Exact theorem/typing targets, independent of the build definitions."""
    shared = COMMON - {"sliced", "slicevn", "slicefse", "wide"}
    if package == "cli":
        shared.add("args")
    if variant == "scalar":
        shared.update(COMMON)
        specific = set()
    else:
        shared.update({"lmd", "chunks", "window", "quartets", "four", "grouped", "compact", "packed", "packedbook"})
        specific = {f"{p}/{c}.{variant}" for p, c in (
            ("sliced", "sliced"), ("slicevn", "slicevn"), ("fastfse", "slicefse"),
            ("fastcopy", "wide"), ("lanes", "lanes"))}
    return specific | {f"{p}/{Path(p).name}" for p in shared}


def actions(roots, standalone=()):
    targets = roots | {f"//{p}:{Path(p).name}" for p in standalone}
    query = f'mnemonic("Rattle(Verdict|Theorem|Typing)", deps({" + ".join(sorted(targets))}))'
    report = json.loads(subprocess.check_output(["bazel", "aquery", query, "--output=jsonproto"]))
    return check_actions(report, roots, standalone)


def verdict_options(label, args):
    allowed = {"--crate-name", "--output", "--threads", "--logic-hashes", "--logic",
               "--checked-logic", "-O3", "--whole-program", "--no-fallback", "--bodies"}
    if label not in COMPARISONS:
        allowed.add("--processor")
    flags = {arg for arg in args if arg.startswith("-")}
    require(not flags - allowed, f"{label}: unexpected verdict options {sorted(flags - allowed)}")


def check_actions(report, roots, standalone):
    labels = {t["id"]: t["label"].lstrip("@") for t in report["targets"]}
    checked = set()
    programs = {}
    for a in report["actions"]:
        label = labels[a["targetId"]]
        if not label.startswith("//"):
            continue
        kind, args = a["mnemonic"], a["arguments"]
        require(not any(arg.startswith(("--axiom", "--unproved", "--foreign", "--skip", "--sliced"))
                        for arg in args), f"{label}: unexpected proof option")
        require(args.count("--untracked") == int(kind == "RattleTheorem"),
                f"{label}: unexpected tracking for {kind}")
        path = label[2:].replace(":", "/")
        checked.add((kind, path))
        if kind != "RattleVerdict":
            continue
        verdict_options(label, args)
        require(label in roots and label not in programs, f"unexpected verdict {label}")
        require({"verdict", "--no-fallback", "-O3", "--whole-program"} <= set(args), label)
        # The older file decoders use the default target. Rattle omits
        # --processor for that target and emits it for each slice build.
        default = label in COMPARISONS
        require(args.count("--processor") == int(not default)
                and not any(i.startswith("--processor=") for i in args), f"{label}: processor")
        processor = "default" if default else args[args.index("--processor") + 1]
        require(any(arg.endswith(f"/{path}.theorem") for arg in args), f"{label}: theorem")
        typed = [arg.split("/bin/", 1)[-1].removesuffix(".typing")
                 for arg in args if arg.endswith(".typing")]
        require(len(set(typed)) == len(typed), f"{label}: duplicate dependency")
        if default:
            expected = {f"{p}/{Path(p).name}" for p in COMPARISONS[label]}
            require(set(typed) == expected, f"{label}: wrong comparison dependencies")
        programs[label] = dict(typing=sorted(typed), processor=processor)
    require(programs.keys() == roots, "missing verdict")
    for p in standalone:
        for kind in ("RattleTheorem", "RattleTyping"):
            require((kind, f"{p}/{Path(p).name}") in checked, f"//{p}: missing {kind}")
    for label, info in programs.items():
        require(("RattleTheorem", label[2:].replace(":", "/")) in checked, label)
        for dep in info["typing"]:
            for kind in ("RattleTyping", "RattleTheorem"):
                require((kind, dep) in checked, f"{label}: missing {kind} for {dep}")
    return programs


def identify(binary, digest):
    blob = binary.read_bytes()
    if sha256(blob).hexdigest() != digest or blob != Path(f"{binary}.verdict").read_bytes():
        raise ValueError(f"{binary.name}: program differs from the audit or proof")


def binary(folder, label):
    path = label[2:].replace(":", "/")
    exe = Path("bazel-bin", path)
    blob = exe.read_bytes()
    require(blob == Path(f"{exe}.verdict").read_bytes(), f"{label}: verdict")
    axioms = Path(f"{exe}.verdict.axioms")
    require(not axioms.exists() or not axioms.read_bytes().strip(), f"{label}: extra axioms")
    dynamic = subprocess.check_output(["readelf", "-d", exe], text=True)
    require("NEEDED" not in dynamic, f"{label}: external dependency")
    header = subprocess.check_output(["readelf", "-h", exe], text=True)
    entry = re.search(r"Entry point address:\s+(0x[\da-f]+)", header)
    assembly = subprocess.check_output(["objdump", "-d", "-M", "intel", "--no-show-raw-insn", exe])
    listing = ("swap_probe_avx2" if path.startswith("build/swap.")
               else path.replace("/", "_"))
    (folder / f"{listing}.asm").write_bytes(assembly)
    fn = None
    bodies = {}
    for line in assembly.decode().splitlines():
        if match := re.fullmatch(r"([\da-f]+) <(.+)>:", line):
            fn = match[2]
            require(fn not in bodies, f"ambiguous symbol {fn}")
            bodies[fn] = []
            if fn == "_start":
                require(entry and int(entry[1], 16) == int(match[1], 16), "wrong entry")
        elif fn and (match := re.fullmatch(r"\s*([\da-f]+):\s+(.+)", line)):
            bodies[fn].append((match[1], " ".join(match[2].split())))
    require("_start" in bodies, "missing entry")
    if command_audit.CODE in bodies:
        command_audit.read_code(exe)
    return sha256(blob).hexdigest(), bodies


def provider(package, info):
    matches = [v for v in CPU if set(info["typing"]) == dependencies(package, v)]
    require(len(matches) == 1, f"unexpected {package} proof graph {info['typing']}")
    return matches[0]


def calls(bodies, caller, callee):
    # Only accept direct transfers to the start of the requested function.
    sites = [addr for addr, inst in bodies[caller]
             if re.fullmatch(rf"(?:call|jmp) [0-9a-f]+ <{re.escape(callee)}>", inst)]
    require(sites and callee in bodies, f"{caller} does not call {callee}")
    return sites


def wide_sources():
    sources()
    for package in ("lmd", "chunks", "window", "grouped", "quartets", "four", "fastcopy", "fastfse", "fastclaims",
                    "compact", "packed", "packedbook"):
        code = Path(package, "src/lib.rt").read_text()
        require("#![total]" in code, package)
        # Whole-program optimization can erase the name of a builder.
        if package in {"packed", "packedbook", "fastfse", "grouped", "quartets"}:
            require(not re.search(r"\b(?:dictionary::|tables::(?:scalar|reference)\b|Vec\s*<\s*Row\s*>)",
                                  code), f"expanded table source in {package}")
    for variant in ("avx2", "avx512"):
        require("#![total]" in Path("lanes/src", variant + ".rt").read_text(), variant)


def cursor_guard(compare, first, second):
    """The cursor used to round up must be the one tested against 64."""
    match = re.fullmatch(rf"cmp ({GPR64}|{SPILL}),0x40", compare)
    if not match:
        return False
    cursor = match[1]
    if cursor.startswith("QWORD"):
        reload = re.fullmatch(rf"mov ({GPR64}),(.+)", first)
        if not reload or reload[2] != cursor:
            return False
        cursor, first = reload[1], second
    return bool(re.fullmatch(rf"lea \w+,\[{cursor}\+0x7\]", first))


def row_path(body, index, incoming):
    """Walk at most 40 executed instructions back from a window load."""
    path = []
    followed = False
    while index and len(path) < 40:
        addr, op = body[index]
        prev = body[index-1][1].split()[0]
        edges = incoming.get(addr, ())
        # A call can return here and change the live registers. Neither
        # its caller's earlier loads nor another incoming edge suffice.
        if prev == "call":
            break
        if prev in {"ret", "int3", "ud2", "jmp"}:
            # Outlining the exact reader can put the 64-bit load in a
            # separate block. Only its unique space check may lead here.
            if followed or len(edges) != 1 or index + 1 >= len(body):
                break
            branch, = edges
            if not (0 < branch < index and body[branch][1].startswith("jae ")
                    and cursor_guard(body[branch-1][1], op, body[index+1][1])):
                break
            index = branch
            followed = True
        elif edges:
            # A second route could bypass any loads before this point.
            break
        else:
            index -= 1
        path.append(body[index])
    return reversed(path)


def early_copies(path):
    """Remember full-width copies before the final run of index reloads."""
    values = {}
    location = re.compile(rf"{GPR64}|{SPILL}")
    for addr, op in path:
        name, _, args = op.partition(" ")
        if name in {"cmp", "test"} or name.startswith("j"):
            continue
        dst, _, src = args.partition(",")
        target = register(dst)
        if name == "mov" and location.fullmatch(dst) and location.fullmatch(src):
            values[dst] = values.get(src, src)
        elif location.fullmatch(target):
            values[target] = ("write", addr)
    return values


def literal_sites(path):
    """Four literal states must reach one live table pointer."""
    literal = re.compile(rf"mov (\w+),DWORD PTR \[({GPR64})\+({GPR64})\*4\]")
    rows = [(i, m[2], m[3]) for i, (_, op) in enumerate(path) if (m := literal.fullmatch(op))]
    require(len(rows) == 4 and len({base for _, base, _ in rows}) == 1,
            "missing four-byte literal rows")
    first, base, _ = rows[0]
    require(base != "rsp", "literal table on stack")
    # In the packed tail, the compiler may load the width from the same
    # row again. Track both loads before the register or spill slot is reused.
    width = re.compile(rf"movzx (\w+),BYTE PTR \[({GPR64})\+({GPR64})\*4\+0x1\]")
    widths = [i for i, (_, op) in enumerate(path) if width.fullmatch(op)]
    last = rows[-1][0]
    if widths:
        require(len(widths) == 4 and all(row[0] < i for row, i in zip(rows, widths))
                and all(i < row[0] for row, i in zip(rows[1:], widths)), "wrong width order")
        last = widths[-1]
    # A register name alone does not identify a state. The compiler
    # reloads four stack words and reuses the registers after each lookup.
    start = first
    while start and path[start - 1][1].startswith("mov "):
        start -= 1
    values = early_copies(path[:start])
    states = set()
    for i in range(start, last + 1):
        op = path[i][1]
        if row := literal.fullmatch(op):
            if i == first:
                origin = values.get(base, base)
                require(origin not in (None, "rsp"), "unknown literal table")
            state = values.get(row[3], row[3])
            require(state not in (None, base, origin, "rsp") and row[3] not in (base, "rsp")
                    and state not in states,
                    "duplicate or overwritten literal index")
            states.add(state)
            expected = state
            row_dst = register(row[1])
        elif part := width.fullmatch(op):
            # A row load may overwrite its index. The width can use a
            # different register only if it still holds that very state.
            require(part[2] == base and values.get(part[3], part[3]) == expected,
                    "wrong literal width source")
            dst = register(part[1])
            require(dst != part[1] and re.fullmatch(GPR64, dst) and dst != "rsp",
                    "wrong width destination")
            require(i == last or dst != base, "literal table pointer overwritten")
            values[dst] = None
            continue
        if i == last:
            break  # The last destination may overwrite the pointer.
        if widths and (save := re.fullmatch(rf"mov ({SPILL}),({GPR64})", op)):
            values[save[1]] = values.get(save[2], save[2])
            continue
        if widths and (shift := re.fullmatch(rf"shr ({SPILL}),0x10", op)):
            # A spilled state base is extracted in place immediately
            # after saving the loaded row. Invalidate the old state.
            slot = shift[1]
            require(i > first and path[i-1][1] == f"mov {slot},{row_dst}"
                    and values.get(slot) is None, "wrong spilled literal row")
            values[slot] = None
            continue
        write = re.fullmatch(r"(mov|shr) (\w+),(.+)", op)
        require(write and re.fullmatch(GPR64, register(write[2])), "unknown literal write")
        dst, src = register(write[2]), write[3]
        require(dst != "rsp", "literal stack changed")
        require(i < first or dst != base, "literal table pointer overwritten")
        if write[1] == "mov" and dst == write[2] and re.fullmatch(rf"{GPR64}|{SPILL}", src):
            values[dst] = values.get(src, src)
        else:
            values[dst] = None
    return [path[i][0] for i, _, _ in rows]


def command_sites(body, index, incoming):
    """Follow each row through all four fields of the compiled command."""
    row = re.compile(rf"(movzx|mov) (?:e[a-z]{{2}}|r[0-9]+d),(BYTE|WORD|DWORD) PTR "
                     rf"\[({GPR64})\+({GPR64})\*8(?:\+0x([467]))?\]")
    location = re.compile(rf"{GPR64}|{SPILL}")
    before = list(row_path(body, index, incoming))
    # Start just before the first table access, including pointer and
    # index reloads. Stack slots can be reused after a state advances.
    hits = [i for i, (_, op) in enumerate(before) if row.fullmatch(op)]
    require(len(hits) == 6, "expected three combined command widths and masks")
    start = hits[0]
    while start and before[start-1][1].startswith("mov "):
        start -= 1
    layout = {"6": ("movzx", "BYTE"), "4": ("movzx", "WORD"),
              None: ("mov", "DWORD"), "7": ("movzx", "BYTE")}
    values = early_copies(before[:start])
    fields = {key: [] for key in layout}
    loads = []

    def visit(addr, op):
        # A zero displacement is mandatory with rbp or r13 as the base.
        op = re.sub(r"(\[(?:rbp|r13)\+\w+\*8)\+0x0\]", r"\1]", op)
        if match := row.fullmatch(op):
            move, size, base, state, offset = match.groups()
            require((move, size) == layout[offset], "wrong field size")
            fields[offset].append((values.get(base, base), values.get(state, state)))
            loads.append((addr, offset))
        name, _, operands = op.partition(" ")
        if name in {"cmp", "test", "je", "jb", "jae"}:
            return
        require(name in {"mov", "movzx", "lea", "add", "sub", "dec", "shr", "shrx",
                         "shlx", "and", "cmove"}, "inspect command instruction " + op)
        dst, _, src = operands.partition(",")
        dst = register(dst)
        # Reject partial writes and stack motion rather than reusing
        # stale 64-bit values or an alias to a different stack word.
        require(dst != "rsp" and location.fullmatch(dst), "unknown command destination " + dst)
        # A 32-bit write, arithmetic or an unrelated load kills the alias.
        if name == "mov" and operands.startswith(dst + ",") and location.fullmatch(src):
            values[dst] = values.get(src, src)
        else:
            values[dst] = ("write", addr)

    for addr, op in before[start:]:
        visit(addr, op)
    require([field for _, field in loads] == ["6"] * 3 + ["4"] * 3, "wrong widths or masks")
    require(len(set(fields["6"])) == 3, "duplicate command row")
    for addr, op in body[index:index+80]:
        require(not op.startswith("j"), "unexpected command fork")
        visit(addr, op)
        if len(loads) == 12:
            break
    require([offset for _, offset in loads[6:]] == [None, "7"] * 3, "wrong payload or extra field")
    require(all(pairs == fields["6"] for pairs in fields.values()), "mismatched command accesses")
    return [addr for addr, _ in loads]


def compact_tables(bodies, root):
    """Check the two reached FSE windows, including inlined probe decoders."""
    forbidden = re.compile(r"(?:dictionary::|tables::(?:scalar|reference|construct|direct_run|split_run)\b)")
    require(not any(forbidden.match(name) for name in bodies), "expanded table builder")
    body = bodies[root]
    require(not any(re.match(r"lea \w+,\[(r\w+)\+\1\*4(?:\+0x0)?\]$", op) for _, op in body),
            "expanded row index")
    require(not any(re.fullmatch(r"mov \w+,0x(?:a000|2800|a00)", op) for _, op in body),
            "expanded row allocation")
    loads = [i for i, (_, op) in enumerate(body)
             if re.fullmatch(r"shlx \w+,QWORD PTR \[\w+\+\w+\*1-0x8\],\w+", op)]
    require(len(loads) == 2, "expected two grouped reads")
    incoming = {}
    for i, (_, op) in enumerate(body):
        if m := re.match(r"j\w+ ([0-9a-f]+) ", op):
            incoming.setdefault(m[1], []).append(i)

    # Machine layout differs between memory and file programs.
    # Identify the command read by its three row width fields.
    windows = [body[i][0] for i in loads]
    paths = {}
    for i in loads:
        path = list(row_path(body, i, incoming))
        # Adjacent windows must not share their preceding lookups.
        start = max((k + 1 for k, (pc, _) in enumerate(path) if pc in windows), default=0)
        paths[i] = path[start:]
    if command_audit.CODE in bodies:
        literal, command = loads
        return dict(root=root, windows=windows, literal_sites=literal_sites(paths[literal]),
                    command_sites=command_audit.fallback(body, command, incoming))
    fields = [i for i in loads if sum("*8+0x6]" in op for _, op in paths[i]) == 3]
    require(len(fields) == 1, "missing or duplicated command window")
    literal, = (i for i in loads if i != fields[0])
    return dict(root=root, windows=windows,
                literal_sites=literal_sites(paths[literal]),
                command_sites=command_sites(body, fields[0], incoming))


def short_transfers(body, *, separate=False):
    """Locate an indexed XMM load and matching store for each short path."""
    load = re.compile(rf"vmovups (xmm\d+),XMMWORD PTR \[({GPR64})\+({GPR64})\*1(?:\+0x0)?\]")
    store = re.compile(rf"vmovups XMMWORD PTR \[({GPR64})\+({GPR64})\*1(?:\+0x0)?\],(xmm\d+)")
    found = {}
    for i, (site, op) in enumerate(body):
        start = load.fullmatch(op)
        if not start:
            continue
        reloaded = set()
        for dest, ins in body[i+1:i+4]:
            end = store.fullmatch(ins)
            if end:
                require(start[1] == end[3], "short transfer changed register")
                same_base = start[2] == end[1] and start[2] not in reloaded
                require(not same_base or start[3] != end[2], "short match copies onto itself")
                name = "match" if same_base else "literal"
                if separate and name == "literal" and name in found:
                    name = "long_literal"
                require(name not in found, f"ambiguous short {name}")
                found[name] = [(site, op), (dest, ins)]
                break
            reload = re.fullmatch(rf"mov ({GPR64}),{SPILL}", ins)
            if not reload:
                break
            reloaded.add(reload[1])
    needed = {"literal", "match", "long_literal"} if separate else {"literal", "match"}
    require(found.keys() == needed, "missing short transfer")
    return found


def match_snapshot(body, width):
    """Both halves must load before either is stored, with no clobber."""
    reg = {32: "xmm", 64: "ymm"}[width]
    word = reg.upper() + "WORD PTR"
    high = f"+{width // 2:#x}"
    address = rf"\[({GPR64})\+({GPR64})\*1(?:\+0x0)?\]"
    first = re.compile(rf"vmovups ({reg}\d+),{word} {address}")
    low = re.compile(rf"vmovups {word} {address},({reg}\d+)")
    pairs = []
    for i in range(len(body) - 3):
        a, b, c, d = (op for _, op in body[i:i+4])
        read, write = first.fullmatch(a), low.fullmatch(c)
        if not read or not write:
            continue
        lo, ptr, src = read.groups()
        dest, at, val = write.groups()
        if ptr != dest or at == src or lo != val:
            continue
        source = f"{word} [{ptr}+{src}*1{high}]"
        target = f"{word} [{ptr}+{at}*1{high}]"
        tail = re.fullmatch(rf"vmovups ({reg}\d+),{re.escape(source)}", b)
        if tail and tail[1] != lo and d == f"vmovups {target},{tail[1]}":
            pairs.append(body[i:i+4])
    require(len(pairs) == 1, f"expected one {width}-byte match snapshot")
    return pairs[0]


def short_paths(body, windows, dispatch=None):
    # In the pinned layout the two LZVN stores precede both bit windows.
    # FSE stores follow both. Check this split against live counts too.
    index = {addr: i for i, (addr, _) in enumerate(body)}
    first, last = (index[addr] for addr in windows)
    groups = [("lzvn", body[:first])]
    if dispatch is None:
        groups.append(("fse", body[last+1:]))
    else:
        split = index[dispatch]
        require(last < split, "unexpected command loop position")
        groups.extend([("fse", body[last+1:split]), ("returned", body[split+1:])])
    return {name: {**short_transfers(part, separate=True), "match32": match_snapshot(part, 32),
                   "match64": match_snapshot(part, 64)}
            for name, part in groups}


def leaves(bodies, package, variant):
    """Keep enough evidence for a second person to inspect each direct edge."""
    entry = f"{variant}::main"
    roots = {"cli": "driver::main", "probe": "respond", "timing": "run"}
    root = f"{variant}::{roots[package]}"
    edges = []

    def require_edge(caller, callee):
        edges.append(dict(caller=caller, callee=callee, sites=calls(bodies, caller, callee)))

    require_edge("_start", entry)
    require_edge(entry, root)
    if package == "timing":
        require_edge(root, f"{variant}::decode")
        root = f"{variant}::decode"
    if "sliced::decode_into" in bodies:
        require_edge(root, "sliced::decode_into")
        root = "sliced::decode_into"
    for name in ("literal", "repeat"):
        require_edge(root, f"wide::{name}")

    # Match instructions at each specific leaf, never an opcode anywhere in the file.
    small = variant == "avx2"
    reg = "ymm0" if small else "zmm0"
    size = "YMMWORD" if small else "ZMMWORD"
    # Both unaligned move mnemonics in the Rattle model use vmovups.
    move = "vmovups"
    store = f"{move} {size} PTR [rdi+rdx*1],{reg}"
    starts = {
        "literal": [f"{move} {reg},{size} PTR [rcx]"],
        "repeat": [f"{move} {reg},{size} PTR [rdi+rcx*1]"],
        "broadcast": ["vmovd xmm0,ecx", "vpbroadcastb ymm0,xmm0"] if small
                     else ["vpbroadcastb zmm0,ecx"],
    }
    sites = {}
    for name, start in starts.items():
        caller = "wide::literal" if name == "literal" else "wide::repeat"
        leaf = f"lanes::{name}"
        require_edge(caller, leaf)
        code = leaf + "::asm-code"
        require_edge(leaf, code)
        wrapper = [inst for _, inst in bodies[leaf] if inst != "int3"]
        prefix = ["movzx ecx,cl"] if name == "broadcast" else []
        require(wrapper[:-1] == prefix and wrapper[-1].endswith(f" <{code}>")
                and wrapper[-1].startswith("jmp "), f"wrong wrapper {leaf}: {wrapper}")
        expected = start + [store, "vzeroupper", "ret"]
        body = bodies[code][:len(expected)]
        require([inst for _, inst in body] == expected, f"wrong {leaf} on {variant}: {body}")
        sites[code] = body
    require_edge(root, "four::prefix")
    require_edge("four::prefix", "four::prefix::asm-code")
    sites["four::prefix"] = prefix_wrapper(bodies)
    sites["four::prefix::asm-code"] = prefix_body(bodies["four::prefix::asm-code"])
    require_edge(root, command_audit.ENTRY)
    dispatch, = edges[-1]["sites"]
    require_edge(command_audit.ENTRY, command_audit.CODE)
    sites[command_audit.ENTRY] = command_audit.wrapper(bodies)
    sites[command_audit.CODE] = command_audit.sites(bodies[command_audit.CODE])
    compact = compact_tables(bodies, root)
    return dict(edges=edges, sites=sites, compact=compact,
                short_transfers=short_paths(bodies[root], compact["windows"], dispatch))


def inspect(folder, label, info):
    package, variant = label[2:].split(":")
    package = Path(package).name
    selected = provider(package, info)
    require(info["processor"] == CPU[variant], f"{label}: processor")
    digest, bodies = binary(folder, label)
    if selected == "scalar":
        require(not any(n.startswith(("lanes::", "four::", "lmd::")) for n in bodies), f"{label}: mixed providers")
        sites = {}
    else:
        sites = leaves(bodies, package, selected)
        negative_controls(bodies)
    width = VARIANTS[selected]
    record = Audit(variant, digest, selected, width, width)
    return record, dict(**info, **asdict(record), **sites, extra_axioms=0)


def swap(folder, records, approved):
    """Build an AVX2-labelled memory test with the actual scalar dependency."""
    import shutil
    import tempfile
    with tempfile.TemporaryDirectory(dir="build", prefix="swap.") as directory:
        probe = Path(directory).resolve().relative_to(Path.cwd()) / "probe"
        shutil.copytree("probe", probe)
        build = probe / "BUILD.bazel"
        old = '"//sliced:sliced." + v.tag'
        text = build.read_text()
        require(text.count(old) == 1, "unexpected probe wiring")
        build.write_text(text.replace(old, '"//sliced"'))
        label = f"//{probe}:avx2"
        subprocess.run(["bazel", "build", "--show_result=0", label], check=True)
        bad, info = inspect(folder, label, actions({label})[label])
        require(bad.provider == "scalar", "wrong swap")
        binary_path = Path("bazel-bin", probe, "avx2")
        run = subprocess.check_output([sys.executable, "-B", "-m", "oracle.phase4.verify",
                                       "--candidate", binary_path])
        memory = json.loads(run)
        require(memory["binary"] == bad.binary and memory["memory"] ==
                json.loads(Path("oracle/phase4.json").read_text())["memory"], "bad control")
        swapped = [bad if a.variant == "avx2" else a for a in records]
        # Even approving the switched digest cannot hide the wrong dependency.
        pins = dict(approved, avx2=bad.binary)
        outcome = reject("real-scalar", lambda: inventory(approved, records),
                         lambda: inventory(pins, swapped), "linkage")
        return dict(control=info, rejection=outcome, memory=memory)


def main(folder):
    require(os.environ.get("COORD_GATE_ACTIVE") == "1", "run under the rattle gate")
    wide_sources()
    programs = actions(PROGRAMS | COMPARISONS.keys(), FILE_PROOFS)
    comparisons = {}
    for label in COMPARISONS:
        digest, bodies = binary(folder, label)
        comparisons[label] = dict(**programs.pop(label), binary=digest, extra_axioms=0)
        if label == "//cli:rattle_lzfse":
            comparisons[label]["decoder_calls"] = calls(bodies, "rattle_lzfse::driver::main", "decoder::decode")
    records = {"cli": [], "probe": []}
    for label, info in programs.items():
        a, programs[label] = inspect(folder, label, info)
        records[label[2:].split(":")[0]].append(a)
    all_programs = programs | comparisons
    require(len({v["binary"] for v in all_programs.values()}) == len(all_programs), "duplicate program")
    for package, group in records.items():
        approved = {a.variant: a.binary for a in group}
        inventory(approved, group)
        if package == "probe":
            control = swap(folder, group, approved)
    print(json.dumps(dict(programs=programs, comparisons=comparisons, standalone=sorted(FILE_PROOFS), swap=control),
                     sort_keys=True))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
