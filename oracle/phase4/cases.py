"""Construct each input and its expected bytes or first error before consulting the model."""

from dataclasses import dataclass

from oracle.framing import EOS
from oracle.fse_cases import VN, frame, raw, replace_block
from oracle.lzvn_cases import END, vn
from oracle.phase4.protocol import MAX, Request
from oracle.phase4.windows import PREFIX, midstream, pack, windows

FILLS = (0, 0x55, 0xAA, 0xFF)


@dataclass(frozen=True)
class Case:
    name: str
    request: Request
    answers: tuple[bytes | tuple[str, int], ...]
    lines: int | None = None

    def expectations(self):
        results = self.request.expected()
        for i, (result, answer) in enumerate(zip(results, self.answers, strict=True), 1):
            got = result.output if result.error is None else result.error
            if got != answer:
                def brief(value):
                    return (len(value), value[:24]) if isinstance(value, bytes) else value
                raise ValueError(f"{self.name}/{i}: model {brief(got)} != hand {brief(answer)}")
            if self.lines is not None and result.commands.lines != self.lines:
                raise ValueError(f"{self.name}/{i}: wrong transition count")
        return results


def case(name, capacity, *pairs, src=0, dst=0, fill=0x55, lines=None):
    streams, answers = zip(*pairs)
    request = Request(streams, capacity, src, dst, fill, fill ^ 0x8F)
    return Case(name, request, answers, lines)


