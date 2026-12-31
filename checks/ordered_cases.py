"""Hand calculations for 32-byte command copies and pending commands."""

from dataclasses import dataclass

from oracle.framing import EOS
from oracle.fse_cases import frame, raw
from oracle.phase4.cases import case, literal_rows
from oracle.phase4.windows import PREFIX, pack


@dataclass(frozen=True)
class Sample:
    name: str
    stream: bytes
    expected: bytes | tuple[str, int]
    cap: int
    hits: tuple[int, int, int, int]

    def request(self, fill, spare):
        return case(
            self.name, self.cap + spare, (self.stream, self.expected), src=61, dst=47, fill=fill
        )


def entry(v, m, d, sticky, short):
    count = 2 if sticky else 1
    seed = bytes(range(64))
    lead = raw(seed)
    symbols = bytes(range(159, 179))
    info, lanes = literal_rows(symbols)
    ms, base, bits = (17, 24, 5) if m < 56 else (18, 56, 8) if m < 312 else (19, 312, 11)
    groups = {"X": dict.fromkeys(range(256), 4)}
    if sticky:
        groups["D"] = {0: 128, 12: 128}
    val = 0
    width = 0
    want = bytearray(seed)
    for i in range(count):
        before = width
        val = val << bits | (m - base)
        width += bits
        if sticky:
            # One state bit selects the repeat-distance row for the next command.
            val <<= 1
            width += 1
        if not i:
            val = val << 3 | (d - 28)
            width += 3
        want.extend(symbols[3 * i : 3 * i + 3])
        for _ in range(m):
            want.append(want[-d])
    payload, offset = pack(val, width)
    # Keep a full readable window, even for the second command.
    stream = PREFIX + b"\xd8\x85\x3e\x61\x19\x82\xf9\xb7" + payload
    delta = 3 + m
    block = frame(
        v,
        size=delta * count - int(short),
        nm=count,
        l_symbol=3,
        m=ms,
        d=12,
        cmd=stream,
        mb=offset,
        groups=groups,
        states=(*lanes, 0, 0, 128 if sticky else 0),
        **info,
    )
    name = f"v{v}.m{m}.d{d}.repeat{int(sticky)}.short{int(short)}"
    answer = bytes(want)
    if short:
        answer = ("match_overrun", len(lead) + len(block) - len(payload) + (width - before - 1) // 8)
    done = count - int(short)
    # Each accepted long command has one last anchored store.
    if d < min(m, 32):
        done = 0
    hits = (done if m <= 32 else 0, (m - 1) // 32 * done, done if m > 32 else 0, count - done)
    return Sample(name, lead + block + EOS, answer, len(want), hits)


def counts(sample):
    """Order is ordinary FSE, LZVN, deferred copy, then four assembly sites."""
    if isinstance(sample, Sample):
        return (0,) * 6 + sample.hits
    name = sample.name.split(".")
    short = long = deferred = 0
    # Derive from the fixed fixture widths. Only four of the 16 five-bit
    # commands, or one of the eight eight-bit commands, have a full window.
    if name[0] == "overlap":
        width, _, m = map(int, name[2:])
        if width == 32:
            if m == 17:
                short = 4
            else:
                deferred = 4
        else:
            long = 1
    elif name[0] == "short":
        _, _, l, m, n, nl = name
        if int(l) == 0 and int(m) == 1 and int(nl) == 16:
            short = max(0, int(n) - 31)
    return (
        sample.hits32 - short,
        max(0, sample.hits64 - long),
        0,
        0,
        0,
        0,
        short,
        long,
        long,
        deferred,
    )


def ordered():
    return [
        entry(v, m, d, sticky, short)
        for v in (1, 2)
        for m in (32, 33, 63, 64, 65, 96, 97, 2359)
        for d in (31, 32, 33)
        for sticky in (False, True)
        for short in (False, True)
    ]
