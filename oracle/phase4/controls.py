"""Controls for the checker. Only the Python double receives a fault switch."""

import io
import struct
from dataclasses import dataclass, replace
from functools import partial

from oracle.apple import digest
from oracle.framing import EOS
from oracle.fse_cases import frame, raw
from oracle.phase4.cases import copies
from oracle.phase4.protocol import DOUBLE, MAX, Mismatch, Request, check, invoke, run

VARIANTS = {"scalar": 0, "avx2": 256, "avx512": 512}


@dataclass(frozen=True)
class Audit:
    variant: str
    binary: str
    provider: str
    literal_bits: int
    match_bits: int


def inventory(approved, observed):
    """Compare separately reviewed evidence. No inference from the file name."""
    names = [record.variant for record in observed]
    if set(names) != VARIANTS.keys() or len(names) != len(VARIANTS) or approved.keys() != VARIANTS.keys():
        raise Mismatch("inventory")
    for record in observed:
        v = record.variant
        if (record.binary != approved[v] or record.provider != v
                or (record.literal_bits, record.match_bits) != (VARIANTS[v],) * 2):
            raise Mismatch("linkage")
    if len(set(approved.values())) != len(VARIANTS):
        raise Mismatch("duplicate")


def reject(name, good, bad, kind, call=0):
    good()
    try:
        bad()
    except Mismatch as exc:
        if (exc.kind, exc.call) != (kind, call):
            raise AssertionError(f"{name}: wrong rejection: {exc}") from exc
    else:
        raise AssertionError(f"{name}: mutation passed")
    good()
    return name, kind, call


def audits():
    approved = {v: digest(v.encode()) for v in VARIANTS}
    records = [Audit(v, approved[v], v, w, w) for v, w in VARIANTS.items()]
    scalar, avx2, avx512 = records
    for name, change, reason in (
        ("missing", records[:2], "inventory"),
        ("repeated", records + [scalar], "inventory"),
        ("substitute", [scalar, replace(scalar, variant="avx2"), avx512], "linkage"),
        ("wrong-binary", [scalar, replace(avx2, binary=scalar.binary), avx512], "linkage"),
        ("wrong-provider", [scalar, avx2, replace(avx512, provider="scalar")], "linkage"),
        ("literal-site", [scalar, replace(avx2, literal_bits=0), avx512], "linkage"),
        ("match-site", [scalar, avx2, replace(avx512, match_bits=256)], "linkage"),
    ):
        yield reject("audit." + name, lambda: inventory(approved, records),
                     lambda: inventory(approved, change), reason)
    repeated = dict(approved, avx2=scalar.binary)
    change = [scalar, replace(avx2, binary=scalar.binary), avx512]
    yield reject("audit.duplicate", lambda: inventory(approved, records),
                 lambda: inventory(repeated, change), "duplicate")


def invalid_requests():
    valid = Request((EOS,), 5).encode()
    yield "no-args", valid, ()
    yield "extra-arg", valid, ("request", "extra")
    for key, invalid in (
        ("magic", b"BAD!" + valid[4:]),
        ("short-header", valid[:15]),
        ("short-size", valid[:19]),
        ("short-data", valid[:-1]),
        ("late-short", Request((EOS, EOS), 5).encode()[:-1]),
        ("trailing", valid + b"!"),
        ("input-residue", valid[:4] + b"\x40" + valid[5:]),
        ("output-residue", valid[:5] + b"\x40" + valid[6:]),
        ("cap", valid[:8] + struct.pack("<I", MAX + 1) + valid[12:]),
        ("empty", valid[:12] + bytes(4)),
        ("nine", valid[:12] + struct.pack("<I", 9) + valid[16:] * 9),
        ("huge-count", valid[:12] + b"\xff" * 4),
        ("huge-size", valid[:16] + b"\xff" * 4),
    ):
        yield key, invalid, ("request",)
    # Actually supply all the bytes. A parser which checks truncation alone must fail.
    chunk = struct.pack("<I", MAX) + bytes(MAX)
    yield "input", valid[:16] + struct.pack("<I", MAX + 1) + bytes(MAX + 1), ("request",)
    yield "sum", valid[:12] + struct.pack("<I", 5) + chunk * 4 + b"\x01\0\0\0?", ("request",)


def capture(request):
    return invoke(DOUBLE, request.encode(), request.bound(), lambda f: f.read())


def malformed(binary):
    def empty(file):
        if file.read(1):
            raise Mismatch("nonempty")
    control = Request((EOS,), 5)
    expected = control.expected()
    for name, data, args in invalid_requests():
        run(binary, control, expected)
        invoke(binary, data, 0, empty, code=2, err=b"USAGE\n", args=args)
        run(binary, control, expected)
        yield "request." + name, digest(data), list(args)
    run(binary, control, expected)
    invoke(binary, None, 0, empty, code=3, err=b"IO\n")
    run(binary, control, expected)
    yield "request.missing", None, ["request"]


def flip(data, index):
    return data[:index] + bytes([data[index] ^ 1]) + data[index+1:]


