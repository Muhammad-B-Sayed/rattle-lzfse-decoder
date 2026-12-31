#!/usr/bin/python3 -S
"""Test-only Phase 2 executable. No imports from the driver, inventory or Apple."""
import os
import sys
import time

FAULT = os.environ.get("LZFSE_TEST_FAULT", "")


class Reject(Exception):
    pass


def parse_args(args, extra=()):
    if not args and FAULT == "no-args":
        raise IndexError("missing command")
    if not args or args[0] not in ("frames", "decode", "lzvn-ops") + extra:
        raise ValueError
    frame_mode = args[0] == "frames"
    tracing = args[0] != "decode"
    arity = 2 if tracing else 3
    limit = 268435456
    if FAULT == "small-default":
        limit = 65536
    if FAULT == "no-default":
        limit = 2**64 - 1
    if not frame_mode and len(args) == arity + 2 and args[arity] == "--max-output":
        digits = args[-1]
        if FAULT == "ops-plus" and args[0] == "lzvn-ops":
            digits = digits.removeprefix("+")
        if not digits.isascii() or not digits.isdecimal():
            if FAULT == "accept-bad-limit":
                return False, "missing", "out", 1
            raise ValueError
        limit = int(digits.lstrip("0") or "0")
        if FAULT == "wrap-growth":
            previous = limit // 10
            limit %= 2**64
            if limit < previous:
                raise ValueError
        if limit >= 2**64:
            raise ValueError
        if FAULT == "limit32":
            limit &= 0xffffffff
        args = args[:arity]
    if len(args) != arity:
        raise ValueError
    for j, token in enumerate(args[1:], 1):
        if token.startswith("--") and not (j == 2 and FAULT == "reserved-output"
                                           or frame_mode and FAULT == "reserved-frames"):
            raise ValueError
        if FAULT == "dash" and token.startswith("-"):
            raise ValueError
    if FAULT == "relative" and args[1].startswith("./"):
        raise ValueError
    return args[0], args[1], None if tracing else args[2], limit


def expand(src, block, end, raw, output, lines, remember):
    start = len(output)
    first_distance = 0
    check_count = not (start and FAULT == "skip-later-counts")
    cursor = block + 12
    while True:
        def reject(code, reason):
            if FAULT == "block-relative":
                raise Reject(code, reason, cursor - block)
            if FAULT == "payload-start":
                raise Reject(code, reason, block + 12)
            raise Reject(code, reason, cursor)

        op = src[cursor]
        length = end - cursor
        if op == 6:
            if length < 8:
                reject(20, "short_end")
            if length != 8:
                reject(20, "early_end")
            if check_count and len(output) != start + raw:
                reject(14, "raw_count")
            if lines is not None:
                lines.append(f"O {block} {cursor} {end} 6 0 0 end {remember} {len(output)} {len(output)}")
            return remember

        width, literal, match, distance = 1, 0, 0, remember
        change = "keep"
        if op in (14, 22):
            if FAULT == "clear-nop":
                distance = 0
        elif op in (30, 38, 46, 54, 62) or op >> 4 in (7, 13):
            reject(18, "undefined")
        elif op >= 224:
            count = op % 16
            if not count:
                if length == 1:
                    reject(12, "short_operand")
                width, count = 2, src[cursor+1] + (15 if FAULT == "bias" else 16)
            if op < 240:
                literal = count
                if FAULT == "clear-literal":
                    distance = 0
            else:
                match, change = count, "reuse"
        elif 160 <= op < 192:
            if length < 3:
                reject(12, "short_operand")
            low, high = src[cursor+1:cursor+3]
            width, literal = 3, (op-160)//8
            match, distance = 3 + (op%8)*4 + low%4, high*64 + low//4
            change = "set"
        else:
            literal, match, kind = op//64, (op//8)%8 + 3, op%8
            width = 1 if kind == 6 else 3 if kind == 7 else 2
            if length < width:
                reject(12, "short_operand")
            if kind == 6:
                change = "reuse"
            else:
                change = "set"
                top = src[cursor+2] if kind == 7 else kind
                distance = top*256 + src[cursor+1]

        if change == "reuse" and first_distance and FAULT == "stale-distance":
            distance = first_distance
        if change == "set" and not distance and FAULT == "zero-reuses":
            distance = remember
        if width + literal > length:
            reject(12, "short_literal")
        if width + literal == length:
            if FAULT == "accept-missing":
                return remember
            reject(20, "missing_end")
        before = len(output)
        if check_count and before + literal > start + raw:
            reject(14, "literal_overrun")
        if check_count and before + literal + match > start + raw:
            reject(14, "match_overrun")
        if match:
            if not distance:
                reject(19, "zero_distance" if change == "set" else "unset_distance")
            available = before - (start if FAULT == "forget-history" else 0)
            if distance > available + (0 if FAULT == "early-distance" else literal):
                reject(19, "far_distance")
        following = cursor + width + literal
        output.extend(src[cursor+width:following])
        if FAULT == "snapshot" and match > distance:
            output.extend(output[-distance:]+bytes(match-distance))
        else:
            for _ in range(match):
                output.append(output[-distance])
        if change == "set" and not first_distance:
            first_distance = distance
        remember = distance
        if lines is not None:
            reported = match + int(FAULT == "trace-length")
            lines.append(f"O {block} {cursor} {following} {op} {literal} {reported} "
                         f"{change} {remember} {before} {len(output)}")
        cursor = following


