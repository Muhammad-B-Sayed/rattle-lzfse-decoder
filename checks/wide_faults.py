"""Prove the intended wide checks fail on single, controlled mistakes."""

import argparse
import json
import os
from pathlib import Path
import re
import tempfile

from checks import joint
from checks.mutations import CRATES, build, build_joint, changed, copy_packages
from checks.window_faults import clean_revision

PACKAGES = CRATES + ("lmd", "compact", "packed", "packedbook", "four", "chunks", "fastcopy", "fastfse", "grouped", "lanes", "quartets", "window")


def reject(tree, folder, name, path, target, old, new, expected):
    src = tree / path
    original = src.read_text()
    log = folder / f"{name}.log"
    try:
        src.write_text(changed(original, old, new))
        status = build(tree, [target], log)
    finally:
        src.write_text(original)
    message = log.read_text()
    errors = [s for s in message.splitlines() if s.startswith("error:")]
    goals = [s.strip().split(" : ", 1)[0] for s in message.splitlines() if s.startswith("    goal ")]
    if (status != 1 or "RattleTheorem command" not in message
            or not re.search(rf"Checking the theorem of //{re.escape(str(tree))}/{re.escape(target)}(?:\.tests)? failed", message)
            or not expected(message, errors, goals)):
        raise ValueError(f"{name}: unexpected result {status}, {errors!r}, {goals!r}, see {log}")
    print(json.dumps(dict(name=name, target=target, path=path, before=old, after=new,
                          errors=errors, goals=goals)), flush=True)


def copy_guards(source):
    # A changed guard can change the prover's branch suffix. Identify
    # each required call by the source line too, even for the joint guard.
    def goal(call, name):
        line, = [i for i, text in enumerate(source.splitlines(), 1) if text.strip() == call]
        return f"goal {name}, line {line}"

    # The first literal call belongs to the fast 32-byte pair.
    first, second = [i for i, text in enumerate(source.splitlines(), 1)
                     if text.strip() == "short_literal(out, t, end, rest, l);"]
    literal = f"goal short_literal-requires-clause-room, line {first}"
    wide = "short_match(out, cursor, end, m, d, 32);"
    narrow = "short_match(out, cursor, end, m, d, 16);"
    room = goal(wide, "short_match-requires-clause-room")
    full = "short_match(out, cursor, end, m, d, 64);"
    full_range = goal(full, "short_match-then-end-ge64-requires-clause-range")
    admit = goal("qualified(out, t, end, bytes, used, l, m, d, quick);",
                 "qualified-requires-clause-pair")
    return (
        ("empty-pair", "let quick = m != 0 && m <= d", "let quick = m <= d", [admit]),
        ("literal-tail", "bytes.len() - used >= 16", "bytes.len() - used >= 15", [admit]),
        ("literal-count", "l <= 16 && bytes.len()", "l <= 17 && bytes.len()", [admit]),
        ("pair-end", "t + l + 32 ≤ end", "t + l + 32 ≤ length out.old", [literal, room]),
        ("match32-end", "t + l + 32 ≤ end", "t + l + 31 ≤ end", [room]),
        ("match32-overlap", "(m ≤ 32) × (m ≤ d)", "(m ≤ 32) × (m ≤ d + 1)",
         [goal(wide, "short_match-requires-clause-range")]),
        ("match64-overlap", "m > 32 && m <= d", "m > 32 && (m <= d || d == 33)", [full_range]),
        ("match64-range", "m <= 64 && end - cursor", "m <= 65 && end - cursor", [full_range]),
        ("match64-end", "end - cursor >= 64", "end - cursor >= 63",
         [goal(full, "short_match-then-end-ge63-requires-clause-room")]),
        ("match-end", "end - cursor >= 16", "end - cursor >= 15",
         [goal(narrow, "short_match-then-end-ge15-requires-clause-room")]),
        ("match-overlap", "m <= 16 && m <= d", "m <= 16 && (m <= d || d == 3)",
         [goal(narrow, "short_match-then-end-ge16-requires-clause-range")]),
    )


