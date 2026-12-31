"""LZVN constructions. Derive the intended bytes before running either decoder."""
import random
import struct

from oracle.cases import Case, bad, good, raw
from oracle.framing import EOS, LIMIT

END = b"\x06" + bytes(7)
AB = b"\x98\x02ab"
FIRST = b"ab" * 4


def vn(size, body):
    return struct.pack("<4sII", b"bvxn", size, len(body)) + body


def wrapped(n, code):
    return vn(n, code + END) + EOS


def examples():
    yield good("vn.sticky", wrapped(13, AB + b"\xe1!\x0e\xf4"), FIRST + b"!b!b!",
               ops="O 0 12 16 152 2 6 set 2 0 8\nO 0 16 18 225 1 0 keep 2 8 9\n"
                   "O 0 18 19 14 0 0 keep 2 9 9\nO 0 19 20 244 0 4 reuse 2 9 13\n"
                   "O 0 20 28 6 0 0 end 2 13 13\n")
    yield good("vn.shift.sticky", raw(b"AB")+wrapped(13, AB+b"\xe1!\x0e\xf4"), b"AB"+FIRST+b"!b!b!",
               ops="O 10 22 26 152 2 6 set 2 2 10\nO 10 26 28 225 1 0 keep 2 10 11\n"
                   "O 10 28 29 14 0 0 keep 2 11 11\nO 10 29 30 244 0 4 reuse 2 11 15\n"
                   "O 10 30 38 6 0 0 end 2 15 15\n")
    yield good("vn.history", raw(b"ab")+wrapped(6, b"\x18\x02"), FIRST,
               "F bvx- 0 8 10 2\nF bvxn 10 22 32 6\nF bvx$ 32 36 36 0",
               ops="O 10 22 24 24 0 6 set 2 2 8\nO 10 24 32 6 0 0 end 2 8 8\n")
    yield good("vn.hello", raw(b"hello")+EOS, b"hello", ops="")
    yield good("vn.nops", wrapped(1, b"\x0e\x16"*32768+b"\xe1Z"), b"Z")
    yield good("vn.end-data", vn(1, b"\xe1X\x06bvx$abc")+EOS, b"X")
    yield good("vn.previous", wrapped(12, AB+b"\x46Z"), FIRST+b"ZbZb")
    yield good("vn.two", vn(8, AB+END)+wrapped(6, b"\x18\x08"), FIRST+b"ababab")
    yield good("vn.mixed", raw(b"ab")+vn(6, b"\x18\x02"+END)+raw(b"CD")
               +wrapped(6, b"\x18\x0a"), FIRST+b"CDababab",
               ops="O 10 22 24 24 0 6 set 2 2 8\nO 10 24 32 6 0 0 end 2 8 8\n"
                   "O 42 54 56 24 0 6 set 10 10 16\nO 42 56 64 6 0 0 end 10 16 16\n")
    yield good("vn.equal", raw(b"xyz")+wrapped(3, b"\x00\x03"), b"xyzxyz")
    yield good("vn.after", wrapped(4, b"\x40\x01A"), b"AAAA")
    yield good("vn.prefixed2", raw(b"AB")+wrapped(4, b"\x40\x02A"), b"ABABAB")
    yield good("vn.prefixed3", raw(b"AB")+wrapped(4, b"\x40\x03A"), b"ABAABA")
    yield good("vn.long-sticky", wrapped(40, AB+b"\xe0\0abcdefghijklmnop\x16\xf0\0"),
               FIRST+b"abcdefghijklmnop"+b"op"*8)

    # Set D=2, replace it with D=3, then use each form of reuse. The last
    # three bytes after replacement are "bab", distinct from the old "ab".
    for form, code in [("small", "00 03"), ("medium", "a0 0c 00"), ("large", "07 03 00")]:
        for reuse, tail, extra in [
            ("short", "f4", b"babb"),
            ("long", "f0 00", b"bab"*5+b"b"),
            ("previous", "46 21", b"!ab!"),
        ]:
            expected = FIRST + b"bab" + extra
            packet = wrapped(len(expected), AB + bytes.fromhex(code) + bytes.fromhex(tail))
            yield good(f"vn.replace.{form}.{reuse}", packet, expected)

    history = random.Random(6719).randbytes(70000)
    for name, op, d, m, data in [
        ("small-max", bytes.fromhex("05 ff"), 1535, 3, b""),
        ("medium34", bytes.fromhex("bf f3 ea"), 0x3abc, 34, b"ABC"),
        ("medium-max", bytes.fromhex("a0 fc ff"), 16383, 3, b""),
        ("large-wide", bytes.fromhex("07 02 01"), 258, 3, b""),
        ("large-max", bytes.fromhex("07 ff ff"), 65535, 3, b""),
    ]:
        prefix = history + data
        yield good("distance."+name, raw(history)+wrapped(len(data)+m, op+data),
                   prefix+prefix[-d:][:m])

    for name, code in [("medium", "a0 0b 00"), ("large", "1f 02 00")]:
        yield good(f"vn.overlap.{name}", raw(b"ab")+wrapped(6, bytes.fromhex(code)), FIRST)

    for n in (16, 271):
        data = bytes(i % 251 for i in range(n))
        yield good(f"vn.literal.{n}", wrapped(n, bytes([224, n-16])+data), data)
        yield good(f"vn.match.{n}", wrapped(8+n, AB+bytes([240, n-16])),
                   FIRST+(b"ab"*136)[:n])

    # Small invalid bodies distinguish budget admission from rejection
    # without allocating a quarter GiB on either successful admission.
    for name, n in [("at", LIMIT), ("over", LIMIT+1)]:
        yield bad("vn.default."+name, vn(n, b"\x70"+bytes(7))+EOS, "undefined", 12)
    for name, size, code, reason, pos in [
        ("literal-first", 1, "80 00 41 42", "literal_overrun", 12),
        ("literal-far", 1, "80 05 41 42", "literal_overrun", 12),
        ("match-far", 2, "00 05", "match_overrun", 12),
        ("match-nine", 2, "00 09", "match_overrun", 12),
        ("match-first", 2, "00 00", "match_overrun", 12),
        ("reuse-first", 2, "f4", "match_overrun", 12),
        ("zero", 3, "00 00", "zero_distance", 12),
        ("zero-large", 3, "07 00 00", "zero_distance", 12),
        ("zero-medium", 3, "a0 00 00", "zero_distance", 12),
        ("far", 4, "40 02 41", "far_distance", 12),
        ("overrun", 4, "98 02 61 62", "match_overrun", 12),
        ("wrong-count", 2, "e1 41", "raw_count", 14),
        ("oversized", 1, "e2 41 42", "literal_overrun", 12),
        ("after-nop", 1, "16 70", "undefined", 13),
    ]:
        yield bad("err."+name, wrapped(size, bytes.fromhex(code)), reason, pos)
    yield bad("err.prefixed4", raw(b"AB")+wrapped(4, b"\x40\x04A"), "far_distance", 22, 2)
    for name, n, data, reason, pos in [
        ("early", 2, b"\xe1A"+END+b"\x00", "early_end", 14),
        ("missing-far", 4, b"\x0e"*5 + b"\x40\x09A", "missing_end", 17),
        ("missing", 1, b"\xe7ABCDEFG", "missing_end", 12),
        ("literal", 1, b"\xefABCDEFG", "short_literal", 12),
        ("nop", 1, b"\x0e"*8, "missing_end", 19),
    ]:
        yield bad("err."+name, vn(n, data)+EOS, reason, pos)
    yield bad("err.shift.end", raw(b"AB")+vn(3, b"\xe3abc"+END[:4])+EOS, "short_end", 26, 5)
    yield bad("err.no-header", vn(8, AB+END)+b"bvx", "short_tag", 24, 8)
    for width in range(1, 8):
        lead = b"\xe3abc" if width == 4 else b"\x16"*7
        yield bad(f"err.end.{width}", vn(3, lead+END[:width])+EOS, "short_end", 12+len(lead))
    for n in (4, 5):
        yield Case(f"err.end.4.short{n}", vn(n, b"\xe3abc"+END[:4])+EOS, "malformed",
                   error=("short_end", 16), ops="O 0 12 16 227 3 0 keep 0 0 3\n")
    for code in ("80", "00", "07", "07 01", "a0", "a0 01", "e0", "f0"):
        body = b"\x0e"*7 + bytes.fromhex(code)
        yield bad("err.cut."+code.replace(" ", ""), vn(1, body)+EOS, "short_operand", 19)
    # Complete operands, cut literals, full following outer tag. No borrowing.
    for name, code in [("s", "c0 01"), ("d", "c7 01 00"), ("i", "b8 04 00"),
                       ("p", "c6"), ("short", "e3"), ("long", "e0 00")]:
        for count in range(3 if name != "long" else 16):
            body = b"\x16"*7 + bytes.fromhex(code) + b"X"*count
            yield bad(f"err.cut-literal.{name}.{count}", vn(32, body)+EOS, "short_literal", 19)

    # An explicit zero must never mean reuse, even after a valid distance.
    for name, code in [("small", "00 00"), ("medium", "a0 00 00"), ("large", "07 00 00")]:
        yield bad("err.remembered."+name, wrapped(11, AB+bytes.fromhex(code)), "zero_distance", 16, 8)

    # Earlier raw output must not contribute to the current frame's raw count.
    for n, code, reason in [(1, "80 00 41 42", "literal_overrun"), (2, "00 02", "match_overrun")]:
        yield bad("err.history."+reason, raw(b"AB")+wrapped(n,bytes.fromhex(code)), reason, 22, 2)

    # Each body error occurs in a later block and after a successful opcode.
    # short_end is already covered by err.shift.end above.
    for reason, n, code, rel in [
        ("undefined", 1, b"\x0e\x70"+END, 1),
        ("short_operand", 1, b"\x0e"*7+b"\x80", 7),
        ("short_literal", 1, b"\x0e\xefABCDEF", 1),
        ("missing_end", 1, b"\x0e"*8, 7),
        ("literal_overrun", 1, b"\x0e\x80\x00AB"+END, 1),
        ("match_overrun", 2, b"\x0e\x00\x02"+END, 1),
        ("zero_distance", 3, b"\x0e\x00\x00"+END, 1),
        ("far_distance", 3, b"\x0e\x00\x03"+END, 1),
        ("unset_distance", 4, b"\x0e\x46Z"+END, 1),
        ("raw_count", 2, b"\xe1A"+END, 2),
        ("early_end", 2, b"\xe1A"+END+b"\0", 2),
    ]:
        yield bad("err.shift."+reason, raw(b"AB")+vn(n,code)+EOS, reason, 22+rel, 2)

    # Include every match reuse family with unset D, even when history exists.
    for family, match, m in [("short", b"\xf4", 4), ("long", b"\xf0\x00", 16),
                              ("previous", b"\x46Z", 4)]:
        yield bad("lzvn.unset."+family, raw(b"ab")+wrapped(m, match), "unset_distance", 22, 2)
        yield bad("lzvn.unset.literal."+family, wrapped(16+m, b"\xe0\0abcdefghijklmnop"+match),
                  "unset_distance", 30, 16)
        yield bad("lzvn.unset.reset."+family, vn(8, AB+END)+wrapped(m, match),
                  "unset_distance", 36, 8)
    for suffix, text in [("", b"DEF"), (".xy", b"XYF")]:
        yield Case("lzvn.unset.spill"+suffix, wrapped(10, b"\xe3ABC\xf4\xe3"+text), "malformed",
                   error=("unset_distance", 16), ops="O 0 12 16 227 3 0 keep 0 0 3\n")
    yield bad("lzvn.unset.gap", vn(8, AB+END)+raw(b"CD")+wrapped(4, b"\xf4"), "unset_distance", 46, 10)
    yield bad("lzvn.unset.sticky", vn(13, AB+b"\xe1!\x0e\xf4"+END)+wrapped(4,b"\xf4"),
              "unset_distance", 40, 13)


