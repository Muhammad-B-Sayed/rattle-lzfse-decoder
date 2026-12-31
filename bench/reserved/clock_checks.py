"""Confirm clock fallback rejection across exec at either interval endpoint."""

import ctypes as c
import errno
import signal
import subprocess
import sys
import time

from bench.reserved import clock


def execute(number, endpoint):
    libc = c.CDLL(None, use_errno=True)
    for label in ("start", "end"):
        if endpoint == label:
            # A null result address forces EFAULT in the unguarded control.
            # The guarded child must stop before the runtime sees any return.
            if libc.syscall(228, number, None) != -1 or c.get_errno() != errno.EFAULT:
                raise RuntimeError("failed clock control did not reach EFAULT")
            return 5
        if time.clock_gettime_ns(number) <= 0:
            raise RuntimeError("bad clock")
    return 0


def check():
    policy = clock.isolate()
    for guarded in (False, True):
        if guarded:
            clock.install(policy)
        for number in clock.CLOCKS:
            for endpoint in ("neither", "start", "end"):
                cmd = [sys.executable, "-B", "-m", __spec__.name, str(number), endpoint]
                run = subprocess.run(cmd, capture_output=True, timeout=10)
                expected = 0 if endpoint == "neither" else (-signal.SIGSYS if guarded else 5)
                if run.returncode != expected or run.stdout or run.stderr:
                    raise RuntimeError((guarded, number, endpoint, run.returncode, run.stderr[:120]))
                print("guarded", guarded, "clock", number, "failure", endpoint, "exit", expected)


if __name__ == "__main__":
    if len(sys.argv) == 3:
        raise SystemExit(execute(int(sys.argv[1]), sys.argv[2]))
    check()
