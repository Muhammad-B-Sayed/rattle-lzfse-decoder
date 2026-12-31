#!/usr/bin/env python3
"""Independent LP4Q test double. No native memory or performance evidence."""

import sys
from pathlib import Path

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    from test_candidate import Reject, walk
    from test_fse_candidate import batch


def parse(path):
    with Path(path).open("rb") as f:
        def take(size):
            chunk = f.read(size)
            if len(chunk) != size:
                raise ValueError
            return chunk

        def number():
            return int.from_bytes(take(4), "little")

        if take(4) != b"LP4Q":
            raise ValueError
        src, dst, fill, guard = take(4)
        size, count = number(), number()
        if max(src, dst) >= 64 or size > 8388608 or not 1 <= count <= 8:
            raise ValueError
        calls = []
        left = 33554432
        for _ in range(count):
            length = number()
            if length > min(left, 8388608):
                raise ValueError
            left -= length
            calls.append(take(length))
        if f.read(1):
            raise ValueError
    return src, dst, fill, guard, size, calls


def run():
    if len(sys.argv) != 2:
        raise ValueError
    src, dst, fill, guard, size, calls = parse(sys.argv[1])
    image = bytearray([fill]) * size
    edge = bytes([guard]) * 64
    emit = sys.stdout.buffer.write
    emit(b"LP4R" + len(calls).to_bytes(4, "little"))
    for packet in calls:
        emit(bytes([src, dst]))
        try:
            data = walk(packet, "decode", size, [], batch)
        except Reject as exc:
            _, reason, position = exc.args
            emit(f"ERR {reason} {position}\n".encode())
            # Deliberately change scratch. A subsequent success must preserve its tail.
            if image:
                image[-1] ^= 0x59
        else:
            emit(f"OK {len(data)}\n".encode())
            image[:len(data)] = data
        for body in (packet, image):
            emit(edge)
            emit(body)
            emit(edge)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    try:
        run()
    except ValueError:
        sys.stderr.buffer.write(b"USAGE\n")
        sys.exit(2)
    except OSError:
        sys.stderr.buffer.write(b"IO\n")
        sys.exit(3)
