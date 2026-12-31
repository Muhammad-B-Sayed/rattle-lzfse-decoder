"""Independent, bounded LZVN expectations for the candidate protocol."""
from __future__ import annotations

from dataclasses import dataclass
from oracle.framing import inspect

# Transcribed by row from the pinned 256-way Apple dispatch. Lower-case
# l and m are short literal and match. Upper-case L and M have an operand.
TABLE = (
    "ssssssed" "ssssssnd"                 # 00
    "ssssssnd" "ssssss?d"                 # 10
    "ssssss?d" "ssssss?d"                 # 20
    "ssssss?d" "ssssss?d"                 # 30
    "sssssspd" "sssssspd"                 # 40
    "sssssspd" "sssssspd"                 # 50
    "sssssspd" "sssssspd"                 # 60
    "????????" "????????"                 # 70
    "sssssspd" "sssssspd"                 # 80
    "sssssspd" "sssssspd"                 # 90
    "iiiiiiii" "iiiiiiii"                 # a0
    "iiiiiiii" "iiiiiiii"                 # b0
    "sssssspd" "sssssspd"                 # c0
    "????????" "????????"                 # d0
    "Llllllll" "llllllll"                 # e0
    "Mmmmmmmm" "mmmmmmmm"                 # f0
)
WIDTH = dict(s=2, d=3, i=3, p=1, n=1, l=1, L=2, m=1, M=2, e=8)
MAX = (1 << 63) - 1
BODY_ERRORS = {
    "undefined", "short_operand", "short_literal", "missing_end", "literal_overrun",
    "match_overrun", "zero_distance", "far_distance", "unset_distance", "raw_count",
    "early_end", "short_end",
}


@dataclass(frozen=True, slots=True)
class Op:
    block: int
    pos: int
    end: int
    opcode: int
    literals: int
    match: int
    source: str
    distance: int
    before: int
    after: int

    def line(self):
        return (f"O {self.block} {self.pos} {self.end} {self.opcode} {self.literals} "
                f"{self.match} {self.source} {self.distance} {self.before} {self.after}\n").encode()


def fields(k, op, operand, previous):
    if k in "sdp":
        d = ((op & 7) << 8) + operand if k == "s" else operand if k == "d" else previous
        return op >> 6, 3 + ((op >> 3) & 7), "reuse" if k == "p" else "set", d
    if k == "i":
        return (op >> 3) & 3, 3 + 4 * (op & 7) + (operand & 3), "set", operand >> 2
    if k in "mM":
        return 0, 16 + operand if k == "M" else op & 15, "reuse", previous
    if k in "lL":
        return 16 + operand if k == "L" else op & 15, 0, "keep", previous
    return 0, 0, "keep", previous


def block(data, f, out, trace):
    p, distance, left = f.header, 0, f.raw
    while True:
        op = data[p]
        k = TABLE[op]
        if k == "?":
            return "undefined", p
        width = WIDTH[k]
        if k == "e":
            if f.end - p != width:
                return ("short_end" if f.end - p < width else "early_end"), p
            if left:
                return "raw_count", p
            trace.append(Op(f.start, p, f.end, op, 0, 0, "end", distance, len(out), len(out)))
            return None
        if width > f.end - p:
            return "short_operand", p
        literal = p + width
        operand = int.from_bytes(data[p+1:literal], "little")
        l, m, source, d = fields(k, op, operand, distance)
        end = literal + l
        if end > f.end:
            return "short_literal", p
        if end == f.end:
            return "missing_end", p
        if l > left:
            return "literal_overrun", p
        if m > left - l:
            return "match_overrun", p
        before = len(out)
        if m:
            if d == 0:
                return ("unset_distance" if source == "reuse" else "zero_distance"), p
            if d > before + l:
                return "far_distance", p
        out.extend(data[literal:end])
        if m:
            # Use the unmodified period, unlike a forward-copy implementation.
            period = out[-d:][:m]
            out.extend((period * ((m + d - 1) // d))[:m])
        trace.append(Op(f.start, p, end, op, l, m, source, d, before, len(out)))
        left -= l + m
        p, distance = end, d


def evaluate(data, budget):
    frames, error = inspect(data)
    out, trace = bytearray(), []
    for f in frames:
        if f.tag == "bvx$":
            break
        if f.tag not in ("bvx-", "bvxn"):
            return None, trace, ("unsupported_" + f.tag, f.start)
        if len(out) + f.raw > MAX:
            return None, trace, ("output_overflow", f.start)
        if len(out) + f.raw > budget:
            return None, trace, ("limit", f.start)
        if f.tag == "bvx-":
            out.extend(data[f.header:f.end])
        else:
            failure = block(data, f, out, trace)
            if failure:
                return None, trace, failure
    return (None if error else bytes(out)), trace, error
