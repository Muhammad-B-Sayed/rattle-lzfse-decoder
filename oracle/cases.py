"""Phase 2 constructions and independent labels. Nothing here runs a candidate."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import json
from pathlib import Path
import random
import struct

from oracle.apple import MANIFEST, build_cases, bvx2_block_to_bvx1, digest, ref_encode
from oracle.framing import EOS, HEADERS, Error, inspect
from oracle.instructions import TABLE, BODY_ERRORS, evaluate


@dataclass(frozen=True)
class Case:
    name: str
    stream: bytes
    kind: str
    plain: bytes | None = None
    error: Error | None = None
    # Known size of the unedited example, never taken from the edited header.
    source_size: int = 0
    golden: str = ""
    ops: str | None = None


def raw(data):
    return b"bvx-" + struct.pack("<I", len(data)) + data


def word(blob, offset, value):
    return blob[:offset] + struct.pack("<I", value) + blob[offset + 4:]


def v1_counts(header, literals, commands):
    """A v1 header with consistent wide lengths and no payload."""
    return word(word(word(header[:772], 8, literals + commands), 20, literals), 24, commands)


def complete(shift, line, end):
    """Hand-calculated data line plus the exact prefix and outer end records."""
    prefix = "F bvx- 0 8 8 0\n" if shift else ""
    stop = end + shift
    return f"{prefix}{line}\nF bvx$ {stop} {stop+4} {stop+4} 0"


def good(name, stream, plain, golden="", *, ops=None):
    return Case(name, stream, "valid", plain, golden=golden, ops=ops)


def bad(name, stream, reason, offset=0, size=0):
    return Case(name, stream, "malformed", error=(reason, offset), source_size=size)


def synthetic():
    a = 524289 | (524291 << 20) | (524290 << 40)
    b = 513 | (514 << 10) | (515 << 20) | (516 << 30) | (524292 << 40) | (7 << 60)
    c = 32 | (517 << 32) | (518 << 42) | (519 << 52)
    v2 = struct.pack("<4sI3Q", b"bvx2", 3, a, b, c) + bytes(1048583) + EOS
    for shift, prefix in [(0, b""), (8, raw(b""))]:
        line = (f"F bvx2 {shift} {32+shift} {1048615+shift} 3 {32+shift} {32+shift} "
                f"{524323+shift} 524289 524290 -7 0 513 514 515 516 517 518 519")
        yield Case(f"high.v2.{shift}", prefix + v2, "framing-only",
                   golden=complete(shift, line, 1048615))
        for i, (lo, mo) in enumerate([(-8, 0), (1, -(2**31))]):
            v1 = struct.pack("<4s6Ii4Hi3H", b"bvx1", 3, 0, 2147483649, 2147483650, 0,
                             0, lo, 32769, 32770, 32771, 32772, mo, 32773, 32774, 32775)
            line = (f"F bvx1 {shift} {772+shift} {772+shift} 3 {50+shift} "
                    f"{770+shift} {772+shift} 2147483649 2147483650 {lo} {mo} "
                    "32769 32770 32771 32772 32773 32774 32775")
            yield Case(f"high.v1.{i}.{shift}", prefix + v1 + bytes(722) + EOS,
                       "framing-only", golden=complete(shift, line, 772))


def mutations(seed, count, v2):
    # Raw data and tags, truncated ends, then a bad v2 extent after a raw prefix.
    rng = random.Random(seed)
    for i in range(count):
        plain = rng.randbytes(17 + i)
        stream = raw(plain) + EOS
        name = f"seed.{i}"
        if i >= 24:
            header = word(v2[:32], 24, rng.randrange(1024, 65536))
            yield bad(name, raw(plain) + header, "short_header", len(plain)+8, len(plain)+61500)
        elif i % 3 == 0:
            pos = rng.randrange(len(plain))
            new = plain[:pos] + bytes([plain[pos] ^ 1]) + plain[pos + 1:]
            yield good(name, raw(new) + EOS, new)
        elif i % 3 == 1:
            yield bad(name, bytes([stream[0] ^ 128]) + stream[1:], "bad_tag", size=len(plain))
        else:
            removed = rng.randint(1, 4)
            yield bad(name, stream[:-removed], "missing_eos" if removed == 4 else "short_tag",
                      len(stream) - 4, len(plain))


def builtins(lib):
    from oracle.lzvn_cases import AB, END, FIRST, examples, matrix, vn as lzvn_block, wrapped

    yield good("end", EOS, b"")
    yield good("one", raw(b"A") + EOS, b"A")
    yield good("vn.overlap", wrapped(8, AB), FIRST)
    yield good("raw64k", raw(bytes(range(256)) * 256) + EOS, bytes(range(256)) * 256)
    megabyte = bytes(range(256)) * 4096
    yield good("raw1m", raw(megabyte) + EOS, megabyte)
    parts = [b"", b"bvx$", b"\0bvxn", b"hello\n", b"", b"bvx1bvx2"]
    yield good("adjacent", b"".join(map(raw, parts)) + EOS, b"".join(parts),
               "F bvx- 0 8 8 0\nF bvx- 8 16 20 4\nF bvx- 20 28 33 5\n"
               "F bvx- 33 41 47 6\nF bvx- 47 55 55 0\nF bvx- 55 63 71 8\nF bvx$ 71 75 75 0")
    real = {name: (plain, data) for name, plain, data in build_cases(lib)}
    text = b"ABCDE12345_repeat_block_for_fse_tables!\n" * 1500
    real["newlines"] = text, ref_encode(lib, text)
    plain, v2 = real["lzfse_large_text"]
    _, v1 = real["lzfse_large_text_as_bvx1"]
    medium, vn = real["lzvn_medium"]
    fixed = {
        "lzfse_large_text": (
            "F bvx2 0 158 237 61500 32 158 186 48 28 -5 -6 166 181 203 224 63 23 252\n"
            "F bvx$ 237 241 241 0"
        ),
        "lzfse_large_text_as_bvx1": (
            "F bvx1 0 772 851 61500 50 770 800 48 28 -5 -6 166 181 203 224 63 23 252\n"
            "F bvx$ 851 855 855 0"
        ),
    }
    for name, (payload, data) in real.items():
        yield good(name, data, payload, fixed.get(name, ""))
    wide = plain[:41] * 2000
    wide_v2 = ref_encode(lib, wide)
    yield good("wide.v2", wide_v2, wide,
               "F bvx2 0 157 244 82000 32 157 182 44 36 0 -6 179 195 219 243 62 15 249\n"
               "F bvx$ 244 248 248 0")
    yield good("wide.v1", bvx2_block_to_bvx1(wide_v2), wide,
               "F bvx1 0 772 859 82000 50 770 797 44 36 0 -6 179 195 219 243 62 15 249\n"
               "F bvx$ 859 863 863 0")
    for tag, data, expected in [("bvxn", vn, medium), ("bvx1", v1, plain), ("bvx2", v2, plain)]:
        yield good("sentinel." + tag, data[:-4] + raw(b"SENT") + EOS, expected + b"SENT")
        yield good("prefix." + tag, raw(b"AB") + data, b"AB" + expected)
        yield bad("missing." + tag, data[:-4], "missing_eos", len(data)-4, len(expected))
    padded = bytearray(v2)
    padded[15] |= 128
    padded[23] |= 128
    padded[31] |= 192
    for name, data in [("v1", v1[:770] + b"\xde\xad" + v1[772:]), ("v2", bytes(padded))]:
        for prefix in (b"", raw(b"")):
            k = len(prefix)
            fixed = (f"F bvx1 {k} {772+k} {851+k} 61500 {50+k} {770+k} {800+k}"
                     if name == "v1" else
                     f"F bvx2 {k} {158+k} {237+k} 61500 {32+k} {158+k} {186+k}")
            line = fixed + " 48 28 -5 -6 166 181 203 224 63 23 252"
            yield good(f"padding.{name}.{k}", prefix + data, plain,
                       complete(k, line, 851 if name == "v1" else 237))
    yield from synthetic()
    yield from mutations(MANIFEST["seed"], MANIFEST["mutations"], v2)

    yield bad("empty-input", b"", "missing_eos")
    for i in range(1, 4):
        yield bad(f"tag.{i}", EOS[:i], "short_tag")
    yield bad("unknown", b"bvxz", "bad_tag")
    yield Case("prefix-error", raw(b"A") + b"bvxz", "malformed", error=("bad_tag", 9),
               source_size=1, golden="F bvx- 0 8 9 1")
    yield bad("no-end", raw(b"A"), "missing_eos", 9, 1)
    for name, suffix in [("extra", b"?"), ("twice", EOS), ("concat", raw(b"B") + EOS)]:
        yield bad("eos." + name, raw(b"A") + EOS + suffix, "trailing", 13, 1)

    for data, h, size in [(raw(b"abcde"), 8, 5), (vn, 12, len(medium)),
                          (v1, 772, len(plain)), (v2, 158, len(plain))]:
        tag = data[:4].decode()
        for i in range(4, h):
            yield bad(f"cut.{tag}.{i}", data[:i], "short_header", size=size)
        reason = "short_lmd" if tag in ("bvx1", "bvx2") else "short_payload"
        body = data if tag == "bvx-" else data[:-4]
        yield bad("short." + tag, body[:-1], reason, size=size)
        yield bad("shift-cut." + tag, raw(b"") + data[:h-1], "short_header", 8, size)
        yield bad("shift-short." + tag, raw(b"") + body[:-1], reason, 8, size)

    yield bad("raw-span", raw(b"abcde")[:9], "short_payload", size=5)
    yield bad("max-raw", word(raw(b""), 4, 0xffffffff), "short_payload")
    yield bad("consume-tag", raw(b"AB")[:9] + EOS, "short_tag", 10, 2)
    yield bad("v2.fixed", word(v2[:31], 24, 0), "short_header")
    yield bad("v2.minimum", word(v2[:32], 24, 31), "header_size")
    yield bad("v2.max", word(v2[:32], 24, 0xffffffff), "short_header")
    yield bad("v2.header16", word(v2[:32], 24, 65568) + EOS, "short_header")
    yield bad("v1.total", word(v1, 8, 80), "payload_total", size=len(plain))
    yield bad("v1.total-cut", word(v1[:772], 8, 80), "payload_total", size=len(plain))
    yield bad("v1.total-low", word(v1[:772], 8, 78), "payload_total", size=len(plain))
    yield Case("v1.literal-min", word(v1, 28, 1 << 31), "malformed", source_size=len(plain),
               golden="F bvx1 0 772 851 61500 50 770 800 48 28 -2147483648 -6 166 181 203 224 63 23 252\n"
                      "F bvx$ 851 855 855 0")
    overflow = word(word(word(v1[:772], 8, 0), 20, 1 << 31), 24, 1 << 31)
    yield bad("v1.sum", overflow, "payload_overflow")
    yield bad("v1.lit16", v1_counts(v1, 65536, 0) + EOS, "short_literals")
    yield bad("v1.lmd16", v1_counts(v1, 0, 65536) + EOS, "short_lmd")
    yield bad("v1.max-sum", v1_counts(v1, 0xffffffff, 0), "short_literals")
    yield bad("v1.unpadded", v1[:770] + v1[772:], "short_tag", 851, len(plain))
    for tag, data, h in [("v1", v1, 772), ("v2", v2, 158)]:
        yield bad(tag + ".lit", data[:h], "short_literals", size=len(plain))
        yield bad(tag + ".lmd", data[:h + 28], "short_lmd", size=len(plain))
    yield bad("vn.absent", struct.pack("<4sII", b"bvxn", 0, 8), "short_payload")
    yield bad("vn.max", word(vn[:12], 8, 0xffffffff), "short_payload")
    yield bad("vn.payload16", struct.pack("<4sIIQ", b"bvxn", 1, 65544, 6) + EOS, "short_payload")
    seven = struct.pack("<4sII", b"bvxn", 3, 7) + b"\x06" + bytes(6) + EOS
    yield bad("vn.seven", seven, "lzvn_size")
    # Use a cut header for the shifted total check. A complete bad-total
    # stream would require an additional Apple disagreement in the ledger.
    for name, data, reason in [
        ("v2.minimum", word(v2[:32], 24, 31), "header_size"),
        ("v1.total-cut", word(v1[:772], 8, 80), "payload_total"),
        ("v1.sum", overflow, "payload_overflow"),
        ("v1.lit", v1[:772], "short_literals"),
        ("vn.seven", seven, "lzvn_size"),
    ]:
        yield bad("shift." + name, raw(b"") + data, reason, 8, len(plain))
    # The body has undefined opcode 0x70. Inspection must still reach the outer EOS.
    yield Case("vn.undefined", struct.pack("<4sIIQ", b"bvxn", 0xffffffff, 8, 0x70) + EOS,
               "malformed", error=("undefined", 12), golden=complete(0, "F bvxn 0 12 20 4294967295", 20))
    for n in (0, 3):
        stream = struct.pack("<4sII", b"bvxn", n, 4) + b"\x06\0\0\0" + EOS
        yield bad(f"vn.small.{n}", stream, "empty_lzvn" if n == 0 else "lzvn_size")
    yield bad("vn.zero", raw(b"A") + struct.pack("<4sIIQ", b"bvxn", 0, 8, 6) + EOS,
              "empty_lzvn", 9, 1)

    yield from examples()
    yield from matrix()
    yield good("vn.then.fse", lzvn_block(8, AB+END)+v2, FIRST+plain,
               ops="O 0 12 16 152 2 6 set 2 0 8\nO 0 16 24 6 0 0 end 2 8 8\n")


def extra_cases(directory: Path, lib=None):
    # Held-out files are uncompressed source bytes. Process one at a time.
    count = 0
    for path in sorted(directory.iterdir()):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 8 << 20:
            raise ValueError("expected regular source files up to 8 MiB")
        data = path.read_bytes()
        count += 1
        yield good("extra." + digest(data), raw(data) + EOS, data)
        if lib is not None and 32 <= len(data) < 4096:
            encoded = ref_encode(lib, data)
            if encoded.startswith(b"bvxn"):
                yield good("apple." + digest(data), encoded, data)
    if not count:
        raise ValueError("empty extra corpus")


def inventory(cases):
    rows, seen, shapes, tags = {}, set(), {}, Counter()
    raw_sizes = set()
    prefixed, followed = set(), set()
    multi_block_raw = mixed_valid = 0
    defined, undefined, overlaps = set(), set(), set()
    longest_nops = 0
    distances, replacements = set(), set()
    shifted, zero_after_set, later_sizes = set(), set(), set()
    for c in cases:
        key = digest(c.stream)
        if c.name in rows or key in seen:
            raise ValueError(f"inventory duplicate: {c.name}")
        seen.add(key)
        frames, error = inspect(c.stream)
        decoded, ops, body_error = evaluate(c.stream, (1 << 64) - 1)
        op_lines = b"".join(op.line() for op in ops)
        if c.ops is not None and c.ops.encode() != op_lines:
            raise ValueError(f"inventory fixed instruction record: {c.name}")
        # A structurally invalid stream keeps its framing label even when
        # decoding encounters an unsupported FSE block before the bad suffix.
        if error is None and body_error and not body_error[0].startswith("unsupported_"):
            error = body_error
        invalid_fse = (c.name == "v1.literal-min"
                       and key == "9268a890254177043db006c49d5ea4ab37f70df262820302d986310713c6e0a8"
                       and c.stream[28:32] == b"\x00\x00\x00\x80")
        if error != c.error or (error is not None or invalid_fse) != (c.kind == "malformed"):
            raise ValueError(f"inventory label: {c.name} expected {c.error}, parsed {error}")
        if error and error[0] == "undefined":
            undefined.add(c.stream[error[1]])
        if error and error[0] in BODY_ERRORS:
            reason, pos = error
            failed = next((f for f in frames if f.tag == "bvxn" and f.header <= pos < f.end), None)
            if failed is None:
                raise ValueError(f"inventory body position: {c.name}")
            prior = ops[-1] if ops and ops[-1].block == failed.start else None
            has_history = any(f.raw and f.end <= failed.start for f in frames)
            if prior and prior.end == pos and has_history:
                shifted.add(reason)
            if prior and prior.distance and reason == "zero_distance":
                zero_after_set.add(TABLE[c.stream[pos]])
            if has_history and reason in ("literal_overrun", "match_overrun", "raw_count"):
                later_sizes.add((reason, pos == failed.header))
        if c.name.startswith("op."):
            op = int(c.name[3:], 16)
            if c.kind == "valid":
                if len(ops) < 2 or ops[1].opcode != op:
                    raise ValueError(f"inventory opcode: {c.name}")
                defined.add(op)
            elif error != ("undefined", 12) or c.stream[12] != op:
                raise ValueError(f"inventory undefined: {c.name}")
        records = b"".join(f.line() for f in frames)
        if c.golden and records != (c.golden + "\n").encode():
            raise ValueError(f"inventory fixed record: {c.name}")
        if c.kind == "valid":
            if c.plain is None or sum(f.raw for f in frames) != len(c.plain):
                raise ValueError(f"inventory output: {c.name}")
            if body_error is None and decoded != c.plain:
                raise ValueError(f"inventory decoded bytes: {c.name}")
            run = 0
            previous, changed_by = 0, None
            for op in ops:
                run = run + 1 if op.opcode in (14, 22) else 0
                longest_nops = max(longest_nops, run)
                if op.match > op.distance:
                    overlaps.add(TABLE[op.opcode])
                if op.source == "set":
                    distances.add(op.distance)
                    changed_by = TABLE[op.opcode] if previous and op.distance != previous else None
                elif op.source == "reuse" and changed_by:
                    replacements.add(changed_by + TABLE[op.opcode])
                elif op.source == "end":
                    changed_by = None
                previous = 0 if op.source == "end" else op.distance
            tags.update(f.tag for f in frames)
            raw_frames = [f.raw for f in frames if f.tag == "bvx-"]
            raw_sizes.update(raw_frames)
            if any(raw_frames) and len(raw_frames) < len(frames) - 1:
                mixed_valid += 1
                for left, right in zip(frames, frames[1:]):
                    if left.tag == "bvx-" and left.raw and right.tag in ("bvx1", "bvx2", "bvxn"):
                        prefixed.add(right.tag)
                    if right.tag == "bvx-" and right.raw and left.tag in ("bvx1", "bvx2", "bvxn"):
                        followed.add(left.tag)
            elif len(raw_frames) == len(frames) - 1 and any(a and b for a, b in zip(raw_frames, raw_frames[1:])):
                multi_block_raw += 1
        elif c.kind == "framing-only":
            shapes[c.name] = key
        elif c.kind != "malformed":
            raise ValueError(f"inventory category: {c.name}")
        rows[c.name] = [c.kind, key, c.error, c.source_size,
                        digest(c.plain) if c.plain is not None else None,
                        digest(records), c.golden, digest(op_lines), c.ops]
    if set(tags) != {k.decode() for k in HEADERS} or len(shapes) != 6:
        raise ValueError("inventory coverage: missing tag or wrong framing-only count")
    if 65536 not in raw_sizes or max(raw_sizes) < 1 << 20:
        raise ValueError("inventory coverage: missing raw size boundary")
    if not multi_block_raw or not mixed_valid or not prefixed == followed == {"bvx1", "bvx2", "bvxn"}:
        raise ValueError("inventory coverage: missing adjacent raw or mixed valid stream")
    if (shifted != BODY_ERRORS or zero_after_set != set("sid")
            or not {("literal_overrun", True), ("match_overrun", True), ("raw_count", False)} <= later_sizes):
        raise ValueError("inventory missing body error state")
    if (len(defined) != 219 or len(undefined) != 37 or defined | undefined != set(range(256))
            or len([k for k in rows if k.startswith("op.")]) != 256
            or replacements != {a + b for a in "sid" for b in "pmM"}
            or overlaps != set("sdipmM") or longest_nops < 65536
            or not {1, 2, 258, 1535, 0x3abc, 16383, 65535} <= distances):
        raise ValueError("inventory opcode coverage")
    return {"defined": len(defined), "undefined": len(undefined),
            "shifted_errors": sorted(shifted), "zero_after_set": sorted(zero_after_set),
            "replacement_pairs": sorted(replacements),
            "overlap_families": sorted(overlaps), "longest_nops": longest_nops,
            "inventory": digest(json.dumps(rows, sort_keys=True).encode()),
            "counts": dict(Counter(c.kind for c in cases)), "valid_tags": dict(tags),
            "max_valid_raw": max(raw_sizes), "multi_block_raw": multi_block_raw,
            "mixed_valid": mixed_valid, "framing_only": shapes}


def verify_inventory(cases):
    actual = inventory(cases)
    for name, value in actual.items():
        if value != MANIFEST[name]:
            raise ValueError(f"inventory mismatch: {name}")
    return actual