def check(tree, folder):
    targets = ["fastcopy:wide.avx2", "fastcopy:wide.avx512"]
    if build(tree, targets, folder / "baseline.log"):
        raise ValueError("baseline build failed")
    try:
        for v in ("avx2", "avx512"):
            source = (tree / "fastcopy/src/lib.rt").read_text()
            for label, before, after, expected in copy_guards(source):
                fn = "emit" if label in {"empty-pair", "literal-tail", "literal-count"} else "qualified"

                def rejected_in_emit(msg, errors, goals):
                    return (errors == [f"error: `{fn}` has goals that its tactic doesn't prove"]
                            and goals == expected)

                reject(tree, folder, f"{label}-{v}", "fastcopy/src/lib.rt", f"fastcopy:wide.{v}",
                       before, after, rejected_in_emit)
            # The wrong source still fits in the allocation. Only the
            # required bytes of the match distinguish it from the right one.
            reject(tree, folder, f"snapshot-{v}", "fastcopy/src/lib.rt", f"fastcopy:wide.{v}",
                   "core::slice::copy_run(out, t - d, t, width);",
                   "core::slice::copy_run(out, 0, t, width);",
                   lambda msg, errors, goals: len(errors) == 1 and "`short_match`" in errors[0] and
                   [g.split(",")[0] for g in goals] == ["goal returns-clause-written"])
            reject(tree, folder, f"boundary-{v}", "fastcopy/src/lib.rt", f"fastcopy:wide.{v}",
                   "WIDTH <= end - (t + k)", "WIDTH - 1 <= end - (t + k)",
                   lambda msg, errors, goals: len(errors) == 1 and "repeat" in errors[0] and
                   [g.split(",")[0] for g in goals] == [
                       "goal burst-requires-clause-room", "goal burst-then-end-requires-clause-room"])
            reject(tree, folder, f"period-{v}", "fastcopy/src/lib.rt", f"fastcopy:wide.{v}",
                   "step += step;", "step += 1;",
                   lambda msg, errors, goals: len(errors) == 1 and "repeat" in errors[0] and
                   [g.split(",")[0] for g in goals] == ["goal blocks-preserved"])
            # Change just the encoded match load. The fallback definition,
            # store, proof, other two leaves and other width stay untouched.
            proof = tree / "lanes/proofs/Lib.antt"
            line, = [i for i, s in enumerate(proof.read_text().splitlines(), 1)
                     if "within 0 source" in s]
            reject(tree, folder, f"load-{v}", f"lanes/src/{v}.rt", f"lanes:lanes.{v}",
                   "(indexed rdi rcx 1 0)", "(indexed rdi rdx 1 0)",
                   lambda msg, errors, goals: len(errors) == 1 and not goals and f"{proof}:{line}:" in msg
                   and "effective (indexed rdi rdx size8 0) (registers_at entry) ≡ entry.general rdi + 1 * source" in errors[0])
    finally:
        if build(tree, targets, folder / "restored.log"):
            raise ValueError("restored build failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("action", choices=("mutate", "joint"))
    args = parser.parse_args()
    folder = args.folder.resolve()
    if (os.environ.get("COORD_GATE_ACTIVE") != "1" or Path.cwd() != Path(__file__).resolve().parents[1]
            or folder.is_relative_to(Path.cwd())):
        parser.error("run from the project root under the rattle gate with a new external folder")
    revision = clean_revision()
    folder.mkdir()
    (folder / "revision").write_text(revision + "\n")
    Path("build").mkdir(exist_ok=True)
    if args.action == "mutate":
        with tempfile.TemporaryDirectory(prefix="wide-fault.", dir="build") as tmp:
            tree = Path(tmp).resolve().relative_to(Path.cwd())
            copy_packages(tree, revision, ("lanes", "fastcopy"))
            check(tree, folder)
    else:
        for variant in ("avx2", "avx512"):
            item = folder / variant
            item.mkdir()
            (item / "revision").write_text(revision + "\n")
            with tempfile.TemporaryDirectory(prefix="wide-joint.", dir="build") as tmp:
                tree = Path(tmp).resolve().relative_to(Path.cwd())
                copy_packages(tree, revision, PACKAGES)
                build_joint(tree, item, variant)
            joint.check(item, variant)
    if clean_revision() != revision:
        raise ValueError("checkout changed during the audit")


if __name__ == "__main__":
    main()
