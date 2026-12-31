"""Stream the real inspector. Charge every byte and verify each batch boundary."""

import hashlib
from contextlib import nullcontext
import os
import re
import resource
import selectors
import signal
import subprocess
import tempfile
import time

from oracle.fse_model import TRACE_LIMIT


def storage_class(trace):
    return "trace_limit" if trace.size > TRACE_LIMIT else "inline"


class Compare:
    def __init__(self, expected, trailer, mismatch):
        self.expected = expected
        self.trailer = trailer
        self.mismatch = mismatch
        self.index = self.lines = self.offset = self.total = 0
        self.sha = hashlib.sha256()
        self.batch = hashlib.sha256()

    def feed(self, chunk):
        while chunk:
            if self.index == len(self.expected.batches):
                if not self.trailer.startswith(chunk):
                    raise self.mismatch("record", "unexpected bytes after trace")
                self.trailer = self.trailer[len(chunk) :]
                return
            n, digest, lines = self.expected.batches[self.index]
            part, chunk = chunk[: n - self.offset], chunk[n - self.offset :]
            self.batch.update(part)
            self.sha.update(part)
            self.offset += len(part)
            self.total += len(part)
            self.lines += part.count(b"\n")
            if self.offset == n:
                if self.batch.hexdigest() != digest or self.lines != lines:
                    raise self.mismatch("record", f"batch={self.index}")
                self.index += 1
                self.lines = self.offset = 0
                self.batch = hashlib.sha256()

    def finish(self):
        if (
            self.total != self.expected.size
            or self.index != len(self.expected.batches)
            or self.trailer
            or self.sha.hexdigest() != self.expected.sha256
        ):
            raise self.mismatch("record", f"incomplete batch={self.index}")


def capture(binary, trial, folder, timeout, env, mismatch):
    # Always compare incrementally, even below the materialization cap.
    if trial.layout == "later-write":
        return later_write(binary, trial, folder, timeout, env, mismatch)
    joined = trial.layout == "order"
    data = Compare(trial.trace, trial.err if joined else b"", mismatch)
    stderr = subprocess.STDOUT if joined else subprocess.PIPE
    broken = trial.layout == "full-stderr"
    errors = open("/dev/full", "wb") if broken else nullcontext(stderr)
    diagnostic = bytearray()
    bad_record = None
    tail = b""
    fallback = False
    received = 0
    deadline = time.monotonic() + timeout
    with errors as sink, selectors.DefaultSelector() as sel, subprocess.Popen(
        [binary, *trial.args],
        cwd=folder,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=sink,
        bufsize=0,
    ) as child:
        try:
            sel.register(child.stdout, selectors.EVENT_READ)
            if child.stderr:
                sel.register(child.stderr, selectors.EVENT_READ)
            while sel.get_map():
                left = deadline - time.monotonic()
                if left <= 0:
                    raise mismatch("timeout")
                for key, _ in sel.select(left):
                    part = os.read(key.fd, 65536)
                    if not part:
                        sel.unregister(key.fd)
                    elif key.fileobj is child.stdout:
                        received += len(part)
                        if joined:
                            fallback |= b"fallback" in (tail + part).lower()
                            tail = part[-7:]
                        if bad_record is None:
                            try:
                                data.feed(part)
                            except mismatch as exc:
                                bad_record = exc
                        if received > trial.trace.size + (len(trial.err) if joined else 0):
                            # Do not drain an unbounded producer. Preserve a concurrent
                            # crash if the child has already exited.
                            if child.poll() is None:
                                raise mismatch("fallback" if fallback else "record", "oversized trace")
                    else:
                        diagnostic.extend(part)
                        if len(diagnostic) > len(trial.err) + 256:
                            raise mismatch("stderr", "too long")
            status = child.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            raise mismatch("timeout") from None
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    if status < 0:
        raise mismatch("crash", f"signal={-status}")
    if fallback or b"fallback" in diagnostic.lower():
        raise mismatch("fallback")
    if status != trial.code:
        raise mismatch(
            "unexpected-unsupported" if status == 10 else "exit", f"expected={trial.code} got={status}"
        )
    if not joined and not broken and diagnostic != trial.err:
        kind = "stderr"
        if re.fullmatch(rb"ERR [a-z0-9_]+ (0|[1-9][0-9]*)\n", diagnostic) and trial.err.startswith(
            b"ERR "
        ):
            kind = "reason" if diagnostic.split()[1] != trial.err.split()[1] else "offset"
        raise mismatch(kind, f"expected={trial.err!r} got={diagnostic[:128]!r}")
    if bad_record:
        raise bad_record
    data.finish()
    return False


def later_write(binary, trial, folder, timeout, env, mismatch):
    # A real file accepts exactly the first complete batch. The next write fails.
    first, _, *_ = trial.trace.batches
    limit = first[0]

    def cap():
        signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))

    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        try:
            proc = subprocess.run(
                [binary, *trial.args],
                cwd=folder,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=errors,
                timeout=timeout,
                preexec_fn=cap,
                restore_signals=False,
            )
        except subprocess.TimeoutExpired:
            raise mismatch("timeout") from None
        errors.seek(0)
        output.seek(0)
        if proc.returncode < 0:
            raise mismatch("crash", f"signal={-proc.returncode}")
        if proc.returncode != 3 or errors.read(16) != b"IO\n":
            raise mismatch("later-write", f"exit={proc.returncode}")
        if hashlib.file_digest(output, "sha256").hexdigest() != first[1]:
            raise mismatch("record", "wrong first batch on late write failure")
    return False