def compare(kind, request, expected, response, name, changed, error, call=1):
    return reject(kind + "." + name, lambda: check(io.BytesIO(response), request, expected),
                  lambda: check(io.BytesIO(changed), request, expected), error, call)


def responses():
    for kind, packet in (("success", raw(b"ab") + EOS), ("empty", EOS),
                         ("error", raw(b"ab") + b"bvx"), ("later", raw(b"ab") + raw(b"1234567") + EOS)):
        request = Request((packet,), 8, 13, 42)
        expected = request.expected()
        response = capture(request)

        control = partial(compare, kind, request, expected, response)

        start = response.index(b"\n", 10) + 1
        end = start + 64 + len(packet)
        dst = end + 128
        for label, at in (("input left", start + 63), ("input", start + 64), ("input right", end),
                          ("output left", dst - 1), ("output right", dst + request.capacity)):
            yield control(label, flip(response, at), label)
        if kind in ("success", "empty"):
            yield control("tail", flip(response, dst + len(expected[0].output)), "suffix")
            yield control("capacity", response[:10] + b"OK 8\n" + response[start:], "count")
        if kind == "success":
            yield control("header", flip(response, 0), "header", 0)
            yield control("calls", flip(response, 4), "header", 0)
            yield control("input-address", flip(response, 8), "alignment")
            yield control("output-address", flip(response, 9), "alignment")
            yield control("no-call", response[:8], "truncated")
            yield control("short", response[:-1], "truncated")
            yield control("extra", response + b"?", "trailing", 0)
            for i, line in enumerate((b"OK 02\n", b"OK +2\n", b"OK 2\r\n", b"OK  2\n",
                                      b"OK 2", b"OK " + b"9"*93 + b"\n", b"OK \xff\n")):
                yield control(f"line.{i}", response[:10] + line + response[start:], "status")
        if kind == "error":
            def line(value):
                return response[:10] + value + response[start:]
            yield control("partial", line(b"OK 2\n"), "result class")
            yield control("position", line(b"ERR short_tag 11\n"), "position")
            yield control("reason", line(b"ERR bad_tag 10\n"), "reason")
            yield control("leading-zero", line(b"ERR short_tag 010\n"), "status")
            yield control("published-count", line(b"ERR short_tag 10 2\n"), "status")
        if kind == "later":
            yield control("no-limit", response[:10] + b"OK 9\n" + response[start:], "result class")
    for fill in (0x55, 0xAA):
        request = Request((raw(b"ab") + EOS,), 8, fill=fill)
        expected = request.expected()
        response = capture(request)
        dst = len(response) - 64 - request.capacity
        changed = response[:dst] + bytes([fill]) + response[dst+1:]
        yield compare("reuse", request, expected, response, f"old-data.{fill}", changed, "prefix")

    # After a failure the double changes its last byte. Restoring the old
    # fill on the next call corrupts the prior actual snapshot.
    request = Request((b"?", EOS), 8)
    expected = request.expected()
    response = capture(request)
    control = partial(compare, "reuse", request, expected, response)
    at = len(response) - 65
    yield control("reset-after-error", response[:at] + bytes([request.fill]) + response[at+1:],
                  "suffix", 2)
    yield control("missing-second", response[:response.index(b"OK 0\n") - 2], "truncated", 2)
    request = Request((raw(b"a") + EOS, raw(b"b") + EOS), 8)
    expected = request.expected()
    response = capture(request)
    control = partial(compare, "reuse", request, expected, response)
    half = (len(response) + 8) // 2
    yield control("wrong-order", response[:8] + response[half:] + response[8:half], "input")
    yield control("repeat-first", response[:half] + response[8:half], "input", 2)
    # Omit just the second store. Keep the count, actual second input and
    # guards intact. Identical data on the two calls would hide this fault.
    for example in copies():
        if example.name not in ("copy.129", "period.3"):
            continue
        request = replace(example.request, calls=example.request.calls[:2])
        expected = request.expected()
        response = capture(request)
        dst = len(response) - request.capacity - 64
        n = len(expected[1].output)
        changed = response[:dst] + expected[0].output[:n] + response[dst+n:]
        yield compare("skipped", request, expected, response, example.name, changed, "prefix", 2)


def actual_faults():
    a, b = frame(), frame(1, d=0)
    for name, req, fault, at in (
        ("carry-block", Request((a + b + EOS,), 8), "carry-fse", 1),
        ("carry-call", Request((a + EOS, b + EOS), 8), "carry-fse", 2),
        ("later-limit", Request((raw(b"ab") + raw(b"1234567") + EOS,), 8), "ignore-limit", 1),
    ):
        expected = req.expected()
        if expected[at-1].error[0] != ("limit" if at == 1 and fault == "ignore-limit"
                                       else "unset_distance"):
            raise ValueError(name)
        yield reject("decode." + name, lambda: run(DOUBLE, req, expected),
                     lambda: run(DOUBLE, req, expected, fault=fault), "result class", at)


def controls():
    yield from responses()
    yield from actual_faults()
    yield from audits()
