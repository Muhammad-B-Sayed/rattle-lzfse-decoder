"""Linux development measurements with one child per observation."""

import fcntl
import json
import os
from pathlib import Path
import platform
import select
import signal
import subprocess
import tempfile
import time

from bench.requests import digest, validate

SLOTS = Path(os.environ.get("RATTLE_COORD_SLOTS",
                            Path(__file__).resolve().parents[2] / "_coord/slots"))
SYS = Path("/sys/devices/system/cpu")


def check_gate():
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        raise RuntimeError("use the exclusive bench profile")
    holders = set()
    for slot in ("slot-0", "slot-1"):
        with (SLOTS / (slot + ".lock")).open("rb") as lock:
            try:
                fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                pass
            else:
                raise RuntimeError("free CPU slot")
            meta = json.loads((SLOTS / (slot + ".json")).read_text())
            if (meta["project"], meta["profile"], meta["exclusive"]) != ("rattle-lzfse", "bench", True):
                raise RuntimeError("wrong gate or project")
            holders.add(meta["pid"])
    if len(holders) != 1:
        raise RuntimeError("different gate owners")
    owner = holders.pop()
    scope = f"/coord-rattle-lzfse-{owner}.scope"
    if scope not in Path("/proc/self/cgroup").read_text().splitlines()[0]:
        raise RuntimeError("timing process outside the benchmark scope")
    return owner


def read(path):
    return path.read_text().strip()


class Machine:
    def __init__(self, cpu, host):
        self.owner = check_gate()
        self.cpu = cpu
        self.directory = SYS / f"cpu{cpu}"
        self.freq = self.directory / "cpufreq"
        self.core = int(read(self.directory / "topology/core_id"))
        siblings = read(self.directory / "topology/thread_siblings_list")
        self.sibling, = sorted(set(map(int, siblings.split(","))) - {cpu})
        self.sensor, = [d / "temp1_input" for d in Path("/sys/class/hwmon").glob("hwmon*")
                        if read(d / "name") == "k10temp" and read(d / "temp1_label") == "Tctl"]
        if cpu not in os.sched_getaffinity(0):
            raise RuntimeError("core unavailable")
        os.sched_setaffinity(0, {cpu})
        self.cpuid = subprocess.check_output([host, "wide"], text=True).strip()
        if not self.cpuid.startswith(f"cpu={cpu} ") or not self.cpuid.endswith("wide=1"):
            raise RuntimeError("wrong CPU or missing vector state")
        self.host = digest(host)

    def identity(self):
        return dict(cpu=self.cpu, core=self.core, sibling=self.sibling, features=self.cpuid,
                    os=platform.release(), arch=platform.machine(), libc=platform.libc_ver(),
                    clock="CLOCK_MONOTONIC", host_probe=self.host, hz=os.sysconf("SC_CLK_TCK"),
                    policy={k: read(self.freq / k) for k in
                            ("scaling_driver", "scaling_governor", "scaling_min_freq", "scaling_max_freq")})

    def snapshot(self):
        if os.sched_getaffinity(0) != {self.cpu} or check_gate() != self.owner:
            raise RuntimeError("affinity or gate lost")
        tag = f"cpu{self.sibling} "
        with open("/proc/stat") as f:
            line = next(line for line in f if line.startswith(tag))
        return dict(at_ns=time.time_ns(), khz=int(read(self.freq / "scaling_cur_freq")),
                    temperature_mC=int(read(self.sensor)), sibling_ticks=list(map(int, line.split()[1:])))

    def run(self, exe, expected_digest, path, blob, request_digest):
        # Keep the zombie until the final scheduler counters have been read.
        # wait4 reports the individual child's RSS and faults, not a cumulative maximum.
        if digest(exe) != expected_digest:
            raise ValueError("changed executable")
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            actions = [(os.POSIX_SPAWN_DUP2, stdout.fileno(), 1),
                       (os.POSIX_SPAWN_DUP2, stderr.fileno(), 2),
                       (os.POSIX_SPAWN_OPEN, 0, "/dev/null", os.O_RDONLY, 0)]
            before = self.snapshot()
            pid = os.posix_spawn(str(exe), [str(exe), str(path)], os.environ, file_actions=actions)
            try:
                fd = os.pidfd_open(pid)
                try:
                    if not select.select([fd], [], [], 60)[0]:
                        raise TimeoutError("driver timeout")
                finally:
                    os.close(fd)
                if os.sched_getaffinity(pid) != {self.cpu}:
                    raise RuntimeError("lost driver affinity")
                sched = read(Path(f"/proc/{pid}/sched"))
                migrations, = [int(s.split(":")[1]) for s in sched.splitlines()
                               if s.startswith("se.nr_migrations ")]
            except BaseException:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                raise
            finally:
                _, status, usage = os.wait4(pid, 0)
            after = self.snapshot()
            stdout.seek(0)
            stderr.seek(0)
            result = stdout.read(256)
            if status or stderr.read(1) or len(result) >= 256 or migrations:
                raise RuntimeError(f"driver status {status}, migrations {migrations}, reply {result!r}")
        if digest(path) != request_digest or digest(exe) != expected_digest:
            raise ValueError("changed request or executable")
        return dict(ns=validate(result, blob), reply=result.decode().strip(),
                    request=request_digest, before=before, after=after, migrations=migrations,
                    voluntary=usage.ru_nvcsw, involuntary=usage.ru_nivcsw,
                    minor=usage.ru_minflt, major=usage.ru_majflt, peak_kib=usage.ru_maxrss)
