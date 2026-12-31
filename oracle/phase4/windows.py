"""Hand-built transitions. The width and anchor calculations use no decoder tables."""

from oracle.framing import EOS
from oracle.fse_cases import frame, raw

PREFIX = bytes.fromhex("d1 e2 f3 a4 b5 c6 97 88")
MAXIMUM = (63, 63, 255)
DISTANCE = 229372
HISTORY = (bytes(range(251)) * 914)[:DISTANCE]
LEAD = raw(HISTORY)


def pack(value, width):
    size = (width + 7) // 8
    return value.to_bytes(size, "little"), width - 8 * size


def quartet(version, cursor, states=None, failure=None):
    # State 0 consumes ten bits to give X, 1 consumes one to give Y,
    # and 2 gives Y for free. Four ten-bit transitions choose the next rows.
    first = states is None
    states = states or (0, 0, 0, 0)
    value = sum(s << (30 - 10*i) for i, s in enumerate(states))
    free = max(0, cursor - 40)
    lit, offset = pack((value << free) | ((1 << free) - 1), cursor)
    n = 4 if first else 8
    data = frame(version, nl=n, size=n, l_symbol=n, groups={"X": {88: 1, 89: 1023}},
                 lit=lit, lb=offset, cmd=PREFIX)
    start = len(data) - len(PREFIX) - len(lit)
    if failure:
        before = cursor if first else free
        before -= sum({0: 10, 1: 1, 2: 0}[s] for s in states[:failure-1])
        answer = ("literal_bits", start + max(0, before - 1) // 8)
        lines = (0 if first else 4) + failure
    else:
        answer = b"XXXX" + (b"" if first else bytes(88 if not s else 89 for s in states))
        lines = n + 2
    return data + EOS, n, answer, lines


def triple(version, cursor, states=None, failure=None):
    # Each high row has one entry. First L=60, M=312, D=229372 with
    # 6+8, 6+11 and 8+15 bits. Each low row uses one bit at state 0,
    # zero at state 1. Only the high bits choose each successor.
    first = states is None
    l, m, d = states or (0, 0, 0)
    free = max(0, cursor - 54)
    payload = (l << 48) | (m << 34) | (d << 15)
    cmd, offset = pack((payload << free) | ((1 << free) - 1), cursor)
    block = frame(version, size=372, nl=60, nm=1 if first else 2, cmd=PREFIX + cmd,
                  mb=offset, states=(0, 0, 0, 0, *MAXIMUM),
                  groups={"L": {0: 63, 19: 1}, "M": {0: 63, 19: 1}, "D": {1: 255, 63: 1}})
    data = LEAD + block
    if failure:
        before = cursor if first else free
        mid = len(data) - len(cmd) - 8
        answer = (failure + "_bits", mid + (64 + before - 1) // 8)
        lines = 61 if first else 62
    else:
        answer = HISTORY + b"X" * 60 + HISTORY[60:372]
        lines = 62 if first else 63
    return data + EOS, DISTANCE + 372, answer, lines


def midstream():
    """Reach a second full window with ones in every already consumed high bit."""
    for v in (1, 2):
        for cursor in range(65, 72):
            # Quartet 1 selects state 1023 in each lane. Both 0 and 1023
            # need ten bits. The last quartet reads Y,Y,Y,X in ten bits.
            first = (1 << 40) - 1
            second = (3 << 30) | (3 << 20) | (3 << 10)
            bits = (first << cursor) | (second << (cursor - 40))
            lit, lb = pack(bits, cursor + 40)
            packet = frame(v, nl=12, size=12, l_symbol=12, lit=lit, lb=lb, cmd=PREFIX,
                           groups={"X": {88: 1, 89: 1022, 90: 1}})
            yield f"literal.v{v}.{cursor}", (packet + EOS, 12, b"XXXXZZZZYYYX", 14)

            # Triple 1 returns to the same maximum-width states. Put 127
            # in the low D bits and supply that much extra real history.
            head = HISTORY + bytes(range(127))
            first = (63 << 48) | (63 << 34) | (255 << 15) | 127
            second = (1 << 34) | (1 << 15)
            bits = (first << cursor) | (second << (cursor - 54))
            cmd, mb = pack(bits, cursor + 54)
            packet = frame(v, size=744, nl=120, nm=3, cmd=PREFIX + cmd, mb=mb,
                           states=(0, 0, 0, 0, *MAXIMUM),
                           groups={"L": {0: 63, 19: 1}, "M": {0: 63, 19: 1}, "D": {1: 255, 63: 1}})
            # D1 = length head, D2 = length head - 127. Triple 3 reads
            # one bit and emits nothing. It still checks D=1.
            output = head + b"X"*60 + head[60:372] + b"X"*60 + head[559:871]
            yield f"command.v{v}.{cursor}", (raw(head) + packet + EOS, len(output), output, 124)


def windows():
    for v in (1, 2):
        for cursor in (0, 9, 10, 19, 20, 29, 30, 39, 40, 41, 63):
            fail = cursor // 10 + 1 if cursor < 40 else None
            yield f"literal.v{v}.{cursor}", quartet(v, cursor, failure=fail)
        for cursor in (0, 13, 14, 30, 31, 53, 54, 55, 63):
            fail = "l" if cursor < 14 else "m" if cursor < 31 else "d" if cursor < 54 else None
            yield f"command.v{v}.{cursor}", triple(v, cursor, failure=fail)
        for cursor in range(64, 72):
            lit = f"literal.v{v}.{cursor}."
            yield lit + "success", quartet(v, cursor, (2, 2, 2, 0))
            yield lit + "zero", quartet(v, cursor, (2, 2, 2, 2))
            # A third pull can fail only if fewer than 30 bits remain.
            if cursor < 70:
                yield lit + "third", quartet(v, cursor, (0, 0, 0, 0), 3)
                yield lit + "fourth", quartet(v, cursor, (0, 0, 1, 0), 4)
            else:
                yield lit + "fourth", quartet(v, cursor, (0, 0, 0, 0), 4)
            cmd = f"command.v{v}.{cursor}."
            yield cmd + "success", triple(v, cursor, (0, 1, 1))
            yield cmd + "zero", triple(v, cursor, (1, 1, 1))
            if cursor < 68:
                yield cmd + "l", triple(v, cursor, MAXIMUM, "l")
            else:
                yield cmd + "max", triple(v, cursor, MAXIMUM, "m")
            # At 71 there are exactly 17 bits left. L state 0 needs
            # one of them, so M is short even at this last residue.
            yield cmd + "m", triple(v, cursor, (0, 63, 255), "m")
            yield cmd + "d", triple(v, cursor, (1, 1, 255), "d")
            if cursor == 71:
                yield cmd + "exact-m", triple(v, cursor, (1, 63, 255), "d")
