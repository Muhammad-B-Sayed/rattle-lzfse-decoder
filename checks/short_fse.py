"""Exercise and count paired FSE stores in the actual verified probes."""

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

from checks.fse_fault import control
from checks.ordered_cases import counts, ordered
from checks.command_audit import CODE
from checks.short_lzvn import stream
from checks.wide_audit import identify
from oracle.apple import load_lib, ref_decode
from oracle.framing import EOS
from oracle.fse_cases import frame, raw
from oracle.phase4.cases import case, literal_rows
from oracle.phase4.protocol import check, run
from oracle.phase4.windows import PREFIX, pack


@dataclass(frozen=True)
class Snapshot:
    name: str
    stream: bytes
    output: bytes
    lines: int | None
    # Expected counts at the FSE instruction sites, independent of the model.
    hits32: int
    hits64: int

    def request(self, fill, spare):
        return case(f"pair.{self.name}.{fill}.{spare}", len(self.output) + spare,
                    (self.stream, self.output), src=17, dst=63, fill=fill, lines=self.lines)


def overlap(version, width, length, dependent):
    """Two loads overlap the destination even when every live byte is prior history."""
    seed = bytes(range(80))
    distance = width // 2 + 1
    match = distance + int(dependent)
    # M=16..23 and D=16..19 cost 3+2 bits. M=24..55 and D=28..35
    # cost 5+3 bits. Both streams start with a full command window.
    if width == 32:
        ms, ds, bits, count = 16, 9, 5, 16
        value = ((match - 16) << 2) | 1
        hits = 15 if length == 0 else 11
    else:
        ms, ds, bits, count = 17, 12, 8, 8
        value = ((match - 24) << 3) | 5
        hits = 7 if length == 0 else 3
    if dependent:
        hits = 0
    payload = 0
    answer = bytearray(seed)
    literals = bytes(range(128, 128 + max(16, length * count)))
    for i in range(count):
        payload = (payload << bits) | value
        answer.extend(literals[length*i:length*(i+1)])
        for _ in range(match):
            answer.append(answer[-distance])
    cmd, mb = pack(payload, bits * count)
    params, initial = literal_rows(literals)
    block = frame(version, size=len(answer)-len(seed), nm=count, l_symbol=length, m=ms, d=ds,
                  cmd=PREFIX + cmd, mb=mb, states=(*initial, 0, 0, 0),
                  groups={"X": dict.fromkeys(range(256), 4)}, **params)
    name = f"overlap.v{version}.{width}.{length}.{match}"
    return Snapshot(name, raw(seed) + block + EOS, bytes(answer), 1 + len(literals) + count,
                    hits if width == 32 else 0, hits if width == 64 else 0)


