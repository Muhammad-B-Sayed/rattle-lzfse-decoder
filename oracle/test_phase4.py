"""Small independent checks on the fixtures, runner and budget certificate."""

import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from oracle.checks import DECODE, Trial
from oracle.framing import EOS, inspect
from oracle.fse_cases import raw
from oracle.fse_model import evaluate
from oracle.phase4.cases import FILLS, boundaries, case, copies, different, seed_bytes, sizes
from oracle.phase4.controls import reject
from oracle.phase4.preflight import CAP, certify, destination
from oracle.phase4.protocol import DOUBLE, MAX, Request, invoke
from oracle.phase4.verify import same, suite
from oracle.phase4.windows import PREFIX, midstream, windows


class Fixtures(unittest.TestCase):
    def test_alignments(self):
        layouts = set()
        for sample in boundaries():
            if sample.name.startswith("alignment."):
                r = sample.request
                layouts.add((r.src, r.dst))
        self.assertEqual(layouts, {(i, (i + d) % 64) for i in range(64) for d in (0, 1, 31)})

    def test_periods(self):
        observed, special = set(), set()
        for c in copies():
            if c.name.startswith("period.") and len(c.request.calls) == 2:
                src, encoded = c.request.calls
                blocks, error = inspect(encoded)
                self.assertIsNone(error)
                d = blocks[0].raw
                observed.add(d)
                self.assertEqual([b.raw for b in blocks[1:-1]], sizes(d))
                seed = seed_bytes(d, c.request.fill)
                self.assertEqual(encoded[8:8+d], different(seed, 0xA5))
                self.assertEqual(src[8:8+d], seed)
                self.assertTrue({w + i for w in (d, 16, 32, 64, 128) for i in (-1, 0, 1)
                                 if w+i > 0}.issubset(sizes(d)))
            if c.name.startswith("overlap.10.78."):
                self.assertEqual(c.request.capacity, 100)
                self.assertEqual(c.answers[0][10:22], bytes(range(10)) + b"\x00\x01")
                special.add(c.request.fill)
        self.assertEqual(observed, set(range(1, 130)))
        self.assertEqual(special, set(FILLS))

    def test_overwrite_and_fse_copy_lengths(self):
        lengths, overlaps = set(), set()
        for c in copies():
            if c.name.startswith("overlap.v"):
                _, version, distance, spare, fill = c.name.split(".")
                frames, error = inspect(c.request.calls[0])
                self.assertIsNone(error)
                head, block, eos = frames
                self.assertEqual(eos.tag, "bvx$")
                self.assertEqual(head.raw, int(distance))
                self.assertEqual(block.tag, "bvx" + version[-1])
                self.assertEqual(block.fields[4], 2)
                self.assertEqual(block.raw, int(spare) + (12 if distance == "10" else 70))
                self.assertEqual(c.request.fill, int(fill))
                overlaps.add((version, int(distance), int(spare), int(fill)))
            if not c.name.startswith(("copy.", "period.")) or len(c.answers) < 2:
                continue
            before = bytes([c.request.fill]) * c.request.capacity
            for answer in c.answers:
                self.assertTrue(all(x != y for x, y in zip(answer, before)), c.name)
                before = answer + before[len(answer):]
            if c.name.startswith("copy."):
                n = int(c.name.split(".")[1])
                for tag, packet in zip(("bvx1", "bvx2"), c.request.calls[2:4], strict=True):
                    frames, error = inspect(packet)
                    self.assertIsNone(error)
                    body = frames[-2]
                    self.assertEqual((body.tag, body.raw, body.fields[3], body.fields[4]),
                                     (tag, n, (n+3)//4*4, 1))
                    lengths.add((tag, n))
        self.assertEqual(lengths, {(t, n) for t in ("bvx1", "bvx2") for n in range(130)})
        self.assertEqual(overlaps, {(v, d, s, f) for v in ("v1", "v2") for f in FILLS
                                    for d, s in ((10, 78), (3, 80))})

    def test_consumed_high_bits(self):
        found = set()
        for name, (packet, _, _, _) in midstream():
            kind, version, cursor = name.split(".")
            c = int(cursor)
            frames, error = inspect(packet)
            self.assertIsNone(error)
            block = frames[-2]
            _, _, split, _, _, lb, mb, *_ = block.fields
            if kind == "literal":
                span, width, offset = packet[block.header:split], 40, lb
            else:
                span, width, offset = packet[split+8:block.end], 54, mb
            self.assertEqual(len(span)*8 + offset - width, c)
            self.assertEqual(span[c//8] >> (c % 8), (1 << (8 - c % 8)) - 1)
            self.assertLess(c - width, 64)
            found.add((kind, version, c))
        self.assertEqual(found, {(k, v, c) for k in ("literal", "command")
                                 for v in ("v1", "v2") for c in range(65, 72)})

    def test_transitions(self):
        found = set()
        for name, (packet, _, answer, lines) in windows():
            group, version, cursor, *outcome = name.split(".")
            frames, error = inspect(packet)
            self.assertIsNone(error)
            block = frames[-2]
            _, _, split, _, _, lb, mb, *_ = block.fields
            self.assertEqual(packet[split:split+8], PREFIX)
            bits = (split - block.header)*8 + lb if group == "literal" else (block.end - split - 8)*8 + mb
            self.assertEqual(bits, int(cursor))
            if outcome:
                if outcome[0] in ("zero", "success"):
                    self.assertIsInstance(answer, bytes)
                elif group == "literal":
                    self.assertEqual(answer[0], "literal_bits")
                    self.assertEqual(lines, 7 if outcome[0] == "third" else 8)
                else:
                    self.assertEqual(lines, 62)
                    self.assertIsInstance(answer, tuple)
                found.add((group, version, bits, outcome[0]))
        required = set()
        for v in ("v1", "v2"):
            for bits in range(64, 72):
                for label in ["success", "zero", "third", "fourth"]:
                    if label != "third" or bits < 70:
                        required.add(("literal", v, bits, label))
                for label in ["success", "zero", "l" if bits < 68 else "max", "m", "d"]:
                    required.add(("command", v, bits, label))
                if bits == 71:
                    required.add(("command", v, bits, "exact-m"))
        self.assertEqual(found, required)

    def test_fixed_examples(self):
        data = bytes.fromhex("01 23 45 67 89 ab cd ef a5")
        expected = [(14, 0, 63, 218), (15, 0, 31, 621), (7, 0, 47, 822),
                    (11, 0, 55, 923), (5, 0, 59, 973), (2, 0, 61, 998),
                    (9, 0, 30, 1011), (4, 0, 47, 505), (10, 0, 23, 764)]
        for prefix in (b"", PREFIX):
            for cursor, values in enumerate(expected, 64):
                variations = [data]
                if cursor in (64, 65):
                    variations.append(data[:-1] + b"\x01")
                for variant in variations:
                    bits = "".join(f"{b:08b}" for b in reversed(prefix + variant))
                    start = len(bits) - cursor - 8*len(prefix)
                    for width, wanted in zip((4, 0, 6, 10), values, strict=True):
                        self.assertEqual(int(bits[start:start+width] or "0", 2), wanted)
                        start += width
                    self.assertEqual(len(bits) - start - 8*len(prefix), cursor - 20)


class Budgets(unittest.TestCase):
    def test_adapted_capacity(self):
        for requested in (0, 1, CAP - 1, CAP, CAP + 1, 2**64 - 1):
            self.assertEqual(destination(Trial("decode", DECODE, budget=requested)),
                             min(CAP, requested))
        self.assertEqual(destination(Trial("io", DECODE, code=3)), 1 << 28)
        self.assertIsNone(destination(Trial("missing", DECODE, code=3, layout="missing")))
        self.assertIsNone(destination(Trial("inspector", ("lmd-stream", "input"), budget=CAP+1)))

    def test_refuse_changes(self):
        data = raw(b"A") + EOS
        trial = Trial("high", DECODE, output=b"A", budget=2**64 - 1)
        for name, packet, changed, why in (
            ("unknown", data, trial, "uncertified budget"),
            ("one", data, replace(trial, budget=CAP+1), "uncertified budget"),
            ("one", raw(b"AA") + EOS, trial, "large stream changed"),
            ("one", data, replace(trial, output=b"B"), "changed scored result"),
        ):
            certify("one", data, trial)
            with self.assertRaisesRegex(ValueError, why):
                certify(name, packet, changed)
            certify("one", data, trial)
        good, limited = evaluate(data), evaluate(data, 0)
        for full, capped, why in ((limited, limited, "limit at cap"),
                                  (good, limited, "limit at cap"),
                                  (good, replace(good, output=b"X"), "changed answer")):
            certify("one", data, trial)
            with patch("oracle.phase4.preflight.evaluate", side_effect=[full, capped]):
                with self.assertRaisesRegex(ValueError, why):
                    certify("one", data, trial)
            certify("one", data, trial)


class Coverage(unittest.TestCase):
    def test_order_contents_and_missing_calls(self):
        a = case("raw", 2, (raw(b"A") + EOS, b"A"), (EOS, b""))
        b = case("bad", 0, (b"?", ("short_tag", 0)))

        def observe(rows):
            with patch("oracle.phase4.verify.cases", return_value=rows):
                return suite()

        good = observe([a, b])
        for rows in ([a], [b, a], [a, replace(b, name="renamed")],
                     [replace(a, request=replace(a.request, guard=1)), b],
                     [case("raw", 2, (raw(b"A") + EOS, b"A")), b]):
            same("results", observe([a, b]), good)
            with self.assertRaisesRegex(ValueError, "changed results"):
                same("results", observe(rows), good)
            same("results", observe([a, b]), good)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            observe([a, a])
        with self.assertRaisesRegex(ValueError, "model"):
            observe([replace(a, answers=(b"X", b"")), b])


class Process(unittest.TestCase):
    def test_refuse_double(self):
        command = [sys.executable, "-B", "-m", "oracle.phase4.verify", "--candidate"]
        with tempfile.TemporaryDirectory() as tmp:
            copied = Path(tmp) / "candidate"
            copied.write_bytes(DOUBLE.read_bytes())
            copied.chmod(0o700)
            for binary, reason in ((DOUBLE, b"Python double"), (copied, b"x86-64 Linux")):
                proc = subprocess.run([*command, binary], capture_output=True, timeout=10)
                self.assertEqual((proc.returncode, proc.stdout), (2, b""))
                self.assertIn(reason, proc.stderr)

    def test_file_and_process_errors(self):
        good = Request((EOS,), 1)
        data = good.encode()

        def try_file(binary, timeout=3):
            return invoke(binary, data, good.bound(), lambda f: f.read(), timeout=timeout)

        with tempfile.TemporaryDirectory() as root:
            program = Path(root) / "probe"
            for kind, body in (
                ("request", "open('request','wb').write(b'?')"),
                ("directory", "open('extra','wb').close()"),
                ("diagnostic", "os.write(2,b'fallback')"),
                ("exit 4", "os.write(2,b'GUARD\\n'); sys.exit(4)"),
                ("exit -9", "os.kill(os.getpid(), 9)"),
                ("excess", f"os.write(1, bytes({good.bound()+1}))"),
                ("timeout", "time.sleep(10)"),
            ):
                program.write_text("#!/usr/bin/python3 -S\nimport os, sys, time\n" + body + "\n")
                program.chmod(0o700)
                reject(kind, lambda: try_file(DOUBLE),
                       lambda: try_file(program, 0.1 if kind == "timeout" else 3), kind)

    def test_encoder_bounds(self):
        for req in (Request((), 1), Request((EOS,) * 9, 1), Request((EOS,), -1),
                    Request((EOS,), MAX+1), Request((EOS,), 1, 64), Request((EOS,), 1, 0, 64)):
            with self.assertRaises(ValueError):
                req.encode()
        self.assertEqual(Request((EOS,), 3, 1, 2, 4, 5).encode(),
                         bytes.fromhex("4c503451 01020405 03000000 01000000 04000000 62767824"))


if __name__ == "__main__":
    unittest.main()
