"""Reject malformed supplemental runs before computing a ratio."""

import copy
import io
import json
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path

from bench.development import load, locked_inputs
from bench.requests import Mode, digest, packet
from bench.secondary.panel import Pool, completed, schedule, subset
from bench.secondary.report import read_batch, sensitivity
from bench.sources.partition import BASE


class Assignments(unittest.TestCase):
    def test_uses_only_development(self):
        development, *_ = locked_inputs()
        classes = {e["family"]: e["class"] for e in load(BASE / "manifest.json")["inputs"]}
        self.assertEqual(subset("cold", development, classes), development)
        practice = subset("practice", development, classes)
        self.assertEqual(len(practice), 11)
        self.assertTrue(set(practice) < set(development))
        self.assertEqual(
            [classes[k] for k in practice],
            ["source"] * 2 + ["elf"] * 3 + ["text"] * 2 + ["json"] * 2 + ["other"] * 2,
        )
        with self.assertRaises(ValueError):
            subset("final", development, classes)
        pool = object.__new__(Pool)
        pool.families = practice
        for family in set(classes) - set(practice):
            with self.assertRaisesRegex(ValueError, "outside development"):
                pool.request(family)

    def test_file_boundary(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(completed(folder, 2), 0)
            p = folder / "pass-000.jsonl"
            p.write_text("saved")
            p.with_suffix(".sha256").write_text(digest(p) + "\n")
            self.assertEqual(completed(folder, 2), 1)
            for name in ("pass-001.partial", "pass-002.jsonl", "pass-002.sha256"):
                bad = folder / name
                bad.write_bytes(b"")
                with self.assertRaises(ValueError):
                    completed(folder, 2)
                bad.unlink()
            p.write_text("changed")
            with self.assertRaises(ValueError):
                completed(folder, 2)

    def test_whole_file_draws_are_shared(self):
        data = sensitivity({"a": [0.5, 2, 1], "b": [2, 0.5, 1]}, seed=42, draws=101)
        a, b = data["file_mix_only"].values()
        for l, r in zip(a, reversed(b), strict=True):
            self.assertAlmostEqual(l * r, 1)


class Replay(unittest.TestCase):
    def setUp(self):
        self.drivers = {"avx2": "a" * 64, "apple-clang": "b" * 64}
        self.families = ["x", "y"]
        seed = "fe" * 32
        self.requests = {}
        order = schedule(seed, self.families, self.drivers)
        self.rows = [{"index": 0, "run": "first", "seed": seed, "order": order}]
        for name, keys in order:
            blob = packet(b"xyz", name.encode(), mode=Mode.COLD)
            h = sha256(blob).hexdigest()
            self.requests[name] = h, blob[:24]
            for key in keys:
                self.rows.append(
                    {
                        "family": name,
                        "key": key,
                        "binary": self.drivers[key],
                        "request": h,
                        "reply": "OK 17 0 0 66 1",
                        "ns": 17,
                        "migrations": 0,
                        "peak_kib": 900,
                    }
                )

    def replay(self, rows, used=None):
        stream = io.StringIO("".join(json.dumps(r) + "\n" for r in rows))
        return list(
            read_batch(
                stream,
                0,
                "first",
                self.drivers,
                self.families,
                self.requests,
                set() if used is None else used,
            )
        )

    def test_exact_batch(self):
        used = set()
        self.assertEqual(len(self.replay(self.rows, used)), 4)
        with self.assertRaises(ValueError):
            self.replay(self.rows, used)

    def test_broken_batch(self):
        for field, bad in (
            ("family", "z"),
            ("binary", "d" * 64),
            ("request", "e" * 64),
            ("key", "other"),
            ("reply", "OK 18 0 0 66 1"),
            ("reply", "OK 17 0 0 33 1"),
            ("ns", 0),
            ("ns", 17.0),
            ("migrations", 1),
            ("peak_kib", 0),
        ):
            with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                rows = copy.deepcopy(self.rows)
                rows[1][field] = bad
                self.replay(rows)
        for field, bad in (("seed", "short"), ("run", "unrelated"), ("order", []), ("index", False)):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.replay([self.rows[0] | {field: bad}] + self.rows[1:])
        for rows in (
            self.rows[:-1],
            self.rows + self.rows[-1:],
            self.rows[:1] + self.rows[2:] + self.rows[1:2],
        ):
            with self.assertRaises(ValueError):
                self.replay(rows)


class ExtraBuilds(unittest.TestCase):
    def test_go_entry_points(self):
        from bench.secondary.apfs import adapter

        code = (Path(__file__).parent / "go/main.go").read_text()
        self.assertEqual(adapter(code, "apfs"), code)
        for module in ("hfsplus", "apfs3"):
            self.assertIn("codec.Decode(dst, src)", adapter(code, module))
        self.assertIn("codec.DecompressLZFSE(src, dst)", adapter(code, "recovery"))
        for bad in [code + code, code.replace("dst, src)", "src, dst)")]:
            with self.assertRaisesRegex(ValueError, "unexpected Go driver"):
                adapter(bad, "recovery")

    def test_exact_pass_threshold(self):
        from bench.secondary.crosscheck import strict_wins

        # Two files. One pass ties 110%, one wins and one falls just short.
        x = 10**300
        tied = 110**2 * x
        wins = strict_wins([tied, tied + 1, tied - 1], [100**2 * x] * 3, 2)
        self.assertEqual(wins["110"], 1)
        self.assertEqual(wins["100"], 3)

    def test_eligibility(self):
        from bench.secondary.extended import registration

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            files = ["a", "b"]
            checks = {}
            for key in ["prax-clang", "ruvm-rustc", "refract-gcc"]:
                (d / key).write_text(key)
                checks[key] = {"binary": digest(d / key), "passed": files, "errors": {}}
            checks["ruvm-rustc"].update(passed=["a"], errors={"b": "wrong output"})
            report = {"mode": "untimed", "raw": "one", "encoded": "two", "programs": checks}

            def verify():
                (d / "qualified.json").write_text(json.dumps(report))
                return registration({}, [d], files, "one", "two")

            statuses, new = verify()
            self.assertEqual(set(new), {"prax-clang"})
            self.assertEqual(statuses["ruvm-rustc"]["failed"], {"b": "wrong output"})
            self.assertIn("excluded", statuses["refract-gcc"])
            with self.assertRaisesRegex(ValueError, "duplicate"):
                registration({}, [d, d], files, "one", "two")
            with self.assertRaisesRegex(ValueError, "different qualification"):
                registration({}, [d], files, "one", "three")
            checks["prax-clang"]["passed"] = ["a", "a"]
            with self.assertRaises(ValueError):
                verify()
            checks["prax-clang"]["passed"] = files
            (d / "prax-clang").write_text("changed")
            with self.assertRaises(ValueError):
                verify()

    def test_constprop_targets(self):
        from bench.secondary.audit import native

        for other in ("abcd", "abcd00"):
            listing = "0abcd <decode.constprop.0>:\n"
            listing += "  1000: call abcd <decode.constprop.0>\n"
            listing += f"  1010: call {other} <decode.constprop.0>\n"
            if other == "abcd":
                listing += "1020 <decode>:\n"
            with self.assertRaises(ValueError):
                native("ote-gcc", listing)

    def test_frames(self):
        from bench.secondary.history import fixtures
        from oracle.framing import inspect

        cases = list(fixtures())
        self.assertEqual(len(cases), 26)
        self.assertEqual(len({stream for _, stream, _ in cases}), 26)
        for name, stream, expected in cases:
            d = int(name.split("-d")[1])
            result = bytearray(range(256))
            for _ in range(d * 2 + 1):
                result.append(result[-d])
            self.assertEqual(result, expected)
            frames, error = inspect(stream)
            self.assertIsNone(error)
            self.assertEqual([f.tag for f in frames], ["bvx" + name[1]] * 2 + ["bvx$"])
