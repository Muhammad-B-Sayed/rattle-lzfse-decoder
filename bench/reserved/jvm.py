"""Record HotSpot compilation, deoptimization and bytecode on a development file."""

import argparse
import os
from pathlib import Path
import re
import shlex
import subprocess
from zipfile import ZipFile

from bench.development import load, locked_inputs, pin
from bench.requests import Mode, digest, validate
from bench.reserved import clock
from bench.reserved.prepare import request

INSPECT = """import org.jetbrains.org.objectweb.asm.ClassReader
import org.jetbrains.org.objectweb.asm.util.TraceClassVisitor
import java.io.File
import java.io.PrintWriter
fun main(args: Array<String>) {
    ClassReader(File(args[0]).readBytes()).accept(TraceClassVisitor(PrintWriter(System.out)), 0)
}
"""


def bytecode(work, out):
    out.mkdir()
    java = (work / "java.path").read_text().strip()
    deps = work / "deps"
    cp = f"{deps}/kotlin-compiler-embeddable.jar:{deps}/kotlin-stdlib.jar"
    with ZipFile(work / "bin/mach.jar") as jar:
        (out / "MachKt.class").write_bytes(jar.read("MachKt.class"))
    (out / "Inspect.kt").write_text(INSPECT)
    subprocess.run([java, "-Xmx1g", "-cp", f"{deps}/*",
                    "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler", "-no-reflect", "-no-stdlib",
                    "-jvm-target", "21", "-cp", cp, "-d", out / "inspect.jar", out / "Inspect.kt"],
                   check=True)
    with (out / "method.txt").open("x") as target:
        subprocess.run([java, "-cp", f"{out}/inspect.jar:{cp}", "InspectKt", out / "MachKt.class"],
                       stdout=target, check=True)


def inspect(base, out):
    from bench.measure import Machine
    work = base / "remaining"
    launcher = work / "bin/machlator"
    meta = load(work / "all/inventory.json")
    if digest(launcher) != meta["programs"]["machlator"]:
        raise ValueError("changed launcher")
    for file in ("bin/mach.jar", "deps/kotlin-stdlib.jar"):
        if digest(work / file) != meta["support_files"][file]:
            raise ValueError("changed jar")
    with ZipFile(work / "bin/mach.jar") as jar:
        if jar.read("MachKt.class") != (out / "MachKt.class").read_bytes():
            raise ValueError("different class")
    command = shlex.split(launcher.read_text().splitlines()[1])
    if command[0] != "exec" or command[-2:] != ["MachKt", "$@"]:
        raise ValueError("different entry point")
    clock.install(clock.isolate())
    machine = Machine(6, base / "full-native-1/host")
    names, files, records, *_ = locked_inputs()
    data = bytearray(request(base, files, records, names[0], Mode.WARM))
    evidence = {}
    for mode in (Mode.WARM, Mode.BLANK, Mode.CLOCK_PAIR):
        data[4] = mode
        packet = out / mode.name
        xml, asm = packet.with_suffix(".xml"), packet.with_suffix(".asm")
        if packet.exists() or xml.exists() or asm.exists():
            raise ValueError("preserve earlier diagnostics")
        packet.write_bytes(data)
        flags = ["-XX:+UnlockDiagnosticVMOptions", "-XX:+PrintCompilation", "-XX:+LogCompilation",
                 "-XX:LogFile="+str(xml), "-XX:CompileCommand=print,MachKt::run",
                 "-XX:CompileCommand=print,MachKt::decode"]
        machine.snapshot()
        with asm.open("xb") as stream:
            subprocess.run([command[1], *flags, *command[2:-1], packet], stdout=stream,
                           stderr=subprocess.STDOUT, check=True, timeout=90)
        machine.snapshot()
        text = asm.read_text()
        event = xml.read_text()
        # HotSpot may log additional compilations during VM shutdown.
        reply, = [line for line in text.splitlines() if line.startswith("OK ")]
        validate((reply + "\n").encode(), data)
        osr = sorted({int(x) for x in re.findall(
            r"Compiled method .*MachKt::run @ (\d+)", text)})
        if (401 not in osr or any(405 < x < 750 for x in osr)
                or "bci='405' method='MachKt run " not in event
                or "MachKt::run@712" not in text or "MachKt::run@715" not in text
                or "MachKt::run@679" not in text or text.count("os::javaTimeNanos()") < 3):
            raise ValueError("inspect the changed JVM compilation path")
        evidence[mode.name] = dict(osr=osr, request=digest(packet), assembly=digest(asm),
                                   compilation=digest(xml))
        print(mode.name, "four slots, loop entries", osr)
    pin(out / "evidence.json", dict(family=names[0], driver=digest(launcher),
        java=digest(command[1]), jar=digest(work / "bin/mach.jar"), bytecode=digest(out / "method.txt"),
        modes=evidence, clock=clock.identity()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["bytecode", "inspect"])
    parser.add_argument("base", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        parser.error("use the host gate")
    if args.action == "bytecode":
        bytecode(args.base.resolve() / "remaining", args.out.resolve())
    else:
        inspect(args.base.resolve(), args.out.resolve())