def walk(src, command, limit, lines, fse=None):
    tracing = command == "frames"
    carry = 0
    crossed_raw = False
    output = bytearray()
    i = 0
    while True:
        def fail(status, token):
            raise Reject(status, token, i)

        def number(at, width=4, signed=False):
            return int.from_bytes(src[i+at:i+at+width], "little", signed=signed)

        def field(bit, width):
            # Address packed fields in the entire 24-byte sequence.
            return (number(8, 24) >> bit) % (1 << width)

        left = len(src) - i
        if not left:
            fail(11, "missing_eos")
        if left < 4:
            fail(12, "short_tag")
        key = src[i:i+4]
        if key == b"bvx$":
            if left != 4 and FAULT != "accept-trailing":
                raise Reject(16, "trailing", i + 4)
            if tracing:
                lines.append(f"F bvx$ {i} {i+4} {i+4} 0")
            return output
        if key not in (b"bvx-", b"bvxn", b"bvx1", b"bvx2"):
            fail(13, "bad_tag")
        width = {b"bvx-": 8, b"bvxn": 12, b"bvx1": 772, b"bvx2": 32}[key]
        if left < width:
            fail(12, "short_header")
        count = number(4)
        if FAULT == "narrow-raw" and key in (b"bvx1", b"bvx2"):
            count &= 65535
        more = []
        if key in (b"bvxn", b"bvx-"):
            span = count if key == b"bvx-" else number(8)
            if FAULT == "narrow-vn" and key == b"bvxn":
                span &= 65535
            if span > left-width:
                fail(12, "short_payload")
            if key == b"bvxn":
                if count == 0:
                    fail(14, "empty_lzvn")
                if span < (5 if FAULT == "minimum-five" else 8):
                    fail(14, "lzvn_size")
        else:
            if key == b"bvx1":
                first, last = 50, 770
                literals, matches = number(12), number(16)
                a, b = number(20), number(24)
                if FAULT == "v1-size16":
                    a &= 65535
                    b &= 65535
                if a + b >= 2**32 - int(FAULT == "v1-max"):
                    fail(15, "payload_overflow")
                if number(8) > a + b or (number(8) < a + b and FAULT != "one-sided-total"):
                    fail(14, "payload_total")
                x, y = number(28, 4, True), number(40, 4, True)
                if FAULT == "literal-offset16":
                    x = number(28, 2, True)
                states = [number(o, 2) for o in (32, 34, 36, 38, 44, 46, 48)]
            else:
                width = number(24)
                if FAULT == "header16":
                    width &= 65535
                if width < 32:
                    fail(14, "header_size")
                if width > left:
                    fail(12, "short_header")
                first, last = 32, width
                literals, matches = field(0, 20), field(40, 20)
                a, b = field(20, 20), field(104, 20)
                x, y = field(60, 3) - 7, field(124, 3) - 7
                states = [field(n, 10) for n in (64, 74, 84, 94, 160, 170, 180)]
            span = a + b
            if left-width < a:
                fail(12, "short_literals")
            if left-width < span:
                fail(12, "short_lmd")
            if FAULT == "swap-spans":
                a = b
            if FAULT == "narrow-size":
                a &= 65535
            if FAULT == "narrow-count":
                literals &= 65535
            if FAULT == "narrow-state":
                states[0] &= 255
            if FAULT == "unused-bit":
                x += number(15, 1) >> 7
            if FAULT == "signed-min" and y == -2147483648:
                y = 2147483648
            more = [i+first, i+last, i+width+a, literals, matches, x, y, *states]
        end = i + width + span
        if tracing:
            if FAULT != "skip-frame":
                lines.append(" ".join(map(str, ["F", key.decode(), i, i+width, end, count, *more])))
        else:
            if (not fse and key not in (b"bvx-", b"bvxn")) or FAULT == "reject-raw" or (FAULT == "reject-vn" and key == b"bvxn"):
                fail(10, "unsupported_" + key.decode())
            if count > limit and FAULT != "ignore-limit":
                fail(17, "limit")
            if more:
                fse(src, command, key, i, i+width, end, count, more, output, lines)
            elif key == b"bvxn":
                reuse = FAULT == "carry" or (FAULT == "carry-gap" and crossed_raw)
                carry = expand(src, i, end, count, output, lines if command == "lzvn-ops" else None,
                               carry if reuse else 0)
                crossed_raw = False
            else:
                crossed_raw = True
                output.extend(memoryview(src)[i+width:end])
            limit -= count
        i = end


