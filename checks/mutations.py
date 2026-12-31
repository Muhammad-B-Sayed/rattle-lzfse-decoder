"""Change one implementation at a time in a disposable copy. Run inside the gate."""

import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

CRATES = ("args", "backward", "cli", "decoder", "format", "fse", "headers", "lzvn",
          "probe", "render", "sliced", "slicefse", "slicevn", "tables", "weights", "wide", "wire")
# The injected change must fail at its own proof obligation.
CHANGES = (
    ("literal", "wide", "let tail = out.split_at_mut(t).1;",
     "if xs.len() == 17 { return; }\n    let tail = out.split_at_mut(t).1;", "overwrite"),
    ("match", "wide", "let b = out[t + i - d];", "let b = out[t + i - d] ^ 1;", "repeat"),
    ("distance", "slicevn", "last = op.distance;", "last = 0;", "block"),
    ("command", "slicefse", "wide::emit(out, written, end, xs, s.used, t.l.value, t.m.value, t.distance);",
     "if t.distance != 1 {\n"
     "            wide::emit(out, written, end, xs, s.used, t.l.value, t.m.value, t.distance);\n"
     "        }", "write"),
    ("publication", "sliced", "return Ok(n);", "return Ok(0);", "decode_into"),
)


def changed(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"not a unique edit: {old!r}")
    return source.replace(old, new)


def copy_packages(tree, revision, crates=CRATES):
    with tempfile.TemporaryFile() as archive:
        subprocess.run(["git", "archive", revision, "--", *crates], stdout=archive, check=True)
        archive.seek(0)
        subprocess.run(["tar", "-xf", "-", "-C", tree], stdin=archive, check=True)
    pattern = r"//(" + "|".join(crates) + r')(?=[/:"])'
    for file in tree.rglob("BUILD.bazel"):
        file.write_text(re.sub(pattern, rf"//{tree}/\1", file.read_text()))


def build(tree, targets, log):
    with log.open("x") as output:
        status = subprocess.run(["bazel", "build", "--show_result=0",
                                 *(f"//{tree}/{name}" for name in targets)],
                                stdout=output, stderr=subprocess.STDOUT).returncode
    return status


def check_proofs(tree, folder):
    targets = ["sliced", "cli:scalar", "probe:scalar"]
    if build(tree, targets, folder / "baseline.log"):
        raise ValueError("baseline build failed")
    for name, crate, old, replacement, fn in CHANGES:
        path = tree / crate / "src/lib.rt"
        source = path.read_text()
        log = folder / f"{name}.log"
        path.write_text(changed(source, old, replacement))
        try:
            if not build(tree, [crate], log):
                raise ValueError(f"{name}: mutation passed")
            message = log.read_text()
            goal = f"error: \x60{fn}\x60 has goals" in message and "    goal " in message
            if fn == "write":
                # A hand-written preservation proof fails in its final tactic.
                proof = tree / crate / "proofs/Lib.antt"
                line, = [n for n, s in enumerate(proof.read_text().splitlines(), 1)
                         if "grind (with_elements, length-take_of_le, next)" in s]
                goal = f"{proof}:{line}:" in message and "found no proof" in message
            if not goal:
                raise ValueError(f"{name}: unrelated failure, see {log}")
            print(f"Rejected {name} at {crate}::{fn}", flush=True)
        finally:
            path.write_text(source)
    if build(tree, targets, folder / "restored.log"):
        raise ValueError("restored build failed")


def build_joint(tree, folder, variant="scalar"):
    # Use the same known distinguishing input as the Phase 3 audit. In a
    # private copy both the rule and the program use the wrong distance.
    edits = (
        ("format/steps/specs/Lib.antt", "(Ok d)))))",
         "(Ok (cond (eqb d 65536) (cond (eqb written 65536) 65535 d) d))))))"),
        ("format/steps/src/lib.rt", "    Ok(d)\n}",
         "    if d == 65536 && written == 65536 { return Ok(65535); }\n    Ok(d)\n}"),
    )
    if variant in ("avx2", "avx512"):
        # Both distinguishing streams have zero literals. Inject the wrong
        # rule specifically there. The assembly path requires at least 16
        # unused literal bytes, so its proof still checks the real fast loop.
        edits = (
            ("format/steps/specs/Lib.antt", "(Ok d)))))",
             "(Ok (cond (eqb unused 0) (cond (eqb d 65536) (cond (eqb written 65536) 65535 d) d) d))))))"),
            ("format/steps/src/lib.rt", "    Ok(d)\n}",
             "    if unused == 0 && d == 65536 && written == 65536 { return Ok(65535); }\n    Ok(d)\n}"),
        )
        decision = "let distance = if d.value == 0 { s.distance } else { d.value };"
        wrong = "let wrong = if unused == 0 && distance == 65536 && written == 65536 { 65535 } else { distance };"
        edits += (
            ("grouped/src/lib.rt", decision, decision + "\n    " + wrong),
            ("grouped/src/lib.rt", "return Ok(Triple { l, m, d, distance });",
             "return Ok(Triple { l, m, d, distance: wrong });"),
            ("grouped/src/lib.rt", "    Ok(Triple { l, m, d, distance })",
             "    Ok(Triple { l, m, d, distance: wrong })"),
        )
    for path, old, replacement in edits:
        file = tree / path
        file.write_text(changed(file.read_text(), old, replacement))
    if build(tree, [f"cli:{variant}", f"probe:{variant}"], folder / "joint.log"):
        raise ValueError("joint change did not prove")
    for package, name in (("cli", f"wrong-{variant}"), ("probe", "wrong-probe")):
        program = Path("bazel-bin") / tree / package / variant
        blob = program.read_bytes()
        if blob != Path(f"{program}.verdict").read_bytes():
            raise ValueError("mutated executable differs from verdict")
        target = folder / name
        with target.open("xb") as f:
            f.write(blob)
        target.chmod(0o700)
        print(f"Joint rule and implementation change proved. Check {target} with the original oracle.")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1" or not Path("UPSTREAM.lock").exists():
        raise SystemExit("run from the project root under the rattle gate")
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    subprocess.run(["git", "diff", "--exit-code", revision, "--", *CRATES], check=True)
    args.folder.mkdir()
    (args.folder / "revision").write_text(revision + "\n")
    Path("build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="scalar-control.", dir="build") as path:
        tree = Path(path).relative_to(Path.cwd()) if Path(path).is_absolute() else Path(path)
        copy_packages(tree, revision)
        check_proofs(tree, args.folder)
        build_joint(tree, args.folder)


if __name__ == "__main__":
    main()
