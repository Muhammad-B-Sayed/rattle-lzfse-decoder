"""Require local theorem failures at the intended proof, then retest unchanged code."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from checks.window_faults import clean_revision

src = Path("lmd")
changes = [
    ("word-position", "sub r10 (imm 57)", "sub r10 (imm 56)", "Extract", "stream"),
    ("literal-mask", "pdep r12 rcx r12", "pdep r12 rcx r13", "Extract", "literal_length"),
    ("next-m", "shr r13 18", "shr r13 17", "Extract", "match_length"),
    ("sticky", "cmove r15 rcx", "cmovne r15 rcx", "Extract", "distance"),
    ("too-near", "cmp r15 (imm 32)", "cmp r15 (imm 31)", "Copy", "big_arm"),
    (
        "match-origin",
        "sub r10 r15,\n            jb 14",
        "sub r10 rax,\n            jb 14",
        "Copy",
        "choose",
    ),
    (
        "stale",
        "vmovups ymm14 (indexed r8 r10 1 0),\n            vmovups (indexed r8 rcx 1 0) ymm14",
        "vmovups ymm14 (indexed r8 rbp 1 0),\n            vmovups (indexed r8 rcx 1 0) ymm14",
        "Copy",
        "short",
    ),
    ("stride", "add r10 (imm 32)", "add r10 (imm 31)", "Move", "repeat"),
    (
        "final-write",
        "vmovups (indexed r8 r11 1 0) ymm14",
        "vmovups (indexed r8 r11 1 1) ymm14",
        "Move",
        "final",
    ),
    ("anchor", "vmovq r11 xmm6", "vmovq r11 xmm9", "Exit", "defer_exit"),
    ("pending", "mov (at rcx 72) rsi", "mov (at rcx 72) rax", "Exit", "defer_exit"),
    ("double-count", "sub rax (imm 1)", "sub rax (imm 2)", "Loop", "completed"),
    ("returned-pos", "mov (at rsi 0) r9", "mov (at rsi 0) r12", "Exit", "end"),
]


def digest(root):
    return {
        str(f.relative_to(root)): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in sorted(root.rglob("*"))
        if f.is_file()
    }


def within_function(source, name, line):
    lines = source.splitlines()
    pattern = r"^  (?:  )?(?:pub )?([a-z_][a-z_0-9]*) : "
    current = None
    for text in lines[:line]:
        match = re.match(pattern, text)
        if match:
            current = match[1]
    return current == name


def run(dest, root, tag, test=False):
    flags = (
        ["test", f"//{root}:lmd_test", "--nocache_test_results", "--test_output=errors"]
        if test
        else ["build", f"//{root}:lmd", "--show_result=0"]
    )
    path = dest / (tag + ".log")
    with path.open("xb") as log:
        result = subprocess.run(["bazel", *flags], stdout=log, stderr=subprocess.STDOUT)
    return result.returncode, path.read_text()


def rejected(root, proof, name, log, label):
    action = rf"Checking the theorem of //{re.escape(str(root))}:lmd(?:\.tests)? failed: \(Exit 1\): .*error executing RattleTheorem command"
    locations = re.findall(r"^ +--> (.*?):(\d+):(\d+)", log, re.M)
    errors = re.findall(r"^error: (.*)", log, re.M)
    expected = root / "proofs" / (proof + ".antt")
    match = all(
        path == str(expected) and within_function(expected.read_text(), name, int(line))
        for path, line, _ in locations
    )
    semantic = all(
        re.search(
            "does not follow|finds no proof|types first differ|two types differ|cannot prove|expected type",
            message,
        )
        for message in errors
    )
    if (proof, name) == ("Extract", "distance"):
        semantic = (
            len(errors) == 1
            and "give a proof" in errors[0]
            and "cond (not (is_eq (compare third.0 0))) (slot state 6) third.0" in log
            and "(packet it.rows it.span state).6" in log
        )
    if label == "anchor":
        semantic = (
            len(errors) == 1
            and "two sides first differ" in errors[0]
            and "lane size64 0 (s.vector 6)` (left) and `lane size64 0 (s.vector 9)" in log
        )
    if label == "pending":
        semantic = (
            len(errors) == 1
            and "stored size64 9 1 (s.general rsi)" in errors[0]
            and "stored size64 9 1 (s.general rax)" in errors[0]
        )
    return bool(
        len(re.findall(action, log)) == 1
        and locations
        and match
        and semantic
        and len(locations) == len(errors)
        and f"found {len(errors)} error" in log
    )


def main(dest):
    if (
        os.environ.get("COORD_GATE_ACTIVE") != "1"
        or Path.cwd() != Path(__file__).resolve().parents[1]
        or dest.resolve().is_relative_to(Path.cwd())
    ):
        sys.exit("Use an external directory under the host coordinator at the repository root")
    revision = clean_revision()
    manifest = digest(src)
    dest.mkdir()
    (dest / "revision").write_text(revision + "\n")
    Path("build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir="build") as tmp:
        root = Path(tmp).resolve().relative_to(Path.cwd()) / "lmd"
        shutil.copytree(src, root)
        driver = root / "src/driver.rt"
        original = driver.read_text()
        if not all(original.count(a) == 1 for _, a, _, _, _ in changes):
            sys.exit("Check unique mutation anchors")
        if run(dest, root, "baseline", True)[0]:
            sys.exit("Unchanged program failed")
        checks = []
        for label, a, b, proof, name in changes:
            try:
                driver.write_text(original.replace(a, b))
                status, log = run(dest, root, label)
            finally:
                driver.write_text(original)
            ok = status == 1 and rejected(root, proof, name, log, label)
            print(label, ok, flush=True)
            checks.append(dict(name=label, before=a, after=b, proof=proof, function=name, ok=ok))
        restored = digest(root) == manifest == digest(src) and run(dest, root, "restored", True)[0] == 0
        (dest / "summary.json").write_text(
            json.dumps(dict(files=manifest, checks=checks, restored=restored), indent=2)
        )
        if not restored or len(checks) != len(changes) or not all(check["ok"] for check in checks):
            sys.exit("Incomplete or unexpected result")
    if clean_revision() != revision:
        sys.exit("Checkout changed during verification")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
