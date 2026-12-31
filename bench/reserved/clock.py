"""Constrain benchmark children to the reviewed x86-64 Linux clock implementation."""

import ctypes as c
from hashlib import sha256
import os
from pathlib import Path
import resource
import signal
import time

from bench.requests import digest

# Host-specific. See clock.md for the two returns in this kernel's clock function.
VDSO = "a6cc048b7dd9607756c50004c78f7044a17ebf4b72c4dca8875b2a78e9fb21c5"
SECCOMP = "/usr/lib/libseccomp.so.2"
CLOCKSOURCE = Path("/sys/devices/system/clocksource/clocksource0/current_clocksource")
ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "TZ": "UTC", "COORD_GATE_ACTIVE": "1"}
CLOCKS = (time.CLOCK_REALTIME, time.CLOCK_MONOTONIC)


def identity():
    libc = c.CDLL(None)
    libc.getauxval.restype = c.c_ulong
    base = libc.getauxval(33)  # AT_SYSINFO_EHDR
    address = c.cast(c.CDLL("linux-vdso.so.1").__vdso_clock_gettime, c.c_void_p).value
    region, = [s for s in Path("/proc/self/maps").read_text().splitlines() if s.endswith("[vdso]")]
    lo, hi = (int(n, 16) for n in region.split()[0].split("-"))
    if (lo != base or hi - lo != 8192 or address != base + 0xd00
            or sha256(c.string_at(base, hi - lo)).hexdigest() != VDSO
            or CLOCKSOURCE.read_text().strip() != "tsc"):
        raise ValueError("unreviewed host clock")
    return {"vdso": VDSO, "clocksource": "tsc", "seccomp": digest(SECCOMP), "environment": ENV}


def isolate():
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        raise RuntimeError("use the project gate")
    # The JVM and .NET scripts still set their reviewed options after exec.
    os.environ.clear()
    os.environ.update(ENV)
    return identity()


class Comparison(c.Structure):
    _fields_ = [("arg", c.c_uint), ("op", c.c_int), ("mask", c.c_uint64), ("value", c.c_uint64)]


def install(expected):
    """Fail the process on any kernel fallback, even if its runtime ignores errors."""
    if dict(os.environ) != ENV or identity() != expected:
        raise ValueError("different clock or execution environment")
    if len(list(Path("/proc/self/task").iterdir())) != 1:
        raise RuntimeError("install in the single-threaded controller")
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    lib = c.CDLL(SECCOMP)
    lib.seccomp_init.restype = c.c_void_p
    ctx = c.c_void_p(lib.seccomp_init(0x7fff0000))  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError("seccomp_init failed")
    try:
        number = lib.seccomp_syscall_resolve_name(b"clock_gettime")
        if number != 228:
            raise RuntimeError("unexpected native clock syscall")
        for clock in CLOCKS:
            # clockid_t is a signed 32-bit int. Compare the low word only.
            test = Comparison(0, 7, 0xffffffff, clock)  # SCMP_CMP_MASKED_EQ
            kill = c.c_uint32(0x80000000)  # SCMP_ACT_KILL_PROCESS
            if lib.seccomp_rule_add_array(ctx, kill, number, 1, c.byref(test)):
                raise RuntimeError("failed to add clock rule")
        if lib.seccomp_load(ctx):
            raise RuntimeError("failed to install clock rules")
    finally:
        lib.seccomp_release(ctx)
    # The controller and every exec inherit the filter. Verify it before
    # drawing a schedule. A failed read must never return to the runtime.
    for clock in CLOCKS:
        if time.clock_gettime_ns(clock) <= 0:
            raise RuntimeError("unusable clock")
        pid = os.fork()
        if pid == 0:
            c.CDLL(None).syscall(228, clock, c.byref((c.c_long * 2)()))
            os._exit(1)
        if os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) != -signal.SIGSYS:
            raise RuntimeError("clock fallback not blocked")
