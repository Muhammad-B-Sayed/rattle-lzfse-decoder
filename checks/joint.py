"""Require the original comparison to reject a jointly changed decoder and rule."""

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys


def check(directory, variant="scalar"):
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        raise SystemExit("run under the rattle gate")
    directory = directory.resolve(strict=True)
    binary = directory / f"wrong-{variant}"
    probe = directory / "wrong-probe"
    if not binary.is_file() or not probe.is_file():
        raise ValueError("build the joint mutation first")
    revision = (directory / "revision").read_text().strip()
    if subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip() != revision:
        raise ValueError("run from the same revision as the mutation")
    subprocess.run(["git", "diff", "--exit-code", revision, "--",
                    "oracle", "UPSTREAM.lock", "format", "sliced", "slicefse", "slicevn",
                    "wide", "cli", "probe"], check=True)
    # Require the direct checker to reach the affected case and reject its
    # bytes. A CLI parsing failure or unrelated crash must not count.
    fault = subprocess.run([sys.executable, "-B", "-m", "oracle.phase4.verify",
                            "--candidate", probe], capture_output=True)
    detail = b"period.65536.v1: prefix at call 1"
    if (fault.returncode != 2 or fault.stdout
            or not fault.stderr.endswith(b": error: " + detail + b"\n")):
        raise ValueError(f"unexpected probe failure: {fault.returncode} {fault.stderr[-256:]!r}")
    with (directory / "probe-rejection.json").open("x") as report:
        print(json.dumps(dict(binary=hashlib.sha256(probe.read_bytes()).hexdigest(),
                              failure=detail.decode(), revision=revision)), file=report)
    print("Native memory probe rejected", detail.decode(), flush=True)
    subprocess.run([sys.executable, "-B", "-m", "oracle.phase4.verify", "--preflight"], check=True)
    result = subprocess.run([sys.executable, "-B", "oracle/run_diff.py", "--candidate", binary,
                             "--timeout", "40"], capture_output=True)
    if result.returncode != 1 or result.stderr:
        raise ValueError(f"wrong rejection: exit {result.returncode} {result.stderr[:256]!r}")
    start, row, end = map(json.loads, result.stdout.splitlines())
    if (start["candidate"] != hashlib.sha256(binary.read_bytes()).hexdigest()
            or start["revision"] != revision
            or start["dirty"] or row["trial"] != "past.65536.0.v1/decode"
            or row["failure"] != "bytes byte=65536" or end["summary"]["mismatches"] != 1):
        raise ValueError(f"unrelated failure: {row!r}")
    with (directory / "rejection.jsonl").open("xb") as report:
        report.write(result.stdout)
    print("Original oracle rejected the jointly altered decoder", row)


if __name__ == "__main__":
    check(Path(sys.argv[1]))