def pattern(size):
    return (bytes(range(251)) * ((size + 250) // 251))[:size]


def literal(data):
    n = len(data)
    if not n:
        return b""
    if n <= 15:
        return bytes([0xe0 + n]) + data
    if n <= 271:
        return bytes([0xe0, n - 16]) + data
    raise ValueError(n)


def repeat(n):
    if not 1 <= n <= 271:
        raise ValueError(n)
    return bytes([0xf0 + n]) if n < 16 else bytes([0xf0, n - 16])


def match(version, distance, length):
    # Select the constant M and D rows by the start of each value interval.
    m = length if length < 16 else 16 if length < 24 else 17 if length < 56 else 18
    mw, mb = (0, length) if m < 16 else {16: (3, 16), 17: (5, 24), 18: (8, 56)}[m]
    dw = (distance + 4).bit_length() - 3
    d = 4 * dw + ((distance + 4) >> dw) - 4
    low = (distance + 4) % (1 << dw)
    bits, offset = pack(((length - mb) << dw) | low, mw + dw)
    return frame(version, size=length, nl=0, l_symbol=0, m=m, d=d, cmd=PREFIX + bits, mb=offset)


def sizes(distance):
    return sorted({base + step for base in (distance, 16, 32, 64, 128)
                   for step in (-1, 0, 1) if 0 < base + step <= 271} | {1, 2, 12, 70})


def different(data, mask):
    return bytes(x ^ mask for x in data)


def seed_bytes(n, fill):
    # No byte in the first 129 positions can match the initial fill.
    return pattern(n).replace(bytes([fill]), b"\xfe")


def literal_rows(data):
    """Uniform 4-row symbols. A lane carries two high bits of its next symbol."""
    padded = data + bytes(-len(data) % 4)
    states = [4 * b + (padded[i+4] >> 6 if i+4 < len(padded) else 0)
              for i, b in enumerate(padded)]
    # Eight payload bits complete the next state. Pack in reverse read order.
    rows = states + [0]*4
    return dict(nl=len(padded), lit=bytes(s & 255 for s in reversed(rows[4:]))), rows[:4]


def fse_literals(v, data):
    n = len(data)
    symbol = n if n < 16 else 16 if n < 20 else 17 if n < 28 else 18 if n < 60 else 19
    base, width = ((n, 0) if n < 16 else
                   {16: (16, 2), 17: (20, 3), 18: (28, 5), 19: (60, 8)}[symbol])
    extra, offset = pack(n - base, width)
    params, initial = literal_rows(data)
    block = frame(v, size=n, l_symbol=symbol, cmd=PREFIX+extra, mb=offset,
                  groups={"X": dict.fromkeys(range(256), 4)}, states=(*initial, 0, 0, 0), **params)
    # A zero-byte match still checks D=1. Give it one byte of history.
    head = b"" if n else bytes([v])
    return (raw(head) if head else b"") + block + EOS, head + data


def fse_overlap(v, distance, count, spare):
    """M then L in one block, so the first command has room to overstore."""
    seed, tail = pattern(distance), different(pattern(spare), 0x80)
    params, initial = literal_rows(tail)
    # The first L state is halfway through symbol 0. It reads one zero
    # and moves to state 32 for L=60+extra. M moves from state 32 to 0.
    m, mw, extra = (12, 0, 0) if count == 12 else (18, 8, count - 56)
    d, dw = (7, 1) if distance == 10 else (3, 0)
    widths = (1, 1+mw, dw, 1+8, 1, dw)
    bits = 0
    for value, width in zip((0, extra, 0, spare-60, 0, 0), widths, strict=True):
        bits = (bits << width) | value
    cmd, mb = pack(bits, sum(widths))
    block = frame(v, size=count+spare, nm=2, d=d, cmd=PREFIX+cmd, mb=mb,
                  states=(*initial, 16, 32, 0), groups={"X": dict.fromkeys(range(256), 4),
                  "L": {0: 32, 19: 32}, "M": {0: 32, m: 32}}, **params)
    return raw(seed) + block + EOS, seed + (seed * count)[:count] + tail


def copies():
    for n in range(130):
        fill = FILLS[n % 4]
        data = seed_bytes(n, fill)
        # A literal-only LZVN block with zero output is illegal. At zero
        # test a zero-literal match in its place, with only prior history.
        second = different(data, 0x5A)
        block = vn(n, literal(second) + END) if n else vn(3, b"\x00\x01" + END)
        packet = block if n else raw(b"A") + block
        yield case(f"copy.{n}", n + 65, (raw(data) + EOS, data),
                   (packet + EOS, second or b"AAAA"), fse_literals(1, different(data, 0xA5)),
                   fse_literals(2, different(data, 0xC3)), (EOS, b""), fill=fill)
    for distance in range(1, 130):
        fill = FILLS[distance % 4]
        seed = seed_bytes(distance, fill)
        lengths = sizes(distance)
        # Keep a complete period in the prefix. Each next match starts
        # at the next phase of the same infinite sequence.
        total = sum(lengths)
        text = (seed * (2 + (total + 3) // distance))[:distance + total + 3]
        start = raw(seed)
        ops = b"\x07" + distance.to_bytes(2, "little") + b"".join(map(repeat, lengths))
        vn_block = vn(3 + total, ops + END)
        fse = b"".join(match(1 + i % 2, distance, n) for i, n in enumerate(lengths))
        yield case(f"period.{distance}", len(text), (start + vn_block + EOS, text),
                   (raw(different(seed, 0xA5)) + fse + EOS, different(text[:-3], 0xA5)), fill=fill)
    for distance in (65535, 65536, 262139):
        seed = pattern(distance)
        start = raw(seed)
        lengths = sizes(distance)
        size = sum(lengths)
        if distance == 65535:
            ops = b"\x07\xff\xff" + b"".join(map(repeat, lengths))
            blob = vn(size + 3, ops + END)
            yield case("period.65535", distance + size + 3,
                       (start + blob + EOS, seed + seed[:size + 3]))
        else:
            for v in (1, 2):
                blob = b"".join(match(v, distance, n) for n in lengths)
                yield case(f"period.{distance}.v{v}", distance + size,
                           (start + blob + EOS, seed + seed[:size]))
    for fill in FILLS:
        for distance, count, spare in ((10, 12, 0), (10, 12, 78), (3, 70, 0), (3, 70, 80)):
            seed = pattern(distance)
            tail = b"Z" * spare
            if distance == 10:
                ops = b"\xa2\x29\x00"  # One medium-distance match, M=12.
                history = seed
            else:
                ops = b"\x00\x03" + repeat(count)
                history = seed + seed
            block = vn(len(history) - distance + count + spare, ops + literal(tail) + END)
            text = history + (seed * count)[:count] + tail
            yield case(f"overlap.{distance}.{spare}.{fill}", len(text),
                       (raw(seed) + block + EOS, text), fill=fill)
            if spare:
                for v in (1, 2):
                    pair = fse_overlap(v, distance, count, spare)
                    yield case(f"overlap.v{v}.{distance}.{spare}.{fill}", len(pair[1]), pair,
                               fill=fill, lines=(spare+3)//4*4 + 3)


def boundaries():
    first = {"raw": (raw(b"ab"), b"ab"), "vn": (VN, b"abc"),
             "v1": (frame(1), b"XXXX"), "v2": (frame(2), b"XXXX")}
    for key, (block, answer) in first.items():
        for prior, (previous, head) in {"start": (b"", b""), **first}.items():
            total = len(head) + len(answer)
            for capacity in sorted({0, total - 1, total, total + 1, total + 65}):
                outcome = head + answer if capacity >= total else (
                    "limit", 0 if capacity < len(head) else len(previous))
                yield case(f"budget.{prior}.{key}.{capacity}", capacity,
                           (previous + block + EOS, outcome))
        distance = len(answer)
        for tag, tail in (("vn", vn(3, bytes([0, distance]) + END)),
                          ("v1", match(1, distance, 3)), ("v2", match(2, distance, 3))):
            yield case(f"history.{key}.{tag}", distance + 3,
                       (block + tail + EOS, answer + (answer * 3)[:3]))
    for size in (0, 64):
        head = pattern(size)
        start = raw(head) if size else b""
        empty = [raw(b""), vn(0, END), *(frame(v, size=0, nl=0, nm=0) for v in (1, 2))]
        for block in empty:
            answer = ("empty_lzvn", len(start)) if block.startswith(b"bvxn") else head
            yield case(f"empty.{size}.{block[:4].decode()}", size, (start + block + EOS, answer))
    for i in range(64):
        seed = pattern(129)
        stream = raw(seed) + vn(129, literal(seed) + END) + match(2, 129, 129) + EOS
        overlap = raw(b"abc") + match(1, 3, 70) + EOS
        for delta in (0, 1, 31):
            yield case(f"alignment.{i}.{delta}", 387, (stream, seed * 3),
                       (overlap, (b"abc" * 25)[:73]), src=i, dst=(i + delta) % 64,
                       fill=FILLS[(i + delta) % 4])


def sequences():
    seed = frame(2)
    unset = frame(1, d=0)
    stale = (unset + EOS, ("unset_distance", len(unset) - 1))
    block = (seed + unset + EOS, ("unset_distance", len(seed + unset) - 1))
    later = raw(b"ab") + raw(b"012345678")
    first = (seed + EOS, b"XXXX")
    last = (raw(b"!") + EOS, b"!")
    fail = (later + EOS, ("limit", 10))
    short = (raw(b"ab") + b"bvx", ("short_tag", 10))
    carry = vn(3, b"\x00\x01" + END)
    reuse = vn(3, b"\xf3" + END)
    head = raw(b"B") + carry
    rejected = (raw(b"B") + reuse + EOS, ("unset_distance", 21))
    fresh = ((head + EOS, b"BBBB"), rejected, first, stale, last, fail, (EOS, b""), short)
    yield case("sequence.reuse", 8, *fresh)
    for index, pair in enumerate(fresh):
        yield case(f"sequence.fresh.{index}", 8, pair, fill=0xAA)
    yield case("sequence.reuse-block", 8, block, (head + reuse + EOS,
               ("unset_distance", len(head) + 12)))
    yield case("sequence.scratch", 8, fail, last, (EOS, b""), first, short, last)
    yield case("sequence.literal", 9, (vn(4, b"\x40\x01Z" + END) + EOS, b"ZZZZ"),
               (VN + EOS, b"abc"), (frame(1, nl=4, l_symbol=1, m=8, size=9) + EOS, b"X" * 9))
    for v in (1, 2):
        yield case(f"sequence.m0.v{v}", 6, (replace_block(v, 96) + EOS, b"XYXYXY"),
                   (replace_block(v, 80) + EOS, b"XYXXXX"))
    # The last triple completes all reads, then fails its match count.
    last_bad = bytearray(replace_block(1, 96))
    last_bad[4:8] = (5).to_bytes(4, "little")
    yield case("sequence.last", 16, (raw(b"!") + last_bad + EOS, ("match_overrun", 9 + 781)))
    yield case("sequence.no-history", 8, first, (carry + EOS, ("far_distance", 12)), last)


def cases():
    yield from copies()
    yield from boundaries()
    for sample in sequences():
        yield sample
        for i, prior in enumerate(sample.answers[:-1], 1):
            if isinstance(prior, tuple):
                yield case(f"fresh.{sample.name}.{i+1}", sample.request.capacity,
                           (sample.request.calls[i], sample.answers[i]), fill=sample.request.fill ^ 255)
    for name, (packet, capacity, answer, lines) in windows():
        yield case("window." + name, capacity, (packet, answer), lines=lines)
    for name, (packet, capacity, answer, lines) in midstream():
        yield case("midstream." + name, capacity, (packet, answer), lines=lines)
    # The response includes full inputs even on errors. Exercise all inclusive
    # request limits without making the decoder expand millions of commands.
    large = b"?" * MAX
    yield case("limits.sum", 0, *((large, ("bad_tag", 0)),) * 4)
    yield case("limits.capacity", MAX, (EOS, b""), (b"", ("missing_eos", 0)))
