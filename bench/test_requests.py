import struct
import unittest

from bench.requests import Mode, packet, validate


class RequestTests(unittest.TestCase):
    def test_wire(self):
        data = packet(b"frame", b"abc", 3, src=17)
        self.assertEqual(data[:8], b"LBT1\x00\x11\x00\x00")
        self.assertEqual(data[8:24], struct.pack("<IIII", 5, 3, 70, 3))
        self.assertEqual(data[24:], b"frameabc")
        self.assertEqual(validate(b"OK 0 17 0 70 3\n", data), 0)

    def test_clock(self):
        for mode in Mode:
            data = packet(b"frame", b"abc", mode=mode)
            expected = 0 if mode == Mode.VERIFY else 1837
            reply = f"OK {expected} 0 0 70 1\n".encode()
            self.assertEqual(validate(reply, data), expected)
            for bad in (reply + b"\n", reply.replace(b" 70 ", b" 71 "),
                        reply.replace(b" 1\n", b" 2\n"), reply[:-1],
                        reply.replace(b" 0 0 ", b" 1 0 "),
                        f"OK {int(expected == 0)} 0 0 70 1\n".encode()):
                with self.assertRaises(ValueError):
                    validate(bad, data)

    def test_bounds(self):
        for kwargs in (dict(dst=64), dict(src=-1), dict(mode=5), dict(capacity=2),
                       dict(count=0), dict(count=2, mode=Mode.COLD),
                       dict(capacity=16 << 20, count=7), dict(count=65537)):
            with self.assertRaises(ValueError):
                packet(b"frame", b"abc", **kwargs)
