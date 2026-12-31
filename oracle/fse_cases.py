"""Construct packets from specified symbols. Do not use either decoder to encode them."""

from __future__ import annotations

import random
import re
import struct
import subprocess

from oracle.apple import HERE, LIB_LZFSE, LOCK, MANIFEST, build_cases, bvx2_block_to_bvx1, ref_encode
from oracle.cases import raw
from oracle.framing import EOS, inspect
from oracle.lzvn_cases import vn, END

SEED = 920763
VN = vn(3, b"\xe3abc" + END)
ZERO = bytes(8)
X = b"XXXX"
RATTLE = LOCK.split("\nrattle:\n", 1)[1].split("\nreference_lzfse:", 1)[0]
RATTLE_COMMIT = re.search(r"^  commit: ([0-9a-f]{40})$", RATTLE, re.M)[1]


def source_corpus():
    checkout = re.search(r"^  local_checkout: (.+)$", RATTLE, re.M)[1]
    root = HERE.parent / checkout
    if not root.is_dir():  # T3 checkout outside the shared tools directory
        root = LIB_LZFSE.parents[2] / checkout.removeprefix("../_toolchains/")
    src = LIB_LZFSE.parent.parent / "src"
    core = root / "library/core/src"
    for directory, revision in ((src, MANIFEST["source"]), (core, RATTLE_COMMIT)):
        if not directory.is_dir():
            raise ValueError("missing source corpus checkout for " + revision)
        if subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=directory
        ).decode().strip() != revision or subprocess.check_output(
            ["git", "status", "--porcelain"], cwd=directory
        ):
            raise ValueError("wrong or dirty source corpus checkout for " + revision)
    text = bytearray()
    for path in sorted(core.rglob("*.rt")):
        text.extend(path.read_bytes())
        if len(text) >= 1 << 20:
            break
    if len(text) < 1 << 20:
        raise ValueError("short source corpus")
    return b"".join(path.read_bytes() for path in sorted(src.glob("*.[ch]"))) + bytes(text[: 1 << 20])


