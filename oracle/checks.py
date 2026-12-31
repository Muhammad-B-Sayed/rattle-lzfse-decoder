"""Candidate process, file and diagnostic checks. Every invocation gets a fresh directory."""
from __future__ import annotations

import mmap
import os
import re
import resource
import signal
import stat
import subprocess
import tempfile
from dataclasses import dataclass, replace
from pathlib import Path

from oracle.apple import MANIFEST, digest, validate_zero_raw
from oracle.framing import EOS, EXIT, LIMIT, inspect
from oracle.instructions import evaluate
from oracle.fse_model import Trace


class Mismatch(Exception):
    def __init__(self, kind, detail=""):
        self.kind = kind
        super().__init__(f"{kind} {detail}".rstrip())


@dataclass(frozen=True)
class Trial:
    label: str
    args: tuple[str, ...]
    code: int = 0
    err: bytes = b""
    stdout: bytes = b""
    output: bytes | None = None
    layout: str = "absent"
    budget: int | None = None
    full_unsupported: tuple[str, int] | None = None

    trace: Trace | None = None

    def rejection(self, error):
        if error is None:
            return self
        reason, offset = error
        return replace(self, code=EXIT[reason], err=f"ERR {reason} {offset}\n".encode(), output=None)


DECODE = ("decode", "input", "output")
FRAMES = ("frames", "input")
OPS = ("lzvn-ops", "input")
IO = dict(code=3, err=b"IO\n")


def invocations(case, full=False):
    frames, error = inspect(case.stream)
    _, ops, first = evaluate(case.stream, LIMIT)
    normal = Trial("decode", DECODE, output=case.plain, budget=LIMIT).rejection(first)
    if full:
        # A full-format run must still expose every unsupported valid stream.
        yield Trial("decode", DECODE, output=case.plain, budget=LIMIT, full_unsupported=first)
        return
    yield normal
    yield replace(normal, label="existing", layout="existing")
    yield Trial("frames", FRAMES, stdout=b"".join(f.line() for f in frames)).rejection(error)
    yield Trial("ops", OPS, stdout=b"".join(op.line() for op in ops), budget=LIMIT).rejection(first)
    if case.name in ("vn.sticky", "err.end.4"):
        yield Trial("ops.sink", OPS, layout="full", **IO)
    if case.name == "err.end.4":
        yield Trial("broken-diagnostic", DECODE, code=3, layout="full-stderr")
    if case.name in ("end", "one", "adjacent", "raw64k", "raw-span", "lzfse_large_text", "prefix.bvxn", "prefix-error",
                      "vn.prefixed2", "vn.prefixed3", "err.prefixed4", "vn.sticky",
                      "vn.shift.sticky", "vn.undefined", "vn.default.at", "vn.default.over", "vn.two"):
        size = len(case.plain or b"")
        limits = {0, max(0, size-1), size, size+1, 10}
        if case.name == "one":
            limits.update([2**32, 2**64-1])
        if case.name.startswith(("vn.prefixed", "err.prefixed")):
            limits.add(4)
        if case.name in ("vn.undefined", "vn.default.at", "vn.default.over"):
            limits.update((LIMIT-1, LIMIT, LIMIT+1, 4294967295))
        values = list(map(str, sorted(limits)))
        if case.name == "one":
            values += ["00", "0"*100+"1"]
        for val in values:
            budget = int(val)
            _, limited_ops, issue = evaluate(case.stream, budget)
            yield Trial("budget." + val, DECODE + ("--max-output", val),
                        output=case.plain, budget=budget).rejection(issue)
            yield Trial("ops.budget." + val, OPS + ("--max-output", val),
                        stdout=b"".join(op.line() for op in limited_ops), budget=budget).rejection(issue)
    if case.name == "raw64k":
        yield Trial("short-write", DECODE, layout="short-write", **IO)
    if case.name in ("one", "prefix-error"):
        for layout in ("same", "hardlink", "symlink"):
            args = ("decode", "input", "input") if layout == "same" else DECODE
            yield Trial(layout, args, layout=layout, **IO) if not first else replace(
                normal, args=args, layout=layout, label=layout)
        yield Trial("sink", FRAMES, layout="full", **IO)
    if case.name == "one":
        yield Trial("ops.missing", OPS, layout="missing", **IO)
        for i, args in enumerate([("lzvn-ops", "--foo"), OPS+("extra",), OPS+("--max-output",),
                                  OPS+("--max-output=1",), OPS+("--max-output", "1", "--max-output", "2"),
                                  *(OPS+("--max-output", v) for v in ("", " +1", "-1", "18446744073709551616",
                                                                      "+1", "30000000000000000000")),
                                  OPS+("--other", "1")]):
            yield Trial(f"usage.ops.{i}", args, 2, b"USAGE\n", layout="missing")
        yield replace(normal, label="relative", args=("decode", "./input", "./output"))
        yield replace(normal, label="dash", args=("decode", "-i", "output"), layout="dash")
        # This overflow wraps to a number larger than the prefix before the final digit.
        yield Trial("usage.growth", DECODE + ("--max-output", "30000000000000000000"),
                    2, b"USAGE\n", layout="missing")
        yield Trial("missing", DECODE, layout="missing", **IO)
        yield Trial("unwritable", DECODE, layout="directory", **IO)
        invalid = [
            ("decode",), DECODE + ("extra",), FRAMES + ("extra",), ("unknown",),
            ("lzvn-ops",), ("decode", "--max-output", "1", "input", "output"),
            FRAMES + ("--max-output", "1"), DECODE + ("--max-output=1",),
            DECODE + ("--max-output", "1", "--max-output", "2"),
            DECODE + ("--max-output",), ("decode", "--invalid", "output"),
        ]
        invalid += [DECODE + ("--max-output", word)
                    for word in ("", "-1", "+1", "abc", str(2**64), " 1", "1 ", "０")]
        for i, args in enumerate(invalid):
            yield Trial(f"usage.{i}", args, 2, b"USAGE\n", layout="missing")
        for name, args in [
            ("none", ()), ("decode", ("decode", "input")), ("frames", ("frames",)),
            ("reserved", ("decode", "input", "--out")),
            ("frames-flag", ("frames", "--invalid")),
        ]:
            yield Trial("usage." + name, args, 2, b"USAGE\n", layout="missing")


