"""Independent Phase 3 interpreter. Never calls the candidate or the v2 converter."""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass

from oracle import framing, instructions

SIZES = (64, 64, 256, 1024)
GROUPS = "LMDX"
CUTS = (0, 20, 40, 104, 360)
EXITS = {
    **framing.EXIT,
    **{
        name: code
        for code, names in (
            (12, "short_weight literal_bits command_prefix l_bits m_bits d_bits"),
            (
                14,
                "literal_count literal_group command_count literal_state l_state m_state d_state "
                "missing_weights extra_weights l_sum m_sum d_sum literal_sum literal_offset "
                "literal_cursor literal_padding command_offset command_cursor command_padding "
                "literal_overdraw",
            ),
        )
        for name in names.split()
    },
}
TRACE_LIMIT = 16 << 20


@dataclass(frozen=True)
class Trace:
    size: int
    lines: int
    sha256: str
    # Each entry records a byte interval (by length), digest and line count.
    batches: tuple[tuple[int, str, int], ...]


class Records:
    """Count output as it is generated. Never accumulate the lines of a large trace."""

    def __init__(self):
        self.hasher = hashlib.sha256()
        self.batches = []
        self.reset()

    def reset(self):
        self.local = hashlib.sha256()
        self.size = self.lines = 0

    def add(self, line):
        self.size += len(line)
        self.lines += 1
        self.local.update(line)
        self.hasher.update(line)

    def flush(self):
        if self.size:
            self.batches.append((self.size, self.local.hexdigest(), self.lines))
            self.reset()

    def finish(self):
        self.flush()
        return Trace(
            sum(b[0] for b in self.batches),
            sum(b[2] for b in self.batches),
            self.hasher.hexdigest(),
            tuple(self.batches),
        )


@dataclass
class Result:
    output: bytes | None
    error: framing.Error | None
    ops: bytes
    tables: Trace
    commands: Trace


class Invalid(Exception):
    pass


def require(condition, reason, position):
    if not condition:
        raise Invalid(reason, position)