def pack(weights):
    acc = cursor = 0
    for value in weights:
        for lo, hi, prefix, shift, width in (
            (0, 2, 0, 1, 2),
            (2, 4, 1, 2, 3),
            (4, 8, 3, 3, 5),
            (8, 24, 7, 4, 8),
            (24, 1048, 15, 4, 14),
        ):
            if lo <= value < hi:
                acc |= (prefix | ((value - lo) << shift)) << cursor
                cursor += width
                break
        else:
            raise ValueError(value)
    return acc.to_bytes((cursor + 7) // 8, "little")


def frame(
    v=2,
    *,
    size=4,
    nl=4,
    nm=1,
    l_symbol=4,
    m=0,
    d=1,
    ch=88,
    states=(0,) * 7,
    lit=b"",
    cmd=ZERO,
    lb=0,
    mb=0,
    groups=None,
    packed=None,
):
    weights = []
    for name, default, symbols, n in zip(
        "LMDX", (l_symbol, m, d, ch), (20, 20, 64, 256), (64, 64, 256, 1024)
    ):
        freq = (groups or {}).get(name, {default: n})
        weights.extend(freq.get(i, 0) for i in range(symbols))
    if v == 1:
        header = b"bvx1" + struct.pack(
            "<IIIIIIi4Hi3H360Hxx",
            size,
            len(lit) + len(cmd),
            nl,
            nm,
            len(lit),
            len(cmd),
            lb,
            *states[:4],
            mb,
            *states[4:],
            *weights,
        )
    else:
        if packed is None:
            packed = pack(weights)
        a = nl + (len(lit) << 20) + (nm << 40) + ((7 + lb) << 60)
        b = (len(cmd) << 40) + ((7 + mb) << 60) + sum(s << (10 * i) for i, s in enumerate(states[:4]))
        c = 32 + len(packed) + sum(s << (32 + 10 * i) for i, s in enumerate(states[4:]))
        header = b"bvx2" + struct.pack("<IQQQ", size, a, b, c) + packed
    return header + lit + cmd


def replace_block(v, state):
    # M states 8 -> 16 -> 32. D of 96 yields 1,2,0 while 80 yields 1,1,0.
    return frame(
        v,
        size=6,
        nm=3,
        lit=b"\0",
        lb=-4,
        cmd=bytes(9 if state == 96 else 10),
        mb=0 if state == 96 else -7,
        states=(0, 512, 0, 512, 0, 8, state),
        groups={"L": {1: 64}, "M": {0: 32, 3: 32}, "D": {0: 64, 1: 64, 2: 128}, "X": {88: 512, 89: 512}},
    )


def dense(n):
    return raw(b"A") + frame(size=0, nl=40000, nm=10000, l_symbol=0) * n + EOS


def anchors():
    for v in (1, 2):
        # Two 10-bit transitions at c=19. Only the first can complete.
        a = frame(v, groups={"X": {88: 1, 89: 1023}}, lit=bytes(3), lb=-5)
        yield f"literal.v{v}", a, "literal_bits", len(a) - 11 + 1
        for which, m, d in (("m", 19, 1), ("d", 16, 63)):
            # At c=73 the anchor is S+9. After L's two bits it is S+8.
            b = frame(v, l_symbol=16, m=m, d=d, cmd=bytes(10), mb=-7)
            yield f"{which}.v{v}", b, which + "_bits", len(b) - 1
    for width, value in ((3, 2), (5, 4), (8, 8), (14, 24)):
        # 359 preceding weights use 718+k bits. End exactly one bit short.
        k = (3 - width) % 8
        codes = pack([2] * k + [0] * (359 - k) + [value])[:-1]
        yield f"short.{width}", frame(packed=codes), "short_weight", 32 + (718 + k) // 8
    weights = [0] * 360
    weights[4], weights[5], weights[20], weights[41], weights[192] = 62, 2, 64, 256, 1024
    yield "excess", frame(packed=pack(weights) + b"\0", cmd=bytes(9), mb=-7), "extra_weights", 129


def samples():
    # Return name, complete stream, hand expectation, source size for Apple probes.
    # An expectation is exact bytes, a reason, or a (reason, absolute position) pair.
    yield "constant", frame() + EOS, X, 1024
    yield (
        "batches",
        (frame() + raw(b"AB") + replace_block(1, 96) + VN + frame(ch=90, size=5) + EOS),
        "raw_count",
        1024,
    )
    yield (
        "batches-ok",
        frame() + raw(b"AB") + replace_block(1, 96) + VN + frame(ch=90) + EOS,
        b"XXXXABXYXYXYabcZZZZ",
        1024,
    )
    for v in (1, 2):

        def example(label, expected, **kw):
            return f"{label}.v{v}", frame(v, **kw) + EOS, expected, 1024

        h = 772 if v == 1 else 128
        if v == 1:
            yield example("constant", X)
        yield example("L1", "literal_group", nl=1, l_symbol=1, m=3)
        yield example("L0", "literal_overdraw", nl=0)
        yield example("unused4", X, nl=8)
        yield example("unused3", X, l_symbol=1, m=3)
        yield example("extra-bits", X, lit=b"\xfe", cmd=ZERO + b"\x81")
        yield example("states", X, states=(1, 2, 3, 4, 5, 6, 7))
        yield example("states-max", X, states=(1023, 1023, 1023, 1023, 63, 63, 255))
        yield example("prefix", X, cmd=b"JUNKTEST")
        for width in (6, 7):
            yield example("short" + str(width), "command_prefix", cmd=bytes(width))
        yield example("prefix-pull", "l_bits", l_symbol=16, nl=16, size=16)
        yield example("command-one-bit-short", "l_bits", l_symbol=16, nl=16, size=16, cmd=bytes(9), mb=-7)
        yield example("command-exhausted", "l_bits", l_symbol=19, nl=540, nm=9, size=540)
        split = {"X": {88: 512, 89: 512}}
        yield example("lit-one-bit-short", "literal_bits", groups=split, lb=-5, lit=b"\0")
        yield example("lit-four-bits", X, groups=split, lb=-4, lit=b"\0")
        yield example("lit-empty-read", "literal_bits", groups=split)
        yield example(
            "M0-reuse",
            X * 2,
            groups={"D": {0: 128, 1: 128}},
            nm=2,
            nl=8,
            size=8,
            states=(0, 0, 0, 0, 0, 0, 128),
            cmd=bytes(9),
            mb=-6,
        )
        yield example("M0-unset", "unset_distance", d=0)
        yield example("M0-bits", ("d_bits", h + 7), d=5)
        yield example("M0-far", ("far_distance", h + 8), d=5, cmd=bytes(9), mb=-7)
        yield f"empty.v{v}", raw(b"abc") + frame(v, nm=0, nl=0, size=0) + EOS, b"abc", 1024
        for offset in (-8, -7, -1) if v == 1 else (-7, -1):
            yield example(f"eight.{offset}", "command_cursor", mb=offset)
            yield example(f"nine.{offset}", X, mb=offset, cmd=bytes(9))
            yield (
                f"no-commands.{offset}.v{v}",
                raw(b"abc") + frame(v, nm=0, nl=0, size=0, mb=offset) + EOS,
                "command_cursor",
                1024,
            )
            yield example(f"no-literals.{offset}", "literal_cursor", lb=offset)
            yield example(f"one-literal-byte.{offset}", X, lb=offset, lit=b"\0")
        yield example("high-literal", "literal_padding", lb=-1, lit=b"\x80")
        yield example("high-command", "command_padding", mb=-1, cmd=ZERO + b"\x80")
        for j in range(3):
            yield example(
                f"split.{j}",
                X,
                groups={"L": {4: 3, 5: 61}},
                states=(0, 0, 0, 0, j, 0, 0),
                cmd=bytes(9),
                mb=-3 if j == 0 else -4,
            )
        for distance, symbol, extra, width in ((65536, 56, 4, 14), (262139, 63, 32767, 15)):
            block = frame(
                v,
                l_symbol=0,
                nl=0,
                m=3,
                size=3,
                d=symbol,
                mb=width - 16,
                cmd=ZERO + extra.to_bytes(2, "little"),
            )
            for short in (0, 1):
                history = b"abc" + b"Q" * (distance - 3 - short)
                expected = "far_distance" if short else history + b"abc"
                yield f"past.{distance}.{short}.v{v}", raw(history) + block + EOS, expected, distance + 3
        for i in range(0 if v == 1 else 4, 7):
            states = [0] * 7
            states[i] = (1024, 1024, 1024, 1024, 64, 64, 256)[i]
            yield example(
                f"state.{i}",
                ("literal_state", "l_state", "m_state", "d_state")[max(0, i - 3)],
                states=states,
            )
        for key, symbol, n, reason in zip(
            "LMDX", (4, 0, 1, 88), (64, 64, 256, 1024), ("l_sum", "m_sum", "d_sum", "literal_sum")
        ):
            for delta in (-1, 1):
                yield example(f"sum.{key}.{delta}", reason, groups={key: {symbol: n + delta}})
        for state, answer in ((96, b"XYXYXY"), (80, b"XYXXXX")):
            first = replace_block(v, state)
            yield f"replace.{state}.v{v}", first + EOS, answer, 128
            for middle, plain in ((b"", b""), (raw(b"AB"), b"AB")):
                for second in (0, 176 - state):
                    data = first + middle + replace_block(3 - v, second) + EOS
                    expected = (
                        "unset_distance"
                        if not second
                        else answer + plain + (b"XYXYXY" if second == 96 else b"XYXXXX")
                    )
                    yield f"paired.{v}.{state}.{len(plain)}.{second}", data, expected, 128

    for label, data, why, position in anchors():
        for shift, prefix in (("", b""), (".shift", raw(b""))):
            yield "anchor." + label + shift, prefix + data + EOS, (why, position + len(prefix)), 32768
    omitted = frame(packed=b"")
    yield "omit-first", omitted + EOS, ("missing_weights", 32), 1024
    yield "omit-later", frame() + omitted + EOS, ("missing_weights", 168), 1024
    for key, token in zip("LMDX", ("l", "m", "d", "literal")):
        yield "zero-" + key, frame() + frame(groups={key: {}}) + EOS, token + "_sum", 1024
    for gap, spacer in (("direct", b""), ("raw", raw(b"abc")), ("lzvn", VN)):
        if spacer:
            yield "no-prior." + gap, spacer + omitted + EOS, "missing_weights", 64
        for v in (1, 2):
            for ch in (88, 89):
                yield (
                    f"inherit.{gap}.{v}.{ch}",
                    frame(v, ch=ch) + spacer + omitted * 2 + EOS,
                    "missing_weights",
                    64,
                )
            previous = frame(v) + spacer
            yield (
                f"overwrite.{gap}.{v}",
                previous + frame(3 - v, ch=89) + omitted + EOS,
                "missing_weights",
                64,
            )
            yield f"reset.{gap}.{v}", previous + frame(3 - v, d=0) + EOS, "unset_distance", 64
    for n in (1, 2, 64):
        yield f"dense.{n}", dense(n), b"A", 1
    kinds = {"raw": (raw(b"abc"), b"abc"), "vn": (VN, b"abc"), "v1": (frame(1), X), "v2": (frame(), X)}
    for a, (x, u) in kinds.items():
        for b, (y, v) in kinds.items():
            yield f"pair.{a}.{b}", x + y + EOS, u + v, 16


def conflicts():
    """Two defects and a repair exposing the second. Entries are complete streams."""

    def pair(name, first, second, before, fix, v=1, budget=1 << 28):
        return name, first, second, frame(v, **before) + EOS, frame(v, **(before | fix)) + EOS, budget

    yield "frame", "short_lmd", "limit", frame()[:-1], frame() + EOS, 0
    yield "budget", "limit", "literal_count", frame(nl=40001) + EOS, frame(nl=40001, size=3) + EOS, 3
    yield pair("maximum", "literal_count", "literal_group", dict(nl=40001), dict(nl=39999))
    yield pair("group", "literal_group", "command_count", dict(nl=1, nm=10001), dict(nl=4))
    limits = (1024, 1024, 1024, 1024, 64, 64, 256)
    reasons = ["literal_state"] * 4 + ["l_state", "m_state", "d_state"]
    yield pair("commands", "command_count", "literal_state", dict(nm=10001, states=limits), dict(nm=1))
    for i in range(6):
        both = [0] * 7
        both[i : i + 2] = limits[i : i + 2]
        yield pair(
            f"states.{i}",
            reasons[i],
            reasons[i + 1],
            dict(states=both),
            dict(states=[0] * (i + 1) + both[i + 1 :]),
        )
    yield pair(
        "absent",
        "d_state",
        "missing_weights",
        dict(states=[0] * 6 + [256], packed=b""),
        dict(states=[0] * 7),
        2,
    )
    for name, packed, reason in (
        ("none", b"", "missing_weights"),
        ("one", b"\0", "short_weight"),
        ("last", bytes(89), "short_weight"),
        ("extra", bytes(91), "extra_weights"),
    ):
        yield pair("syntax." + name, reason, "l_sum", dict(packed=packed), dict(packed=bytes(90)), 2)
    for a, b, c, d in (
        ("L", "M", "l_sum", "m_sum"),
        ("M", "D", "m_sum", "d_sum"),
        ("D", "X", "d_sum", "literal_sum"),
    ):
        yield pair(a + b, c, d, dict(groups={a: {}, b: {}}), dict(groups={b: {}}))
    yield pair("X-offset", "literal_sum", "literal_offset", dict(groups={"X": {}}, lb=1), dict(groups={}))
    yield pair("lit-range", "literal_offset", "literal_cursor", dict(lb=-9), dict(lb=-1))
    yield pair("lit-cursor", "literal_cursor", "command_prefix", dict(lb=-1, cmd=bytes(7)), dict(lb=0))
    split = {"X": {88: 512, 89: 512}}
    yield pair(
        "lit-pad",
        "literal_padding",
        "literal_bits",
        dict(lit=b"\x80", lb=-7, groups=split),
        dict(lit=b"\0"),
    )
    yield pair(
        "lit-short",
        "literal_bits",
        "command_prefix",
        dict(lit=b"\0", lb=-5, groups=split, cmd=bytes(7)),
        dict(lb=-4),
    )
    yield pair("prefix", "command_prefix", "command_offset", dict(mb=1, cmd=bytes(7)), dict(cmd=ZERO))
    yield pair("cmd-range", "command_offset", "command_cursor", dict(mb=-9), dict(mb=-1))
    yield pair(
        "cmd-start",
        "command_cursor",
        "command_padding",
        dict(mb=-1, cmd=bytes(7) + b"\x80"),
        dict(cmd=ZERO + b"\x80"),
    )
    yield pair(
        "cmd-padding",
        "command_padding",
        "l_bits",
        dict(mb=-7, cmd=ZERO + b"\x80", l_symbol=16),
        dict(cmd=bytes(9)),
    )
    ls, ms, ds = {0: 32, 1: 32}, {0: 32, 1: 32}, {0: 128, 1: 128}
    yield pair("lm-read", "l_bits", "m_bits", dict(groups={"L": ls, "M": ms}), dict(groups={"M": ms}))
    yield pair("md-read", "m_bits", "d_bits", dict(groups={"M": ms, "D": ds}), dict(groups={"D": ds}))
    yield pair("d-read", "d_bits", "literal_overdraw", dict(nl=0, groups={"D": ds}), dict(groups={}))
    yield pair("lit-left", "literal_overdraw", "literal_overrun", dict(nl=0, size=3), dict(nl=4))
    yield pair(
        "raw-left", "literal_overrun", "match_overrun", dict(l_symbol=1, m=1, size=0), dict(size=1)
    )
    for d, reason in ((0, "unset_distance"), (2, "far_distance")):
        yield pair(
            f"match-{d}", "match_overrun", reason, dict(l_symbol=1, m=1, size=1, d=d), dict(size=2)
        )
    yield pair("last-unset", "unset_distance", "raw_count", dict(d=0, size=5), dict(d=1))
    yield pair(
        "last-far", "far_distance", "raw_count", dict(d=4, size=5, cmd=ZERO + b"\1", mb=-7), dict(d=1)
    )
    # The second triple needs four more literals when no unused symbols remain.
    yield pair(
        "second",
        "literal_overdraw",
        "literal_overrun",
        dict(size=5, nl=4, nm=2, groups={"D": ds}, states=(0, 0, 0, 0, 0, 0, 128), cmd=bytes(9), mb=-6),
        dict(nl=8),
    )
    for v in (1, 2):
        for suffix, reason in (
            (b"bad!" + EOS, "bad_tag"),
            (b"", "missing_eos"),
            (raw(b"abc") + EOS, "limit"),
        ):
            yield (
                f"next.{v}.{reason}",
                "raw_count",
                reason,
                frame(v, size=5) + suffix,
                frame(v) + suffix,
                5,
            )


def generated(lib):
    """Deterministic development cases. Only the model can label edited streams."""
    # Every original Phase 3 divergence from COMPATIBILITY.md has a named live case.
    text = {n: data for n, _, data in build_cases(lib)}
    v1 = text["lzfse_large_text_as_bvx1"]
    for v, data in ((1, v1), (2, text["lzfse_large_text"])):
        yield f"v{v}.raw", data[:4] + struct.pack("<I", 1) + data[8:], "literal_overrun", 61500
    if v1[324:326] != bytes([43, 0]):
        raise ValueError("the ledger's undersum witness changed")
    yield "fse.undersum", v1[:324] + bytes([42, 0]) + v1[326:], "literal_sum", 61500

    # The last byte of the packed weights can have one to seven unused bits.
    for remaining in (1, 7):
        added = 8 - remaining
        counts = {4: 64 - 2 * added, **{5 + i: 2 for i in range(added)}}
        packet = bytearray(frame(groups={"L": counts}, cmd=bytes(9), mb=-7))
        packet[-10] |= (255 << added) & 255
        yield f"unused-weight.{remaining}", bytes(packet) + EOS, b"XXXX", 1024

    raw_source = source_corpus()
    code = ref_encode(lib, raw_source)
    code_blocks = [f for f in inspect(code)[0] if f.tag == "bvx2"]
    if len(code_blocks) < 3 or sum(f.fields[3] for f in code_blocks) < 10000:
        raise ValueError(f"source corpus too small: {len(code_blocks)} FSE blocks")
    yield "apple.source", code, raw_source, len(raw_source)

    rng = random.Random(SEED)
    alphabet = b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    source = bytes(rng.choices(alphabet, k=400000))
    encoded = ref_encode(lib, source)
    frames, error = inspect(encoded)
    blocks = [f for f in frames if f.tag == "bvx2"]
    if error or len(blocks) < 3 or sum(f.fields[3] for f in blocks) < 50000:
        raise ValueError("large Apple stream lost FSE coverage")
    yield "apple.varied", encoded, source, len(source)
    converted = b"".join(
        bvx2_block_to_bvx1(encoded[f.start : f.end] + EOS)[:-4]
        if f.tag == "bvx2"
        else encoded[f.start : f.end]
        for f in frames
    )
    yield "apple.varied.v1", converted, source, len(source)

    # A real Apple block plus a v1 conversion. Sweep the small block's payload bits
    # individually and sample every section of both headers, including packed weights.
    stream = ref_encode(lib, b"a" * 5000)
    for v, data in enumerate((bvx2_block_to_bvx1(stream), stream), 1):
        f = inspect(data)[0][0]
        for bit in range(f.header * 8, f.end * 8):
            changed = bytearray(data)
            changed[bit // 8] ^= 1 << (bit % 8)
            yield f"flip.{v}.{bit}", bytes(changed), None, 32768
        for byte in sorted(rng.sample(range(8, f.header), 32)):
            bit = rng.randrange(8)
            changed = bytearray(data)
            changed[byte] ^= 1 << bit
            yield f"header.{v}.{byte}.{bit}", bytes(changed), None, 32768
        for pos in range(f.header, f.end):
            yield f"cut-body.{v}.{pos}", data[:pos], "short_lmd", 5000
        # Splice within a declared body and between independently framed streams.
        other = ref_encode(lib, b"ab" * 4000)
        yield f"splice.{v}", data[: f.header] + other[-18:], None, 32768
        yield f"joined.{v}", data[:-4] + other, b"a" * 5000 + b"ab" * 4000, 13000