def _short_write():
    """Limit only the child. Linux returns a short count, then EFBIG."""
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    resource.setrlimit(resource.RLIMIT_FSIZE, (4096, 4096))


def _invoke(binary, trial, folder, timeout, fault):
    env = os.environ.copy()
    env.pop("LZFSE_TEST_FAULT", None)
    if fault:
        env["LZFSE_TEST_FAULT"] = fault
    if trial.trace is not None:
        from oracle.trace_check import capture
        return capture(binary, trial, folder, timeout, env, Mismatch)
    sink = trial.layout == "full"
    output = open("/dev/full", "wb") if sink else tempfile.TemporaryFile()
    broken_stderr = trial.layout == "full-stderr"
    with output, (open("/dev/full", "wb") if broken_stderr else tempfile.TemporaryFile()) as errors:
        try:
            capped = trial.layout == "short-write" or trial.label == "over-default"
            proc = subprocess.run([binary, *trial.args], cwd=folder, timeout=timeout, env=env,
                                  stdin=subprocess.DEVNULL, stdout=output, stderr=errors,
                                  preexec_fn=_short_write if capped else None,
                                  restore_signals=not capped)
        except subprocess.TimeoutExpired:
            raise Mismatch("timeout") from None
        if proc.returncode < 0:
            raise Mismatch("crash", f"signal={-proc.returncode}")
        diag = b""
        if not broken_stderr:
            errors.seek(0)
            diag = errors.read(len(trial.err) + 256)
        if b"fallback" in diag.lower():
            raise Mismatch("fallback")
        unsupported = proc.returncode == 10 and trial.full_unsupported is not None
        if unsupported:
            trial = trial.rejection(trial.full_unsupported)
        if proc.returncode != trial.code:
            raise Mismatch("unexpected-unsupported" if proc.returncode == 10 else "exit",
                           f"expected={trial.code} got={proc.returncode}")
        if diag != trial.err:
            kind = "stderr"
            if re.fullmatch(rb"ERR [a-z0-9_]+ (0|[1-9][0-9]*)\n", diag) and trial.err.startswith(b"ERR "):
                kind = "reason" if diag.split()[1] != trial.err.split()[1] else "offset"
            raise Mismatch(kind, f"expected={trial.err!r} got={diag[:128]!r}")
        if not sink:
            output.seek(0)
            got = output.read(len(trial.stdout)+1)
            if got != trial.stdout:
                pos = first_difference(got, trial.stdout)
                line = got[:pos].count(b"\n") + 1
                raise Mismatch("record" if trial.args[0] in ("frames", "lzvn-ops") else "stdout",
                               f"line={line} byte={pos}")
        return unsupported


