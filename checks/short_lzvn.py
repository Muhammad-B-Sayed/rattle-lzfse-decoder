"""Check the shared short-copy path at the boundary between LZVN opcodes."""

import json
import os
from pathlib import Path
import struct
import sys

from checks.wide_audit import identify

from oracle.phase4.protocol import Request, run


def stream(payload, size):
    payload += b"\x06" + bytes(7)
    return b"bvxn" + struct.pack("<II", size, len(payload)) + payload + b"bvx$"


def paired(binary, fill):
    # The first match starts after three bytes. Leave 31, 32 or 33 bytes
    # in the block there, with a dependent match before the long literal.
    for n in (22, 23, 24):
        text = b"abcdefghijklmnopqrstuvwxyz"[:n]
        suffix = b"\xe0" + bytes([n - 16]) + text
        size = 12 + n
        calls = (
            stream(b"\xc0\x03abc\xf6" + suffix, size),
            stream(b"\xe3abc\x00\x03\xf6" + suffix, size),
            stream(b"\xc0\x03abc\xf6\x70" + suffix, size),
            stream(b"\xc0\x03XYZ\xf6" + suffix, size),
        )
        for cap in (size, size + 16):
            query = Request(calls, cap, src=17, dst=63, fill=fill)
            expected = query.expected()
            if (expected[0].output != b"abc" * 4 + text
                    or expected[1].output != b"abc" * 4 + text
                    or expected[2].error != ("undefined", 18)
                    or expected[3].output != b"XYZ" * 4 + text):
                raise ValueError("unexpected paired match")
            run(binary, query, expected)


def longer(binary, fill):
    # An explicit distance of 33 writes three bytes. Reuse it for a
    # match of 33 or 34 bytes, then write a different literal tail.
    seed = bytes(range(64))
    other = seed[::-1]
    for n in (30, 31, 32):
        text = bytes(range(96, 96 + n))
        suffix = b"\xe0" + bytes([n - 16]) + text
        start = b"\xe0\x30" + seed + b"\x00\x21"
        size = 100 + n
        calls = (
            stream(start + b"\xf0\x11" + suffix, size),
            stream(start + b"\xf0\x12" + suffix, size + 1),
            stream(start + b"\xf0\x11\x70" + suffix, size),
            stream(b"\xe0\x30" + other + b"\x00\x21\xf0\x11" + suffix, size),
        )
        for cap in (size + 1, size + 17):
            query = Request(calls, cap, src=17, dst=63, fill=fill)
            expected = query.expected()
            if (expected[0].output != seed + seed[31:] + seed[31:34] + text
                    or expected[1].output != seed + seed[31:] + seed[31:35] + text
                    or expected[2].error != ("undefined", 82)
                    or expected[3].output != other + other[31:] + other[31:34] + text):
                raise ValueError("unexpected long match")
            run(binary, query, expected)


def main(actions=None):
    if os.environ.get("COORD_GATE_ACTIVE") != "1":
        raise ValueError("run through the rattle gate")
    # A three-byte literal precedes a three-byte match at distance three.
    # These tight blocks have room for only the smaller match snapshot.
    suffix = b"\xefabcdefghijklmno"
    valid = stream(b"\xe3abc\x00\x03" + suffix, 21)
    invalid = stream(b"\xe3abc\x70" + suffix, 21)
    # After the dirty failure, a different first literal changes the history.
    other = stream(b"\xe3XYZ\x00\x03" + suffix, 21)
    # Combined literal and match, followed by a dependent previous-distance
    # match. The six-byte extension must see the committed prefix only.
    dependent = stream(b"\xc0\x03abc\xf6" + suffix, 27)
    programs = json.loads(actions.read_bytes())["programs"] if actions else None
    for variant in ("scalar", "avx2", "avx512"):
        binary = (Path("bazel-bin/probe") / variant).resolve()
        if programs is not None:
            identify(binary, programs["//probe:" + variant]["binary"])
        for fill in (0x55, 0xaa):
            paired(binary, fill)
            longer(binary, fill)
            for cap in (21, 37):
                query = Request((valid, invalid, other), cap, src=17, dst=63, fill=fill)
                expected = query.expected()
                if (expected[0].output != b"abcabcabcdefghijklmno"
                        or expected[1].error != ("undefined", 16)
                        or expected[2].output != b"XYZXYZabcdefghijklmno"):
                    raise ValueError("unexpected reference result")
                run(binary, query, expected)
                follow = Request((dependent,), cap + 6, src=17, dst=63, fill=fill)
                answer = follow.expected()
                if answer[0].output != b"abc" * 4 + b"abcdefghijklmno":
                    raise ValueError("unexpected dependent match")
                run(binary, follow, answer)
        if programs is not None:
            identify(binary, programs["//probe:" + variant]["binary"])
        print(variant, "passed 112 LZVN calls with adjacent opcode bytes")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
