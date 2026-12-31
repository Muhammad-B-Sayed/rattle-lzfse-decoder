#!/usr/bin/python3 -S
"""Phase 3 test double. Only the Phase 2 double's framing, CLI and LZVN code is shared."""

import os
import sys

from test_candidate import FAULT, Reject, main

# Construct a bit-string tree for the five families. The first character is bit 0.
CODES = (("0", 1, 0), ("10", 1, 2), ("110", 2, 4), ("1110", 4, 8), ("1111", 10, 24))
MAXIMUM = [64, 64, 256, 1024]


def unpack(buf, at, stop, v1):
    if v1:
        return [buf[i] + 256 * buf[i + 1] for i in range(at, stop, 2)]
    if at == stop:
        raise Reject(14, "missing_weights", at)
    stream = "".join(f"{byte:08b}"[::-1] for byte in buf[at : min(stop, at + 630)])
    cursor = 0
    values = []
    for symbol in range(360):
        for code, width, bias in CODES:
            if stream.startswith(code, cursor):
                last = cursor + len(code) + width
                if FAULT == "bad-width" and code == "1111":
                    last -= 1
                if last <= len(stream):
                    values.append(bias + int(stream[cursor + len(code) : last][::-1], 2))
                    cursor = last
                break
        if len(values) <= symbol:
            raise Reject(12, "short_weight", at + cursor // 8)
    used = at + (cursor + 7) // 8
    if FAULT == "no-residual" and cursor % 8:
        raise Reject(14, "extra_weights", used)
    if used < stop and FAULT != "ignore-extra":
        if FAULT == "floor-extra":
            used = at + cursor // 8
        raise Reject(14, "extra_weights", used)
    return values


def build(index, counts):
    n = MAXIMUM[index]
    result = []
    for symbol, f in enumerate(counts):
        if not f:
            continue
        extra, value = 0, symbol
        if index == 2:
            extra, tail = divmod(symbol, 4)
            value = (4 + tail) * (1 << extra) - 4
        elif index < 2 and symbol > 15:
            extra, value = (
                ((2, 16), (3, 20), (5, 28), (8, 60)),
                ((3, 16), (5, 24), (8, 56), (11, 312)),
            )[index][symbol - 16]
        shift = n.bit_length() - f.bit_length()
        split = (2 * n >> shift) - f
        for j in range(f):
            if j < split:
                width, delta = shift, ((f + j) << shift) - n
            else:
                width = shift - 1
                delta = (j - split) << width
                if FAULT == "split":
                    delta ^= 1
            result.append((symbol, width, delta, extra, value))
    return result


def decode(src, mode, tag, start, head, end, size, fields, out, lines):
    freq, stop, mid, nlit, count, xoff, coff, *state = fields

    def fail(reason, pos=start, code=14):
        raise Reject(code, reason, pos)

    if nlit > 40000:
        fail("literal_count")
    if nlit & 3:
        fail("literal_group")
    if count > 10000:
        fail("command_count")
    for value, maximum, label in zip(state, [1024] * 4 + MAXIMUM[:3], ["literal"] * 4 + list("lmd")):
        if value >= maximum:
            fail(label + "_state")
    if FAULT == "inherit" and freq == stop and batch.weights:
        values = batch.weights
    else:
        values = unpack(src, freq, stop, tag == b"bvx1")
    if FAULT == "inherit":
        batch.weights = values
    groups = [values[:20], values[20:40], values[40:104], values[104:]]
    for part, total, token in zip(groups, MAXIMUM, ["l", "m", "d", "literal"]):
        if FAULT == "undersum" and sum(part) == total - 1:
            part[part.index(max(part))] += 1
        if sum(part) != total:
            fail(token + "_sum", freq)
    tables = [build(i, group) for i, group in enumerate(groups)]
    if mode in ("fse-tables", "lmd-stream"):
        lines.append(" ".join(map(str, ["F", tag.decode(), start, head, end, size, *fields])))
    if mode == "fse-tables":
        for key, group in zip("LMDX", groups):
            for i, v in enumerate(group):
                lines.append(f"W {start} {key} {i} {v}")
        for key, rows in zip("LMDX", tables):
            for i, row in enumerate(rows):
                lines.append(" ".join(map(str, ["T", start, key, i, *row])))

    def init(lo, hi, offset, family, floor):
        if FAULT == "clamp-offset":
            offset = min(0, max(offset, -8))
        if offset not in range(-8, 1):
            fail(family + "_offset", lo)
        bits = (hi - lo) * 8 + offset
        if FAULT == "cursor" and bits < floor:
            return floor
        if bits < floor:
            fail(family + "_cursor", lo)
        if offset and src[hi - 1] >= 2 ** (8 + offset) and FAULT != "ignore-padding":
            fail(family + "_padding", hi - 1)
        return bits

    def read(alphabet, lane, why):
        nonlocal remaining
        _, width, increment, extra, value = tables[alphabet][state[lane]]
        new_pos = remaining - width - extra
        if new_pos < floor:
            if FAULT == "literal-start" and why == "literal":
                fail("literal_bits", head, 12)
            if FAULT == "late-anchor" and why in ("m", "d"):
                fail(why + "_bits", mid + (remaining - 1) // 8, 12)
            fail(why + "_bits", anchor, 12)
        chunk = 0
        for bit in range(remaining - 1, new_pos - 1, -1):
            chunk = 2 * chunk + ((src[origin + bit // 8] >> (bit % 8)) & 1)
        if FAULT == "refill" and remaining // 8 != new_pos // 8:
            chunk ^= 1
        if FAULT != "stuck-state":
            state[lane] = increment + (chunk >> extra)
        remaining = new_pos
        return value + chunk % (2**extra)

    floor, origin = 0, head
    remaining = init(head, mid, xoff, "literal", 0)
    literals = bytearray()
    for i in range(nlit):
        anchor = head + (remaining - 1) // 8 if remaining else head
        before, lane = remaining, i & 3
        if FAULT == "single-lane":
            lane = 0
        literal = read(3, lane, "literal")
        if mode == "lmd-stream":
            lines.append(
                " ".join(map(str, ["X", start, i, lane, literal, head, before, remaining, *state[:4]]))
            )
        literals.append(literal)
    if end - mid < 8:
        fail("command_prefix", mid, 12)
    floor, origin = 64, mid
    remaining = init(mid, end, coff, "command", floor)
    start_size = len(out)
    distance, used, target = batch.previous if FAULT == "carry-fse" else 0, 0, start_size + size
    for i in range(count):
        anchor = mid + (remaining - 1) // 8
        before = remaining
        length = read(0, 4, "l")
        lpos = remaining
        match = read(1, 5, "m")
        mpos = remaining
        d = read(2, 6, "d")
        if used + length > nlit:
            fail("literal_overdraw", anchor)
        if len(out) + length > target:
            fail("literal_overrun", anchor)
        if len(out) + length + match > target:
            fail("match_overrun", anchor)
        if d and not (FAULT == "stale-M0" and distance and not match):
            distance = d
        if FAULT == "narrow-D":
            distance &= 65535
        if distance == 0:
            fail("unset_distance", anchor, 19)
        if len(out) + length - (start_size if FAULT == "no-history" else 0) < distance:
            fail("far_distance", anchor, 19)
        out += literals[used : used + length]
        used += length
        for _ in range(match):
            out.append(out[-distance])
        if mode == "lmd-stream":
            lines.append(
                " ".join(
                    map(
                        str,
                        [
                            "C",
                            start,
                            i,
                            mid,
                            before,
                            lpos,
                            mpos,
                            remaining,
                            length,
                            match,
                            d,
                            distance,
                            *state[4:],
                            used,
                            len(out),
                        ],
                    )
                )
            )
    if len(out) != target:
        fail("raw_count")
    batch.previous = distance


def write(buf):
    view = memoryview(buf)
    while view:
        try:
            view = view[os.write(1, view) :]
        except OSError:
            if FAULT == "ignore-late":
                return
            if FAULT == "mixed-late":
                os.write(2, b"ERR raw_count 0\n")
            raise


def batch(src, mode, tag, start, head, end, size, fields, out, lines):
    try:
        decode(src, mode, tag, start, head, end, size, fields, out, lines)
    finally:
        if lines and mode in ("fse-tables", "lmd-stream"):
            if sys.exc_info()[0] is Reject and FAULT == "omit-committed":
                del lines[1:]
            if sys.exc_info()[0] is Reject and FAULT == "failed-command":
                lines.append(f"C {start} 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0")
            text = ("\n".join(lines) + "\n").encode()
            lines.clear()
            if FAULT == "early-diagnostic" and sys.exc_info()[0] is Reject:
                _, name, pos = sys.exc_info()[1].args
                os.write(2, f"ERR {name} {pos}\n".encode())
                write(text)
                sys.exit(sys.exc_info()[1].args[0])
            batch.count += 1
            if FAULT == "swap-batches" and batch.count <= 2:
                if batch.count == 1:
                    batch.saved = text
                else:
                    write(text)
                    write(batch.saved)
                    batch.saved = b""
            elif FAULT != "drop-batch" or batch.count != 2:
                if FAULT == "alter-record":
                    text = b"!" + text[1:]
                write(text)
                if FAULT == "repeat-batch" and batch.count == 2:
                    write(text)


batch.saved = b""
batch.count = batch.previous = 0
batch.weights = None
if __name__ == "__main__":
    sys.exit(main(batch))
