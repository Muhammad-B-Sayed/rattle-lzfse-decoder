"""Bounded file protocol. The decoder gets only calls, layout and fill bytes."""

import os
import re
import resource
import stat
import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from oracle.fse_model import evaluate

MAX = 8 << 20
DOUBLE = Path(__file__).resolve().parents[1] / "test_slice_candidate.py"
NUMBER = rb"(0|[1-9][0-9]*)"
STATUS = re.compile(rb"(?:OK " + NUMBER + rb"|ERR ([a-z][a-z0-9_]*) " + NUMBER + rb")\n")


class Mismatch(Exception):
    def __init__(self, kind, call=0):
        self.kind, self.call = kind, call
        super().__init__(f"{kind} at call {call}" if call else kind)


@dataclass(frozen=True)
class Request:
    calls: tuple[bytes, ...]
    capacity: int
    src: int = 0
    dst: int = 0
    fill: int = 0x55
    guard: int = 0xDA

    def encode(self):
        if not (0 <= self.capacity <= MAX and 0 <= self.src < 64 and 0 <= self.dst < 64
                and 1 <= len(self.calls) <= 8 and max(map(len, self.calls)) <= MAX
                and sum(map(len, self.calls)) <= 4 * MAX):
            raise ValueError("request out of range")
        header = struct.pack("<4sBBBBII", b"LP4Q", self.src, self.dst, self.fill,
                             self.guard, self.capacity, len(self.calls))
        return header + b"".join(struct.pack("<I", len(x)) + x for x in self.calls)

    def bound(self):
        return 8 + sum(2 + 96 + len(x) + self.capacity + 256 for x in self.calls)

    def expected(self):
        return [evaluate(x, self.capacity) for x in self.calls]


def check(response, request, expected):
    """Read the observed snapshot even after a failure. Number calls from one."""
    if len(expected) != len(request.calls):
        raise ValueError("missing expectation")
    if response.read(8) != struct.pack("<4sI", b"LP4R", len(expected)):
        raise Mismatch("header")
    guard = bytes([request.guard]) * 64
    prior = bytes([request.fill]) * request.capacity
    for i, (packet, result) in enumerate(zip(request.calls, expected, strict=True), 1):
        def read(n):
            chunk = response.read(n)
            if len(chunk) != n:
                raise Mismatch("truncated", i)
            return chunk

        def same(data, kind):
            if read(len(data)) != data:
                raise Mismatch(kind, i)

        same(bytes([request.src, request.dst]), "alignment")
        status = STATUS.fullmatch(response.readline(96))
        if not status:
            raise Mismatch("status", i)
        count, reason, offset = status.groups()
        if (count is None) != (result.error is not None):
            raise Mismatch("result class", i)
        if result.error:
            if reason.decode() != result.error[0]:
                raise Mismatch("reason", i)
            if int(offset) != result.error[1]:
                raise Mismatch("position", i)
        elif int(count) != len(result.output):
            raise Mismatch("count", i)
        same(guard, "input left")
        same(packet, "input")
        same(guard, "input right")
        same(guard, "output left")
        actual = read(request.capacity)
        same(guard, "output right")
        if result.output is not None:
            end = len(result.output)
            if actual[:end] != result.output:
                raise Mismatch("prefix", i)
            if actual[end:] != prior[end:]:
                raise Mismatch("suffix", i)
        prior = actual
    if response.read(1):
        raise Mismatch("trailing")


def invoke(binary, data, limit, consume, *, args=("request",), code=0, err=b"",
           timeout=10, fault=None):
    """Keep a sentinel byte beyond the maximum so truncated excess cannot pass."""
    binary = Path(binary).resolve(strict=True)
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("LZFSE_TEST_FAULT", None)
    if fault:
        if binary != DOUBLE:
            raise ValueError("faults are for the double only")
        env["LZFSE_TEST_FAULT"] = fault

    def cap():
        size = max(limit, len(err)) + 1
        resource.setrlimit(resource.RLIMIT_FSIZE, (size, size))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    with tempfile.TemporaryDirectory() as directory, tempfile.TemporaryFile() as out, \
            tempfile.TemporaryFile() as diag:
        path = Path(directory) / "request"
        if data is not None:
            path.write_bytes(data)
            before = path.stat()
        try:
            process = subprocess.run([binary, *args], cwd=directory, stdin=subprocess.DEVNULL,
                                     stdout=out, stderr=diag, timeout=timeout, env=env,
                                     preexec_fn=cap)
        except subprocess.TimeoutExpired as exc:
            raise Mismatch("timeout") from exc
        if process.returncode != code:
            raise Mismatch(f"exit {process.returncode}")
        diag.seek(0)
        if diag.read(len(err) + 1) != err:
            raise Mismatch("diagnostic")
        if set(Path(directory).iterdir()) != ({path} if data is not None else set()):
            raise Mismatch("directory")
        if data is not None:
            after = path.lstat()
            if (not stat.S_ISREG(after.st_mode) or not os.path.samestat(before, after)
                    or before.st_ctime_ns != after.st_ctime_ns
                    or after.st_size != len(data) or path.read_bytes() != data):
                raise Mismatch("request")
        if out.seek(0, os.SEEK_END) > limit:
            raise Mismatch("excess")
        out.seek(0)
        return consume(out)


def run(binary, request, expected, **kwargs):
    invoke(binary, request.encode(), request.bound(),
           lambda out: check(out, request, expected), **kwargs)
