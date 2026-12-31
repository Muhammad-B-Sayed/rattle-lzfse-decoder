"""Check the validity adapter's sparse memory assumption under the Rattle gate."""

import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile

LARGE = 1 << 32
SMALL = 8192


def launch(name, argv, expected, stdout=b"", stderr=b""):
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err) as proc:
            _, status, usage = os.wait4(proc.pid, 0)
            proc.returncode = os.waitstatus_to_exitcode(status)
        out.seek(0)
        err.seek(0)
        actual = proc.returncode, out.read(len(stdout)+1), err.read(len(stderr)+1)
        if actual != (expected, stdout, stderr):
            raise ValueError(f"{name}: {actual!r}")
    row = dict(test=name, exit=proc.returncode, max_kib=usage.ru_maxrss,
               minor=usage.ru_minflt, major=usage.ru_majflt)
    print(json.dumps(row, sort_keys=True), flush=True)
    if not 0 < usage.ru_maxrss < 128*1024 or usage.ru_minflt >= 16384:
        raise ValueError("unexpected page sweep or invalid accounting")
    return row


def decode(folder, binary, name, data, limit, result, error=b""):
    packet, output = folder / "input", folder / "output"
    packet.write_bytes(data)
    argv = [binary, "decode", packet, output, "--max-output", str(limit)]
    row = launch(name, argv, 18 if error else 0, stderr=error)
    if result is None:
        if output.exists():
            raise ValueError("output after failure")
    else:
        if output.stat().st_size != len(result) or output.read_bytes() != result:
            raise ValueError("wrong output")
        output.unlink()
    return row


def main():
    if os.getenv("COORD_GATE_ACTIVE") != "1":
        raise SystemExit("Use the rattle profile under gate.py")
    pages = Path("bazel-bin/checks/pages")
    cli = Path("bazel-bin/cli/scalar")
    for binary in (pages, cli):
        blob = binary.read_bytes()
        if blob != Path(str(binary) + ".verdict").read_bytes():
            raise ValueError("published executable differs from verdict")
        print(json.dumps(dict(binary=str(binary), sha256=hashlib.sha256(blob).hexdigest())))
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        results = {}
        for label, cap in (("small", SMALL), ("large", LARGE)):
            results[label] = [
                launch(f"ends.{label}", [pages, label], 0, b"*%"),
                decode(folder, cli, f"empty.{label}", b"bvx$", cap, b""),
                decode(folder, cli, f"one.{label}", b"bvx-\1\0\0\0Abvx$", cap, b"A"),
            ]
        undefined = struct.pack("<4sIIQ", b"bvxn", LARGE - 1, 8, 0x70) + b"bvx$"
        for limit in (LARGE - 1, LARGE, 2**64-1):
            decode(folder, cli, f"undefined.{limit}", undefined, limit, None, b"ERR undefined 12\n")
        for small, large in zip(results["small"], results["large"], strict=True):
            if (large["max_kib"] > small["max_kib"] + 32768
                    or large["minor"] > small["minor"] + 8192):
                raise ValueError("large allocation is not lazy")


if __name__ == "__main__":
    main()