def store(path, source, result):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
    with os.fdopen(fd, "wb") as out:
        if os.path.samestat(os.fstat(fd), os.fstat(source.fileno())):
            if FAULT == "clobber-alias":
                os.ftruncate(fd, 0)
            if FAULT == "accept-alias":
                return
            raise OSError
        if FAULT != "stale-tail":
            out.truncate(0)
        if FAULT == "single-write":
            os.write(fd, result)
            return
        out.write(result)


def main(fse=None):
    try:
        command, src, dst, budget = parse_args(sys.argv[1:], ("lmd-stream", "fse-tables") if fse else ())
        tracing = command != "decode"
    except ValueError:
        if FAULT == "usage-tmp":
            open("leftover", "wb").close()
        os.write(2, b"USAGE\n")
        return 2
    if FAULT == "hang":
        time.sleep(60)
    if FAULT == "crash":
        os.kill(os.getpid(), 9)
    records = []
    error = None
    try:
        with open(src, "rb") as f:
            if FAULT == "early-alias" and dst and os.path.exists(dst) and os.path.samefile(dst, src):
                raise OSError
            try:
                result = walk(f.read(), command, budget, records, fse)
            except Reject as exc:
                status, why, where = exc.args
                if FAULT.startswith("report:"):
                    _, code, why = FAULT.split(":")
                    status = int(code)
                if FAULT == "offset":
                    where += 1
                if FAULT == "zero-offset":
                    where = 0
                if FAULT == "omit-prefix":
                    records = records[:-1]
                if FAULT == "failed-op":
                    records.append(f"O 0 {where} {where+1} 14 0 0 keep 0 0 0")
                if FAULT == "extra-frame":
                    records.append("F bvx$ 0 4 4 0")
                if dst and FAULT == "partial":
                    with open(dst, "wb") as out:
                        out.write(b"!")
                if dst and FAULT == "remove":
                    os.unlink(dst)
                error = f"ERR {why} {where}\n"
                if FAULT == "malformed-error":
                    error = error.rstrip() + " extra\n"
            if tracing:
                for line in records:
                    try:
                        os.write(1, (line + "\n").encode())
                    except OSError:
                        if FAULT == "mixed-sink" and error:
                            os.write(2, error.encode())
                        if FAULT != "ignore-sink":
                            raise
            elif not error and not (FAULT == "omit-empty" and not result):
                if FAULT == "extra-byte":
                    result.append(0)
                if FAULT == "short":
                    result = result[:-1]
                if FAULT == "flip" and result:
                    result[0] ^= 1
                if FAULT == "replace-output":
                    store("new", f, result)
                    os.replace("new", dst)
                else:
                    store(dst, f, result)
                if FAULT == "tmp":
                    open("output.tmp", "wb").close()
                if FAULT == "replace-input":
                    with open("new", "wb") as new:
                        f.seek(0)
                        new.write(f.read())
                    os.replace("new", src)
    except OSError:
        if FAULT == "unlink-alias":
            os.unlink(dst)
        if FAULT == "change-directory":
            open(os.path.join(dst, "leftover"), "wb").close()
        os.write(2, b"IO\n")
        return 3
    if error:
        try:
            os.write(2, error.encode())
        except OSError:
            if FAULT != "ignore-diagnostic":
                return 3
        return status
    if FAULT in ("stderr", "stdout"):
        os.write(2 if FAULT == "stderr" else 1, b"unexpected")
    if FAULT == "fallback":
        os.write(2, b"fallback\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