def first_difference(a, b):
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))


def _regular(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise Mismatch("unexpected-file-type", path.name)
    return info


def _check_bytes(path, expected, reason):
    info = _regular(path)
    if info is None:
        raise Mismatch("missing-output" if reason == "bytes" else reason)
    if info.st_size != len(expected):
        raise Mismatch("length" if reason == "bytes" else reason,
                       f"expected={len(expected)} got={info.st_size}")
    actual = path.read_bytes()
    if actual != expected:
        raise Mismatch(reason, f"byte={first_difference(actual, expected)}")


def run_trial(binary, data, trial, timeout, fault=None):
    with tempfile.TemporaryDirectory(prefix="lzfse-") as tmp:
        root = Path(tmp)
        src, out = root / ("-i" if trial.layout == "dash" else "input"), root / "output"
        if trial.layout != "missing":
            src.write_bytes(data)
            original = src.stat()
        if trial.layout == "existing":
            sentinel = b"unchanged:" + b"!" * len(trial.output or b"")
            out.write_bytes(sentinel)
            before = out.stat()
        elif trial.layout == "hardlink":
            out.hardlink_to(src)
        elif trial.layout == "symlink":
            out.symlink_to("input")
        elif trial.layout == "directory":
            out.mkdir()
        unsupported = _invoke(binary, trial, root, timeout, fault)
        if unsupported:
            trial = trial.rejection(trial.full_unsupported)
        if trial.layout != "missing":
            _check_bytes(src, data, "input-changed")
            if not os.path.samestat(original, src.stat()):
                raise Mismatch("input-replaced")
        if trial.output is not None:
            _check_bytes(out, trial.output, "bytes")
            if trial.layout == "existing" and not os.path.samestat(before, out.stat()):
                raise Mismatch("output-replaced")
        elif trial.layout == "existing":
            _check_bytes(out, sentinel, "sentinel-changed")
            if not os.path.samestat(before, out.stat()):
                raise Mismatch("sentinel-replaced")
        elif trial.layout in ("hardlink", "symlink"):
            if not out.exists() or not out.samefile(src) or out.is_symlink() != (trial.layout == "symlink"):
                raise Mismatch("alias-changed")
        elif trial.layout == "directory":
            if out.is_symlink() or not out.is_dir() or any(out.iterdir()):
                raise Mismatch("directory-changed")
        elif trial.layout == "short-write":
            # A failed write may leave a prefix or remove the partial file.
            info = _regular(out)
            if info and (info.st_size > 4096 or out.read_bytes() != data[8:8+info.st_size]):
                raise Mismatch("short-write-prefix")
        elif os.path.lexists(out):
            raise Mismatch("unexpected-output")
        expected = set() if trial.layout == "missing" else {src.name}
        if trial.output is not None or trial.layout in ("existing", "directory", "symlink", "hardlink"):
            expected.add("output")
        if trial.layout == "short-write" and out.exists():
            expected.add("output")
        if set(os.listdir(root)) != expected:
            raise Mismatch("unexpected-files")
        if unsupported:
            raise Mismatch("unsupported", trial.err.decode().strip())


def default_limit(binary, timeout, *, lib=None, fault=None):
    """One extra CLI trial, separate from the in-memory streams and full-format run."""
    size = (1 << 28) + 1
    expected = MANIFEST["sparse_input_sha256"]
    trial = Trial("over-default", DECODE, budget=LIMIT).rejection(("limit", 0))
    with tempfile.TemporaryDirectory(prefix="lzfse-limit-") as tmp:
        root = Path(tmp)
        src = root / "input"
        with src.open("w+b") as f:
            f.write(b"bvx-" + size.to_bytes(4, "little"))
            f.seek(8 + size)
            f.write(EOS)
            f.flush()
            before = os.fstat(f.fileno())
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_COPY) as source:
                if digest(source) != expected:
                    raise ValueError("default-limit input digest mismatch")
                if lib is not None:
                    validate_zero_raw(lib, source, size)
        _invoke(binary, trial, root, timeout, fault)
        if set(os.listdir(root)) != {"input"}:
            raise Mismatch("unexpected-files")
        after = _regular(src)
        if not after or not os.path.samestat(before, after) or after.st_size != before.st_size:
            raise Mismatch("input-changed")
        with src.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as source:
            if digest(source) != expected:
                raise Mismatch("input-changed")
