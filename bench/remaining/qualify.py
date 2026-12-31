"""Exercise every specified build on the full untimed pool and cross-block fixtures."""

import os
import sys
import tempfile
from pathlib import Path

from bench.development import pin
from bench.qualify import qualify
from bench.requests import digest, packet, verify
from bench.secondary.history import fixtures


def check(base, out, programs):
    with tempfile.TemporaryDirectory(dir="/dev/shm") as folder:
        request = Path(folder) / "packet"
        result = qualify(base / "sources", base / "apple-pool", request, programs)
        pin(out / "qualified.json", result)
        cases = {}
        for name, stream, expected in fixtures():
            row = {}
            for key, (exe, h, _) in programs.items():
                try:
                    verify(exe, request, packet(stream, expected, 3))
                except (OSError, ValueError) as err:
                    row[key] = str(err)
                else:
                    row[key] = "ok"
            cases[name] = row
        pin(out / "history.json", cases)
    for key, (exe, h, _) in programs.items():
        if digest(exe) != h:
            raise ValueError("binary changed")
        entry = result["programs"][key]
        print(
            key,
            len(entry["passed"]),
            "primary",
            sum(c[key] == "ok" for c in cases.values()),
            "history",
        )


if __name__ == "__main__":
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        raise SystemExit("use the rattle gate")
    base, out = map(Path, sys.argv[1:3])
    paths = list(map(Path, sys.argv[3:]))
    if not paths or len({p.name for p in paths}) != len(paths):
        raise ValueError("need distinct programs")
    out.mkdir()
    check(base, out, {p.name: (p, digest(p), None) for p in paths})
