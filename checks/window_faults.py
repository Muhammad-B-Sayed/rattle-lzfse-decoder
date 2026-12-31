"""Check single FSE implementation faults under an existing rattle gate."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
from typing import NamedTuple


class Fault(NamedTuple):
    name: str
    crate: str
    function: str
    clause: str
    before: str
    after: str


CRATES = ("lmd", "chunks", "compact", "packed", "packedbook", "window", "four", "quartets", "grouped")
FAULTS = (
    # Literal bases need ten bits, even when every transition takes zero.
    Fault("literal-base", "compact", "literal", "exact",
          "(r.symbol + 256 * r.width + 65536 * r.base) as u32",
          "(r.symbol + 256 * r.width + 65536 * (r.base % 256)) as u32"),
    # The handwritten assembly theorem must fail at the expected proof step.
    Fault("four-scale", "four", "prefix", "Group:173",
          "mov r11 (indexed rdx r10 1 0),", "mov r11 (indexed rdx r10 8 0),"),
    Fault("four-short-input", "four", "prefix", "Loop:61",
          "cmp r10 (imm 64),", "cmp r10 (imm 63),"),
    Fault("four-word-start", "four", "prefix", "Group:173",
          "sub r10 (imm 57),", "sub r10 (imm 56),"),
    Fault("four-lookahead", "four", "prefix", "Group:173",
          "mov r11 (indexed rdx r10 1 0),", "mov r11 (indexed rdx r10 1 1),"),
    Fault("four-swap", "four", "prefix", "Group:169",
          "mov r12d (indexed rdi r12 4 0),", "mov r12d (indexed rdi r13 4 0),"),
    Fault("four-mask", "four", "prefix", "Group:52",
          "bzhi rsi rsi r12,", "mov rsi rsi,"),
    Fault("four-cursor", "four", "prefix", "Group:139",
          "and rcx (imm 255),", "and rcx (imm 65535),"),
    Fault("four-restore", "four", "prefix", "Loop:37",
          "vmovq r12 xmm0,", "vmovq r12 xmm1,"),
    Fault("four-store", "four", "prefix", "Group:119",
          "mov (indexed r8 rax 1 3) r15b,", "mov (indexed r8 rax 1 2) r15b,"),
    Fault("four-state", "four", "prefix", "Loop:39",
          "mov (at rsi 16) r13,", "mov (at rsi 16) r12,"),
    Fault("frequency-513", "packed", "literals", "loop-f-preserved",
          "if f > 512 { *positive = false; }", "if f > 513 { *positive = false; }"),
    Fault("skip-width-check", "quartets", "prefix", "positive",
          "if !positive { return 0; }", "if !positive && state[0] < 64 { return 0; }"),
    # The largest distance base cannot be narrowed to sixteen bits.
    Fault("distance-value", "compact", "command", "exact",
          "let data = r.value + r.symbol * 262144 + r.base * 16777216;",
          "let data = (r.value % 65536) + r.symbol * 262144 + r.base * 16777216;"),
    # The stored mask must agree with the extra count before any lookup.
    Fault("stored-mask", "compact", "command", "invariant_of-result",
          "data: data as u32, mask: mask as u16,",
          "data: data as u32, mask: (mask % 256) as u16,"),
    # Omitting the state bits still satisfies the physical field bounds.
    Fault("combined-width", "compact", "command", "exact",
          "total: (r.width + r.extra) as u8, extra: r.extra as u8,",
          "total: r.extra as u8, extra: r.extra as u8,"),
    # Keep the push and the table length, but construct a bogus row.
    Fault("builder", "packed", "command_run", "loop-j-preserved",
          "rows.push(compact::command(kind, r));",
          "rows.push(Command { data: 0, mask: 0, total: 0, extra: 0 });"),
    Fault("index", "packed", "literal", "exact",
          "compact::expand_literal(rows[i])",
          "compact::expand_literal(rows[0])"),
    # Keep the reconstructed row exact but send the wrong count to the reader.
    Fault("reader-width", "packed", "command", "bits",
          "(compact::expand_command(row), row.total as usize, row.mask as usize)",
          "(compact::expand_command(row), row.extra as usize, row.mask as usize)"),
    Fault("lookup-mask", "packed", "command", "mask",
          "(compact::expand_command(row), row.total as usize, row.mask as usize)",
          "(compact::expand_command(row), row.total as usize, 0)"),
    Fault("apply-mask", "grouped", "decode", "exact",
          "(r.value + (z & mask), r.base + (z >> r.extra))",
          "(r.value, r.base + (z >> r.extra))"),
    # The two alphabets have the same shape and sum. Only the exact
    # correspondence with the original counts rules this out.
    Fault("weights", "packedbook", "make", "invariant_of-result",
          "append(&mut rows, lc, 0);",
          "append(&mut rows, mc, 0);"),
    Fault("packed-build", "packedbook", "command_run", "loop-j-preserved",
          "rows.push(lmd::rows::pack(kind, r));", "rows.push(0);"),
    Fault("packed-width", "packedbook", "command", "bits",
          "(r, (x % 64) as usize, (1usize << r.extra) - 1)",
          "(r, r.extra, (1usize << r.extra) - 1)"),
    Fault("packed-mask", "packedbook", "command", "mask",
          "(r, (x % 64) as usize, (1usize << r.extra) - 1)",
          "(r, (x % 64) as usize, 0)"),
    Fault("sum-error", "packedbook", "make", "exact",
          "if !tables::valid(mc, 1) { return Err((Reason::MSum, at)); }",
          "if !tables::valid(mc, 1) { return Err((Reason::LSum, at)); }"),
    # Keep the cursor and bit count right, but leave consumed bits at the top.
    Fault("trim", "window", "open", "value",
          "let word = load(span, end - 8, floor) << trim;",
          "let word = load(span, end - 8, floor);"),
    # An exact pull would still yield correct data here, but 64 bits
    # above the floor must select the word for a nonempty group.
    Fault("boundary", "window", "open", "full",
          "if need == 0 || pos - floor < 64 {",
          "if need == 0 || pos - floor <= 64 {"),
    # Zero total width must skip the payload even with a full word available.
    Fault("empty-group", "window", "open", "exact",
          "if need == 0 || pos - floor < 64 {",
          "if pos - floor < 64 {"),
    # The first result is correct. The next pull sees the wrong high bits.
    # A zero-width member can still belong to a nonempty full group.
    Fault("joined-zero", "window", "command", "full",
          "if !s.loaded { return None; }",
          "if !s.loaded || l == 0 { return None; }"),
    Fault("joined-order", "window", "command", "exact",
          "Some((x, y, z))",
          "Some((x, z, y))"),
    Fault("joined-split", "window", "halves", "fields",
          "(z % (1usize << low), z >> low)",
          "(z % (1usize << low), z >> high)"),
    Fault("joined-m", "grouped", "qualified", "exact",
          "let (mv, ms) = decode(mr, y, mmask);",
          "let (mv, ms) = decode(mr, 0, mmask);"),
    Fault("advance", "window", "pull", "valid",
          "pos: next, left: s.left - width, v: s.v - width, word: s.word << width,",
          "pos: next, left: s.left - width, v: s.v - width, word: s.word >> width,"),
    # Lane one incorrectly takes the state just computed for lane zero.
    Fault("lane", "quartets", "emit", "hit",
          "Ok(k)",
          "Ok(if i % 4 == 1 { s.s0 } else { k })"),
    # Leave ordinary command validation intact. Each change admits a
    # legal command for which the fast pair lacks a required bound.
    Fault("pair-source", "grouped", "checked", "pair",
          "if l.value <= 16 && unused >= 16 && m.value != 0 && m.value <= 32",
          "if l.value <= 15 && unused >= 15 && m.value != 0 && m.value <= 32"),
    Fault("pair-literals", "grouped", "checked", "pair",
          "if l.value <= 16 && unused >= 16 && m.value != 0 && m.value <= 32",
          "if l.value <= 17 && unused >= 17 && m.value != 0 && m.value <= 32"),
    Fault("pair-empty", "grouped", "checked", "pair",
          "if l.value <= 16 && unused >= 16 && m.value != 0 && m.value <= 32",
          "if l.value <= 16 && unused >= 16 && distance != 0 && m.value <= 32"),
    Fault("pair-length", "grouped", "checked", "pair",
          "if l.value <= 16 && unused >= 16 && m.value != 0 && m.value <= 32",
          "if l.value <= 16 && unused >= 16 && m.value != 0 && m.value <= 33 && l.value + m.value <= s.left"),
    Fault("pair-room", "grouped", "checked", "pair",
          "&& l.value + 32 <= s.left && m.value <= distance && distance <= written + l.value {",
          "&& l.value + 31 <= s.left && m.value <= 31 && m.value <= distance && distance <= written + l.value {"),
    Fault("pair-overlap", "grouped", "checked", "pair",
          "&& l.value + 32 <= s.left && m.value <= distance && distance <= written + l.value {",
          "&& l.value + 32 <= s.left && (m.value <= distance || distance == 7) && distance <= written + l.value {"),
    # Report a validation error at the end of D instead of the start of L.
    Fault("anchor", "grouped", "qualified", "exact",
          "checked(f, s, written, at, l, m, d, quick)",
          "checked(f, s, written, steps::anchor(f.split, d.pos), l, m, d, quick)"),
    Fault("distance", "grouped", "checked", "exact",
          "let distance = if d.value == 0 { s.distance } else { d.value };",
          "let distance = if d.value == 0 { 0 } else { d.value };"),
    # Even if there is no match, accepting distance zero breaks both
    # the reference answer and the facts promised to the next step.
    Fault("no-match", "grouped", "checked", "exact+allowed",
          "if distance == 0 { return Err((Reason::UnsetDistance, at)); }",
          "if distance == 0 && m.value != 0 { return Err((Reason::UnsetDistance, at)); }"),
    # The three literals in command_priority are enough for distance three
    # even with no earlier output.
    Fault("fresh-literals", "grouped", "checked", "exact",
          "if distance > written + l.value { return Err((Reason::FarDistance, at)); }",
          "if distance > written { return Err((Reason::FarDistance, at)); }"),
    # A short literal source takes priority even if the output is too small.
    Fault("overdraw-first", "grouped", "checked", "exact",
          "if l.value > unused { return Err((Reason::LiteralOverdraw, at)); }",
          "if l.value > unused && l.value <= s.left { return Err((Reason::LiteralOverdraw, at)); }"),
    Fault("overrun-kind", "grouped", "checked", "exact",
          "if l.value > s.left { return Err((Reason::LiteralOverrun, at)); }",
          "if l.value > s.left { return Err((Reason::MatchOverrun, at)); }"),
    Fault("exact-fit", "grouped", "checked", "exact",
          "if l.value + m.value > s.left {",
          "if l.value + m.value >= s.left {"),
)


def clean_revision():
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=normal"]):
        raise ValueError("commit the sources and run from a clean checkout")
    return revision


def copy_packages(tree, revision):
    with tempfile.TemporaryFile() as archive:
        subprocess.run(["git", "archive", revision, "--", *CRATES], stdout=archive, check=True)
        archive.seek(0)
        subprocess.run(["tar", "-xf", "-", "-C", tree], stdin=archive, check=True)
    # Keep all copied edges local. The reference definitions stay unchanged.
    pattern = r"//(" + "|".join(CRATES) + r')(?=[/:"])'
    for crate in CRATES:
        build_file = tree / crate / "BUILD.bazel"
        text = build_file.read_text()
        if crate in ("quartets", "grouped") and text.count('"//window"') != 1:
            raise ValueError(f"unexpected window dependency in {build_file}")
        build_file.write_text(re.sub(pattern, rf"//{tree}/\1", text))


def build(tree, crates, log):
    targets = [f"//{tree}/{crate}:{crate}" for crate in crates]
    with log.open("x") as output:
        return subprocess.run(
            ["bazel", "build", "--show_result=0", "--color=no", "--curses=no", *targets],
            stdout=output, stderr=subprocess.STDOUT,
        ).returncode


def edit(source, fault):
    lines = source.splitlines(keepends=True)
    sites = [n for n, line in enumerate(lines) if line.strip() == fault.before]
    if len(sites) != 1:
        raise ValueError(f"{fault.name}: expected one source line, found {len(sites)}")
    site = sites[0]
    declaration = r"^(?:pub )?(?:asm )?fn "
    start = next(n for n in range(site, -1, -1) if re.match(declaration, lines[n]))
    if not re.match(declaration + rf"{fault.function}\(", lines[start]):
        raise ValueError(f"{fault.name}: edit moved outside {fault.function}")
    lines[site] = lines[site].replace(fault.before, fault.after)
    return "".join(lines), site + 1


def rejection(log, status, path, fault):
    # Bazel can check the library with tests included. Either action must
    # fail on the copied implementation itself, never on a test or dependency.
    label = f"//{path.parents[1]}:{fault.crate}"
    action = re.compile(rf"Checking the theorem of {re.escape(label)}(?:\.tests)? failed: "
                        r"\(Exit 1\): .*error executing RattleTheorem command")
    expected = f"error: `{fault.function}` has goals that its tactic doesn't prove"
    errors, actions, goals, locations, counts = [], [], [], [], []
    with log.open() as stream:
        for line in stream:
            if line.strip() == "ERROR: Build did NOT complete successfully":
                continue
            if line.startswith("ERROR:"):
                actions.append(line.strip())
            elif line.startswith("error:"):
                errors.append(line.strip())
            elif line.lstrip().startswith("--> "):
                locations.append(line.strip())
            elif line.startswith("    goal "):
                goals.append(line.strip().split(" : ", 1)[0])
            elif line.startswith("found "):
                counts.append(line.strip())
    if (status != 1 or not actions or not all(action.search(line) for line in actions)
            or len(errors) != 1 or counts != ["found 1 error"] or len(locations) != 1):
        raise ValueError(f"{fault.name}: unexpected proof failure, see {log}")
    if fault.crate == "four":
        module, line = fault.clause.split(":")
        proof = path.parents[1] / "proofs" / f"{module}.antt"
        messages = ("does not follow from what it read", "finds no proof",
                    "computed as far as they go, the two types differ only",
                    "`rw`: no occurrence of the path's left endpoint")
        if (not locations[0].startswith(f"--> {proof}:{line}:")
                or not any(message in errors[0] for message in messages)):
            raise ValueError(f"{fault.name}: expected failure at {proof}:{line}, see {log}")
        return dict(error=errors[0], location=locations[0], goals=goals)
    if errors != [expected] or not locations[0].startswith(f"--> {path}:"):
        raise ValueError(f"{fault.name}: expected {expected}, got exit {status}, {errors!r}, see {log}")

    # A bad mask fails when constructing the row. Skipping the zero
    # distance check must fail both clauses on the same success return.
    if fault.clause == "invariant_of-result":
        valid = len(goals) == 1 and re.fullmatch(r"goal invariant_of-result, line [0-9]+", goals[0])
    elif fault.clause == "exact+allowed":
        valid = re.fullmatch(r"goal returns-clause-exact, line ([0-9]+)\n"
                             r"goal returns-clause-allowed, line \1", "\n".join(goals))
    elif fault.clause == "positive":
        valid = re.fullmatch(r"goal prove, line [0-9]+\ngoal returns, line [0-9]+", "\n".join(goals))
    else:
        # Rattle can append a branch to a return name. The first unnamed
        # postcondition has no clause suffix. Reject unrelated failures.
        suffix = "" if fault.clause == "value" else f"-clause-{fault.clause}"
        goal = (re.compile(rf"goal {fault.clause}, line [0-9]+")
                if fault.clause in {"loop-j-preserved", "loop-f-preserved"} else
                re.compile(rf"goal returns(?:-(?!clause-)[\w]+)*{suffix}, line [0-9]+"))
        valid = goals and all(goal.fullmatch(item) for item in goals)
    if not valid:
        raise ValueError(f"{fault.name}: expected {fault.clause}, got {goals!r}, see {log}")
    return dict(error=errors[0], location=locations[0], goals=goals)


def check_proofs(tree, folder):
    if build(tree, CRATES, folder / "baseline.log"):
        raise ValueError("baseline build failed")
    try:
        with (folder / "rejections.jsonl").open("x") as report:
            for fault in FAULTS:
                path = tree / fault.crate / "src/lib.rt"
                original = path.read_text()
                mutated, line = edit(original, fault)
                log = folder / f"{fault.name}.log"
                try:
                    path.write_text(mutated)
                    status = build(tree, [fault.crate], log)
                    if status == 0:
                        raise ValueError(f"{fault.name}: mutation passed")
                    detail = rejection(log, status, path, fault)
                finally:
                    path.write_text(original)
                print(json.dumps(dict(**fault._asdict(), line=line, **detail)), file=report, flush=True)
                print(f"Rejected {fault.name} at {fault.crate}::{fault.function}", *detail["goals"], flush=True)
    finally:
        if build(tree, CRATES, folder / "restored.log"):
            raise ValueError("restored build failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result_dir", type=Path, metavar="RESULT_DIR")
    folder = parser.parse_args().result_dir.resolve()
    root = Path.cwd()
    if os.environ.get("COORD_GATE_ACTIVE") != "1" or root != Path(__file__).resolve().parents[1]:
        parser.error("run from the project root inside the rattle gate")
    if folder.is_relative_to(root):
        parser.error("RESULT_DIR must be a new directory outside the checkout")
    revision = clean_revision()
    folder.mkdir()
    (folder / "revision").write_text(revision + "\n")
    Path("build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="window-faults.", dir="build") as temp:
        tree = Path(temp).absolute().relative_to(root)
        copy_packages(tree, revision)
        check_proofs(tree, folder)
    if clean_revision() != revision:
        raise ValueError("checkout changed during the audit")


if __name__ == "__main__":
    main()