def matrix():
    # Derive one stream per first byte independently of the dispatch table
    # in instructions.py. The anchor sets D=2, even for previous-D opcodes.
    history = random.Random(813).randbytes(1600)
    for op in range(256):
        key = f"op.{op:02x}"
        target = bytes([op])
        if (0x70 <= op < 0x80 or 0xd0 <= op < 0xe0
                or (op < 64 and op % 8 == 6 and op not in (6,14,22))):
            yield bad(key, vn(1, target+bytes(7))+EOS, "undefined", 12)
            continue
        n = match = 0
        d = 2
        if op >= 240:
            match = op-240 or 19
            if op == 240:
                target += b"\x03"
        elif op >= 224:
            n = op-224 or 20
            if op == 224:
                target += b"\x04"
        elif 160 <= op < 192:
            n, match, d = (op-160)//8, 5+4*(op%8), 1
            target += b"\x06\0"
        elif op not in (6, 14, 22):
            n, match = op//64, 3+(op//8)%8
            if op % 8 == 7:
                target += b"\x01\0"
                d = 1
            elif op % 8 != 6:
                target += b"\x01"
                d = 1+256*(op%8)
        literal = bytes(range(1, n+1))
        expected = bytearray(history+FIRST+literal)
        for _ in range(match):
            expected.append(expected[-d])
        body = AB+target+literal+(bytes(7) if op == 6 else END)
        yield good(key, raw(history)+vn(8+n+match, body)+EOS, bytes(expected))
