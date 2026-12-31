"""Independent frame expectations. Body expectations live in instructions.py."""
from __future__ import annotations

import struct
from dataclasses import dataclass

EOS = b"bvx$"
HEADERS = {b"bvx-": 8, b"bvxn": 12, b"bvx1": 772, b"bvx2": 32, EOS: 4}
LIMIT = 1 << 28
REASONS = {
    10: "unsupported_bvxn unsupported_bvx1 unsupported_bvx2",
    11: "missing_eos",
    12: "short_tag short_header short_payload short_literals short_lmd short_operand short_literal",
    13: "bad_tag",
    14: "header_size payload_total empty_lzvn lzvn_size literal_overrun match_overrun raw_count",
    15: "payload_overflow",
    16: "trailing",
    17: "limit",
    18: "undefined",
    19: "unset_distance zero_distance far_distance",
    20: "missing_end early_end short_end",
}
EXIT = {name: code for code, names in REASONS.items() for name in names.split()}
Error = tuple[str, int]


@dataclass(frozen=True)
class Frame:
    tag: str
    start: int
    header: int
    end: int
    raw: int
    fields: tuple[int, ...] = ()

    def line(self):
        values = (self.tag, self.start, self.header, self.end, self.raw, *self.fields)
        return ("F " + " ".join(map(str, values)) + "\n").encode()


def inspect(data: bytes) -> tuple[list[Frame], Error | None]:
    frames = []
    p = 0
    while p < len(data):
        tag = data[p:p + 4]
        if len(tag) < 4:
            return frames, ("short_tag", p)
        if tag not in HEADERS:
            return frames, ("bad_tag", p)
        h = p + HEADERS[tag]
        if h > len(data):
            return frames, ("short_header", p)
        if tag == EOS:
            if h != len(data):
                return frames, ("trailing", h)
            return frames + [Frame("bvx$", p, h, h, 0)], None

        raw = struct.unpack_from("<I", data, p + 4)[0]
        fields = ()
        if tag in (b"bvx-", b"bvxn"):
            count = raw if tag == b"bvx-" else struct.unpack_from("<I", data, p + 8)[0]
            end = h + count
            if end > len(data):
                return frames, ("short_payload", p)
            if tag == b"bvxn":
                if not raw:
                    return frames, ("empty_lzvn", p)
                if count < 8:
                    return frames, ("lzvn_size", p)
        else:
            if tag == b"bvx1":
                total, nl, nm, lit, lmd, lb, *states = struct.unpack_from("<5Ii4Hi3H", data, p + 8)
                mb = states.pop(4)
                if lit + lmd > 0xffffffff:
                    return frames, ("payload_overflow", p)
                if total != lit + lmd:
                    return frames, ("payload_total", p)
                freq = (p + 50, p + 770)
            else:
                a, b, c = struct.unpack_from("<QQQ", data, p + 8)
                size = c & 0xffffffff
                if size < 32:
                    return frames, ("header_size", p)
                h = p + size
                if h > len(data):
                    return frames, ("short_header", p)
                freq = (p + 32, h)
                nl, lit, nm, lmd = [word & 0xfffff for word in (a, a >> 20, a >> 40, b >> 40)]
                lb, mb = [(word >> 60 & 7) - 7 for word in (a, b)]
                states = [b >> shift & 1023 for shift in range(0, 40, 10)]
                states += [c >> shift & 1023 for shift in (32, 42, 52)]
            split = h + lit
            end = split + lmd
            if split > len(data):
                return frames, ("short_literals", p)
            if end > len(data):
                return frames, ("short_lmd", p)
            fields = (*freq, split, nl, nm, lb, mb, *states)
        frames.append(Frame(tag.decode("ascii"), p, h, end, raw, fields))
        p = end
    return frames, ("missing_eos", p)
