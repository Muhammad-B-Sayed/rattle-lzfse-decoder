"""Small exact-output checks for dependencies across LZFSE blocks."""

import os
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

from bench.development import pin
from bench.requests import digest, packet, validate
from oracle.apple import load_lib, ref_decode
from oracle.framing import EOS, inspect
from oracle.phase4.cases import fse_literals, match


def fixtures():
    # Every suffix from 1 through 65 is distinct. The second block has
    # no literals, so the requested match must begin in the prior block.
    seed = bytes(range(256))
    for version in (1, 2):
        start, original = fse_literals(version, seed)
        if not start.endswith(EOS) or original != seed:
            raise ValueError("wrong seed")
        for distance in (1, 7, 8, 9, 15, 16, 17, 31, 32, 33, 63, 64, 65):
            length = 2 * distance + 1
            stream = start[: -len(EOS)] + match(version, distance, length) + EOS
            want = seed + seed[-distance:] * 2 + seed[-distance:][:1]
            yield f"v{version}-d{distance}", stream, want


def check_history(folder, programs):
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        raise ValueError("use the rattle profile")
    apple = load_lib()
    result = {}
    with tempfile.TemporaryDirectory(dir="/dev/shm") as tmp:
        path = Path(tmp) / "request"
        for name, stream, want in fixtures():
            frames, error = inspect(stream)
            if (
                error
                or [f.tag for f in frames] != ["bvx" + name[1]] * 2 + ["bvx$"]
                or ref_decode(apple, stream, len(want)) != want
            ):
                raise ValueError(f"invalid cross-block fixture {name}")
            blob = packet(stream, want, 3)
            h = sha256(blob).hexdigest()
            path.write_bytes(blob)
            statuses = {}
            for key, (exe, expected) in programs.items():
                completed = subprocess.run(
                    [exe, path], capture_output=True, stdin=subprocess.DEVNULL, timeout=15, check=False
                )
                if digest(exe) != expected or digest(path) != h:
                    raise ValueError("changed program or input")
                if completed.returncode == 0:
                    validate(completed.stdout, blob)
                    if completed.stderr:
                        raise ValueError("unexpected driver diagnostics")
                statuses[key] = completed.returncode
            result[name] = {"request": h, "status": statuses}
    pin(folder / "cross-block.json", result)
    for k in programs:
        print(
            k,
            "cross-block checks",
            sum(row["status"][k] == 0 for row in result.values()),
            "of",
            len(result),
        )
    return result