def weights(data, f):
    start, end = f.fields[:2]
    if f.tag == "bvx1":
        return struct.unpack_from("<360H", data, start)
    require(end > start, "missing_weights", start)
    values = []
    p = 8 * start
    for _ in range(360):
        # Classify with zero extension. Charge only the selected code's actual width.
        at = p // 8
        z = int.from_bytes(data[at : min(at + 3, end)], "little") >> (p % 8)
        if not z & 1:
            n, w = 2, z >> 1 & 1
        elif z & 3 == 1:
            n, w = 3, 2 + (z >> 2 & 1)
        elif z & 7 == 3:
            n, w = 5, 4 + (z >> 3 & 3)
        elif z & 15 == 7:
            n, w = 8, 8 + (z >> 4 & 15)
        else:
            n, w = 14, 24 + (z >> 4 & 1023)
        require(p + n <= end * 8, "short_weight", at)
        values.append(w)
        p += n
    require(end * 8 - p < 8, "extra_weights", (p + 7) // 8)
    return values


def rows(alphabet, counts, n):
    """Each positive run doubles f+j until it reaches n. Value intervals are adjacent."""
    base = 0
    table = []
    for symbol, freq in enumerate(counts):
        if alphabet == "D":
            extra = symbol // 4
        elif alphabet in "LM" and symbol >= 16:
            extra = {"L": (2, 3, 5, 8), "M": (3, 5, 8, 11)}[alphabet][symbol - 16]
        else:
            extra = 0
        for u in range(freq, 2 * freq):
            width = 0
            while u < n:
                width += 1
                u *= 2
            table.append((symbol, width, u - n, extra, base))
        base += 1 << extra
    return table


class Reader:
    def __init__(self, data, start, end, offset, command=False):
        name = "command" if command else "literal"
        self.floor = 64 if command else 0
        self.at = start
        self.data = data
        if command:
            require(end - start >= 8, "command_prefix", start)
        require(-8 <= offset <= 0, name + "_offset", start)
        self.pos = 8 * (end - start) + offset
        require(self.pos >= self.floor, name + "_cursor", start)
        if offset:
            require(not data[end - 1] >> (8 + offset), name + "_padding", end - 1)

    def anchor(self):
        return self.at + max(0, self.pos - 1) // 8

    def take(self, row, label, anchor):
        _, k, delta, e, base = row
        before = self.pos
        self.pos -= k + e
        require(self.pos >= self.floor, label, anchor)
        lo = self.at + self.pos // 8
        hi = self.at + (before + 7) // 8
        bits = (int.from_bytes(self.data[lo:hi], "little") >> (self.pos & 7)) if k + e else 0
        return base + (bits & ((1 << e) - 1)), delta + ((bits >> e) & ((1 << k) - 1))


def decode_block(data, f, out, tables, commands):
    first, _, split, nl, nm, lb, mb, *states = f.fields
    p, h = f.start, f.header
    require(nl <= 40000, "literal_count", p)
    require(nl % 4 == 0, "literal_group", p)
    require(nm <= 10000, "command_count", p)
    require(max(states[:4]) < 1024, "literal_state", p)
    for name, state, n in zip("lmd", states[4:], SIZES):
        require(state < n, name + "_state", p)
    w = weights(data, f)
    groups = [w[a:b] for a, b in zip(CUTS, CUTS[1:])]
    for name, group, n in zip(("l", "m", "d", "literal"), groups, SIZES):
        require(sum(group) == n, name + "_sum", first)
    decoders = [rows(*args) for args in zip(GROUPS, groups, SIZES)]
    tables.add(f.line())
    commands.add(f.line())
    for name, group in zip(GROUPS, groups):
        for j, freq in enumerate(group):
            tables.add(f"W {p} {name} {j} {freq}\n".encode())
    for name, decoder in zip(GROUPS, decoders):
        for j, (sym, k, delta, extra, base) in enumerate(decoder):
            tables.add(f"T {p} {name} {j} {sym} {k} {delta} {extra} {base}\n".encode())

    r = Reader(data, h, split, lb)
    literals = bytearray()
    for i in range(nl):
        lane = i % 4
        before = r.pos
        value, states[lane] = r.take(decoders[3][states[lane]], "literal_bits", r.anchor())
        literals.append(value)
        commands.add(
            f"X {p} {i} {lane} {value} {h} {before} {r.pos} "
            f"{states[0]} {states[1]} {states[2]} {states[3]}\n".encode()
        )

    r = Reader(data, split, f.end, mb, command=True)
    left, used, distance = f.raw, 0, 0
    for i in range(nm):
        pos, before = r.anchor(), r.pos
        length, states[4] = r.take(decoders[0][states[4]], "l_bits", pos)
        after_l = r.pos
        match, states[5] = r.take(decoders[1][states[5]], "m_bits", pos)
        after_m = r.pos
        coded, states[6] = r.take(decoders[2][states[6]], "d_bits", pos)
        require(used + length <= nl, "literal_overdraw", pos)
        require(length <= left, "literal_overrun", pos)
        require(length + match <= left, "match_overrun", pos)
        distance = coded or distance
        require(distance, "unset_distance", pos)
        require(distance <= len(out) + length, "far_distance", pos)
        out.extend(literals[used : used + length])
        used += length
        if match:
            origin = len(out) - distance
            pattern = out[origin : origin + min(distance, match)]
            out.extend((pattern * ((match + distance - 1) // distance))[:match])
        left -= length + match
        commands.add(
            f"C {p} {i} {split} {before} {after_l} {after_m} {r.pos} {length} {match} "
            f"{coded} {distance} {states[4]} {states[5]} {states[6]} {used} {len(out)}\n".encode()
        )
    require(left == 0, "raw_count", p)


def evaluate(data, budget=framing.LIMIT):
    frames, error = framing.inspect(data)
    out, ops = bytearray(), []
    tables, commands = Records(), Records()
    try:
        for f in frames:
            if f.tag == "bvx$":
                break
            require(len(out) + f.raw <= instructions.MAX, "output_overflow", f.start)
            require(len(out) + f.raw <= budget, "limit", f.start)
            if f.tag == "bvx-":
                out.extend(data[f.header : f.end])
            elif f.tag == "bvxn":
                issue = instructions.block(data, f, out, ops)
                if issue:
                    raise Invalid(*issue)
            else:
                decode_block(data, f, out, tables, commands)
                tables.flush()
                commands.flush()
    except Invalid as exc:
        error = exc.args
    return Result(
        None if error else bytes(out),
        error,
        b"".join(o.line() for o in ops),
        tables.finish(),
        commands.finish(),
    )
