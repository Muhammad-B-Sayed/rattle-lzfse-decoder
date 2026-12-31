"""Inspect Bazel proof actions and the exact published scalar test executables."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import sys

COMMON = {
    "wire", "headers", "format/steps", "tables", "weights", "format/dictionary",
    "backward", "format/literals", "format/copies", "format/triples", "format/commands",
    "format/body", "format", "render", "wide", "slicevn", "slicefse", "sliced",
}
PROGRAMS = {"//cli:scalar": COMMON | {"args"}, "//probe:scalar": COMMON, "//checks:pages": set()}
STANDALONE = {"capacity"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def inspect_actions(folder):
    roots = " + ".join([*PROGRAMS, "//capacity"])
    query = f'mnemonic("Rattle(Verdict|Theorem|Typing)", deps({roots}))'
    blob = subprocess.check_output(["bazel", "aquery", query, "--output=jsonproto"])
    report = json.loads(blob)
    labels = {t["id"]: t["label"].lstrip("@") for t in report["targets"]}
    actions, verdicts = {}, {}
    for a in report["actions"]:
        label = labels[a["targetId"]]
        if not label.startswith("//"):
            continue
        package, name = label[2:].split(":")
        args = a["arguments"]
        kind = a["mnemonic"]
        forbidden = [arg for arg in args if arg.startswith(
            ("--axiom", "--unproved", "--foreign", "--skip", "--sliced"))]
        require(not forbidden, f"{label}: {forbidden}")
        # _run_crate_step in the pinned proofs.bzl leaves source dependency
        # tracking to Bazel. This option must not reach typing or verdict.
        require(args.count("--untracked") == int(kind == "RattleTheorem"),
                f"{label}: unexpected source tracking options for {kind}")
        actions.setdefault(package, set()).add(kind)
        if kind != "RattleVerdict":
            continue
        require(label in PROGRAMS and label not in verdicts, f"unexpected verdict {label}")
        require({"verdict", "--no-fallback", "-O3", "--whole-program"} <= set(args), label)
        require(args.count("--processor") == 1 and
                args[args.index("--processor")+1] == "x86-64-v3", f"{label} processor")
        typed = [arg.split("/bin/", 1)[-1] for arg in args if arg.endswith(".typing")]
        expected = {f"{p}/{Path(p).name}.typing" for p in PROGRAMS[label]}
        require(set(typed) == expected and len(typed) == len(expected),
                f"{label}: unexpected proof graph {sorted(set(typed) ^ expected)}")
        require(any(i.endswith(f"/{package}/{name}.theorem") for i in args), f"{label} theorem")
        exe = Path("bazel-bin") / package / name
        published = exe.read_bytes()
        require(published == Path(f"{exe}.verdict").read_bytes(), f"{label} binary")
        axioms = Path(f"{exe}.verdict.axioms")
        require(not axioms.exists() or not axioms.read_bytes().strip(), f"{label} axioms")
        dynamic = subprocess.check_output(["readelf", "-d", exe], text=True)
        require("NEEDED" not in dynamic, f"{label} external dependency")
        disassembly = subprocess.check_output(["objdump", "-d", "-M", "intel",
                                               "--no-show-raw-insn", exe])
        (folder / f"{package}_{name}.asm").write_bytes(disassembly)
        verdicts[label] = dict(sha256=sha256(published).hexdigest(), typing=sorted(typed),
                                processor="x86-64-v3", extra_axioms=0)
    require(verdicts.keys() == PROGRAMS.keys(), "missing program")
    for package in STANDALONE | set.union(*PROGRAMS.values()):
        require({"RattleTheorem", "RattleTyping"} <= actions.get(package, set()),
                f"missing check for {package}")
    for label in PROGRAMS:
        require("RattleTheorem" in actions[label[2:].split(":")[0]], label)
    require(len({v["sha256"] for v in verdicts.values()}) == len(PROGRAMS),
            "two programs have the same bytes")
    return dict(programs=verdicts, standalone=sorted(STANDALONE))


def sources():
    files = subprocess.check_output(["git", "ls-files", "*.rt", "*.antt", "*.bzl", "*BUILD.bazel"],
                                    text=True)
    for filename in files.splitlines():
        text = Path(filename).read_text()
        require(not re.search(
            r"\b(?:proved|proves_on_build)\s*=\s*False|\b(?:axioms|unproved|unproved_tests|"
            r"cc_deps|rust_deps|shims|sliced)\s*=|#\[(?:partial|unproved|skip)|"
            r'\b(?:postulate|axiom|admit|sorry)\b|\bextern\s+"', text), filename)
        if filename.endswith(".rt") and not filename.startswith(("probe/", "checks/", "cli/")):
            require("#[unconfined]" not in text and "unsafe {" not in text, filename)
    for package in ("wide", "slicevn", "slicefse", "sliced", "capacity"):
        require("#![total]" in Path(package, "src", "lib.rt").read_text(), package)


if __name__ == "__main__":
    require(os.environ.get("COORD_GATE_ACTIVE") == "1", "run under the rattle gate")
    sources()
    print(json.dumps(inspect_actions(Path(sys.argv[1])), sort_keys=True))