def edges(version):
    # Two commands at distance 70. The first match can read some
    # history that the next command will also need.
    seed = bytes(range(80))
    for length, match, short, long in ((16, 24, 1, 0), (17, 24, 0, 0),
                                       (3, 64, 0, 2), (3, 65, 0, 0)):
        ls = 16 if length >= 16 else 3
        ms = 17 if match == 24 else 18
        literals = bytes(range(128, 128 + (2 * length + 19) // 4 * 4))
        params, initial = literal_rows(literals)
        value = 0
        width = 0
        expected = seed
        for i in range(2):
            if ls == 16:
                value = (value << 2) | (length - 16)
                width += 2
            if ms == 17:
                value <<= 5
                width += 5
            else:
                value = (value << 8) | (match - 56)
                width += 8
            value = (value << 4) | 10
            width += 4
            expected += literals[i*length:(i+1)*length]
            expected += expected[-70:match-70]
        cmd, offset = pack(value, width)
        block = frame(version, size=2*(length+match), nm=2, l_symbol=ls, m=ms, d=16,
                      cmd=PREFIX+cmd, mb=offset, states=(*initial, 0, 0, 0),
                      groups={"X": dict.fromkeys(range(256), 4)}, **params)
        name = f"edge.v{version}.{length}.{match}"
        yield Snapshot(name, raw(seed)+block+EOS, expected, 3+len(literals), short, long)


def snapshots():
    """End the stream at the tested block so later writes cannot hide an overstore."""
    seed = bytes(range(80))
    for v in (1, 2):
        yield from edges(v)
        for width in (32, 64):
            for length in (0, 3):
                for dependent in (False, True):
                    yield overlap(v, width, length, dependent)

        # M=24+five bits and D=60+four bits. The second command requests
        # M=24. The first match has 63, 64 or 65 bytes of space after L.
        for n in (36, 37, 38):
            bits, mb = pack((((n - 24) << 4 | 7) << 9) | 7, 18)
            block = frame(v, size=n + 30, nl=20, nm=2, l_symbol=3, m=17, d=16,
                          cmd=PREFIX + bits, mb=mb)
            # The final byte at n=38 comes from the first literal run.
            prefix = seed + b"XXX"
            answer = prefix + seed[16:16+n] + b"XXX" + prefix[19+n:43+n]
            yield Snapshot(f"wide.v{v}.{n}", raw(seed) + block + EOS, answer, 23, 0, int(n >= 37))

        # Fixed M, two zero bits for D=20 per command. The first three
        # streams provide 31/32/33 bytes of room for a match with no literals.
        # The rest vary the available source and use distinct literal bytes.
        for l, m, count, nl, hits in (
            (0, 1, 31, 16, 0), (0, 1, 32, 16, 1), (0, 1, 33, 16, 2),
            (3, 8, 4, 16, 1), (3, 8, 5, 20, 2), (3, 8, 8, 24, 3), (3, 8, 10, 32, 6),
            (3, 11, 4, 16, 1), (3, 11, 5, 20, 2), (3, 11, 8, 24, 3), (3, 11, 10, 32, 6),
            (0, 8, 4, 0, 0), (0, 8, 4, 12, 0), (1, 11, 5, 16, 1),
            (4, 8, 4, 16, 1), (8, 8, 4, 32, 2),
        ):
            bits, mb = pack(0, 2 * count)
            literals = bytes(range(128, 128 + nl))
            params = dict(nl=nl)
            if l:
                params, initial = literal_rows(literals)
                params.update(states=(*initial, 0, 0, 0), groups={"X": dict.fromkeys(range(256), 4)})
            block = frame(v, size=(l + m) * count, nm=count, l_symbol=l, m=m, d=10,
                          cmd=PREFIX + bits, mb=mb, **params)
            answer = seed
            for i in range(count):
                answer += literals[l*i:l*(i+1)]
                answer += answer[-20:m-20]
            name = f"short.v{v}.{l}.{m}.{count}.{nl}"
            yield Snapshot(name, raw(seed) + block + EOS, answer, 1 + nl + count, hits, 0)


def sites(record):
    """Read the last store in each audited sequence, in a fixed order."""
    pairs = record["short_transfers"]
    addresses = [int(pairs[kind][size][-1][0], 16)
                 for kind in ("fse", "lzvn", "returned") for size in ("match32", "match64")]
    addresses.extend(record["sites"][CODE])
    if len(set(addresses)) != 10 or min(addresses) <= 0:
        raise ValueError("duplicate or missing copy site")
    return addresses


def instructions(start, addresses):
    # Both probes are static x86-64 PIE programs. wide_audit already
    # checked the ELF entry against _start and saved each store address.
    commands = ["set pagination off", "set confirm off", "set disable-randomization off",
                "starti request > reply", f"set $base = $pc - {start:#x}"]
    for i, site in enumerate(addresses):
        commands += [f"set $h{i} = 0", f"break *($base + {site:#x})", "commands",
                     "silent", f"set $h{i} = $h{i} + 1", "continue", "end"]
    fields = " ".join("%d" for _ in addresses)
    values = ", ".join(f"$h{i}" for i in range(len(addresses)))
    commands += ["continue", f'printf "HITS {fields} EXIT %d\\n", {values}, $_exitcode']
    return "\n".join(commands) + "\n"


def observe(binary, script, sample):
    item = sample.request(0x55, 64)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "request").write_bytes(item.request.encode())
        (root / "count").write_text(script)
        proc = subprocess.run(["gdb", "-q", "-nx", "-batch", "-iex", "set auto-load off",
                               "-iex", "set debuginfod enabled off",
                               "-x", "count", "--args", binary, "request"], cwd=root,
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=20, text=True)
        match = re.findall(r"^HITS " + " ".join([r"(\d+)"] * 10) + r" EXIT 0$", proc.stdout, re.M)
        if proc.returncode or len(match) != 1:
            raise ValueError(f"{sample.name}: no complete store count {proc.stderr[-500:]} {proc.stdout[-500:]}")
        with (root / "reply").open("rb") as reply:
            check(reply, item.request, item.expectations())
        return tuple(map(int, match[0]))


def lzvn_control():
    # A short match followed by 33 bytes at the same distance.
    # Space after the first match is exactly 64 bytes.
    seed, text = bytes(range(64)), bytes(range(96, 127))
    payload = b"\xe0\x30" + seed + b"\x00\x21\xf0\x11\xe0\x0f" + text
    answer = seed + seed[31:] + seed[31:34] + text
    return Snapshot("lzvn", stream(payload, len(answer)), answer, None, 0, 0)


def count_sites(binary, record, samples):
    with binary.open("rb") as f:
        header = f.read(32)
    if header[:6] != b"\x7fELF\x02\x01":
        raise ValueError("expected little-endian ELF64")
    start, = struct.unpack_from("<Q", header, 24)
    addresses = sites(record)
    script = instructions(start, addresses)
    hits = {}
    for sample in samples:
        actual = observe(binary, script, sample)
        expected = counts(sample)
        if actual != expected:
            raise ValueError(f"{binary.name}/{sample.name}: expected {expected}, got {actual}")
        hits[sample.name] = actual
    live = observe(binary, script, lzvn_control())
    if live != (0, 0, 1, 1) + (0,) * 6:
        raise ValueError(f"{binary.name}: inactive LZVN counters {live}")
    return dict(stores=addresses, counts=hits, lzvn=live)


def main(actions):
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        raise ValueError("run through the rattle gate")
    audit = json.loads(actions.read_bytes())["programs"]
    apple = load_lib()
    samples = list(snapshots())
    if (len(samples) != 62 or len({s.name for s in samples}) != 62
            or len({s.stream for s in samples}) != 62):
        raise ValueError("missing or duplicate paired case")
    more = ordered()
    if (len(more) != 192 or len({s.stream for s in samples + more}) != 254
            or len({s.name for s in samples + more}) != 254):
        raise ValueError("missing or duplicate ordered case")
    queries = []
    for sample in samples + more:
        expected = sample.output if isinstance(sample, Snapshot) else sample.expected
        if isinstance(expected, bytes) and ref_decode(apple, sample.stream, len(expected)) != expected:
            raise ValueError(f"{sample.name}: Apple disagrees with the hand calculation")
        for fill in (0x55, 0xaa):
            for spare in (0, 64):
                item = sample.request(fill, spare)
                queries.append((item.request, item.expectations()))
    report = {}
    for name in ("scalar", "avx2", "avx512"):
        binary = Path("bazel-bin/probe", name).resolve(strict=True)
        record = audit["//probe:" + name]
        identify(binary, record["binary"])
        for query, expected in queries:
            run(binary, query, expected)
        info = dict(binary=record["binary"], calls=len(queries))
        if name != "scalar":
            info.update(count_sites(binary, record, samples + more))
        identify(binary, record["binary"])
        report[name] = info
    apple_count = len(samples) + sum(isinstance(s.expected, bytes) for s in more)
    print(json.dumps(dict(apple=apple_count, malformed=len(samples) + len(more) - apple_count,
                          programs=report, control=control(samples)), sort_keys=True))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
