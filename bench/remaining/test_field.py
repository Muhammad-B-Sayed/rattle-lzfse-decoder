"""Small synthetic checks for the adapters and the follow-up measurement replay."""

import contextlib
import io
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

from bench.development import emit, load, plan
from bench.remaining.field import NAMES
from bench.remaining.native import driver
from bench.remaining.screen import COUNT, PASSES, report
from bench.requests import digest, packet


class Coverage(unittest.TestCase):
    def test_sources(self):
        pins = load(Path("bench/remaining/inputs.json"))
        self.assertEqual(set(pins), set(NAMES.values()))
        self.assertEqual(len(pins), 10)
        self.assertEqual(len(NAMES), 13)
        self.assertNotIn("orbis-gcc", NAMES)
        self.assertIn("orbis-relaxed-gcc", NAMES)
        for pin in pins.values():
            self.assertRegex(pin["revision"], "^[a-f0-9]{40}$")
            for f, h in pin["files"].items():
                self.assertFalse(Path(f).is_absolute())
                self.assertNotIn("..", Path(f).parts)
                self.assertRegex(h, "^[a-f0-9]{64}$")

    def test_native_allocations(self):
        ios = driver("ios")
        self.assertIn("valid_vector(out[i].base", ios)
        self.assertIn("decode(out[count].base", ios)
        self.assertIn("decode(out[i].base", ios)
        self.assertNotIn("free(out[i].base)", ios)
        for k in ["pascal", "granny", "orbis"]:
            text = driver(k)
            self.assertIn("intact(out[i], cap, dst)", text)
            self.assertEqual(text.count("decode(NULL,"), 2)
            self.assertNotIn("lzfse_decode_buffer(", text)


class Diagnostic(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.args = SimpleNamespace(raw=self.folder, packets=self.folder)
        self.keys = ["avx2", "test"]
        self.families = ["a", "b"]
        self.files = {f: f for f in self.families}
        self.records = {}
        self.requests = {}
        (self.folder / "plan.json").write_text("{}")
        for f in self.families:
            data, raw = f.encode(), f.encode() * 4
            (self.folder / f).write_bytes(raw)
            (self.folder / (f + ".lzfse")).write_bytes(data)
            self.records[f] = {
                "sha256": sha256(data).hexdigest(),
                "raw_sha256": sha256(raw).hexdigest(),
                "raw_bytes": len(raw),
            }
            self.requests[f] = sha256(packet(data, raw, COUNT, mode=1)).hexdigest()
        for i in range(PASSES):
            self.write(i)

    def write(self, i, **changes):
        path = self.folder / f"development-{i:03}.jsonl"
        seed = changes.pop("seed", f"{i:064x}")
        order = list(plan("development", i, seed, self.families, self.keys))
        with path.open("w") as out:
            emit(
                out,
                {
                    "stage": "development",
                    "index": i,
                    "count": COUNT,
                    "seed": seed,
                    "order": [[f, m.name, keys] for f, m, keys in order],
                },
            )
            for f, mode, keys in order:
                for k in keys:
                    ns = 8 if k == "avx2" else 16
                    row = {
                        "key": k,
                        "family": f,
                        "mode": mode.name,
                        "request": self.requests[f],
                        "ns": ns,
                        "migrations": 0,
                        "reply": f"OK {ns} 0 0 72 {COUNT}",
                    }
                    row.update(changes)
                    emit(out, row)
        path.with_suffix(".sha256").write_text(digest(path) + "\n")

    def replay(self):
        with contextlib.redirect_stdout(io.StringIO()):
            report(
                self.args,
                self.folder,
                self.keys,
                self.families,
                self.files,
                self.records,
            )

    def test_equal_file_weights(self):
        self.replay()
        result = load(self.folder / "diagnostic.json")["builds"]
        self.assertAlmostEqual(result["test"]["GB_s"], 0.5)
        self.assertEqual(result["test"]["ratios"], [2.0] * PASSES)
        self.assertEqual(result["test"]["losses"], [])

    def test_reject_altered_record_even_if_rehashed(self):
        for bad in (
            {"seed": "0" * 64},
            {"ns": 37},
            {"request": "b" * 64},
            {"migrations": 1},
            {"key": "unknown"},
            {"reply": "OK 8 0 0 72 3"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.write(2, **bad)
                self.replay()


class Batches(unittest.TestCase):
    def check(self, root):
        from bench.remaining.batch import next_block

        return next_block(root, ["test"], ["one"], 6 << 20)

    def test_stop_boundaries(self):
        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            self.assertEqual(self.check(base), (base / "1", 1, "blank", range(100)))
            p = base / "1" / "blank-000.partial"
            p.touch()
            with self.assertRaisesRegex(ValueError, "incomplete pass"):
                self.check(base)
            p.unlink()
            for fn, reason in (
                ("blank-001.jsonl", "nonconsecutive"),
                ("blank-000.jsonl", "interrupted"),
                ("development-000.jsonl", "future"),
            ):
                p = base / "1" / fn
                p.touch()
                with self.assertRaisesRegex(ValueError, reason):
                    self.check(base)
                p.unlink()
            with self.assertRaisesRegex(ValueError, "buffer cap"):
                from bench.remaining.batch import next_block

                next_block(base, ["test"], ["one"], 34 << 20)

    def test_double_after_rejection(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as t:
            base = Path(t)
            for n in (1, 2):
                d = base / str(n)
                d.mkdir()
                for stage, count in (("blank", 100), ("calibration", 30)):
                    for i in range(count):
                        (d / f"{stage}-{i:03}.jsonl").touch()
            with (
                patch("bench.remaining.batch.replay", return_value=[]),
                patch(
                    "bench.remaining.batch.decide",
                    side_effect=[{"passed": False}, {"passed": True}],
                ),
            ):
                self.assertEqual(
                    self.check(base), (base / "2", 2, "development", range(5))
                )
            (base / "1" / "development-000.jsonl").touch()
            with (
                patch("bench.remaining.batch.replay", return_value=[]),
                patch("bench.remaining.batch.decide", return_value={"passed": False}),
                self.assertRaisesRegex(ValueError, "uncalibrated"),
            ):
                self.check(base)


class Exports(unittest.TestCase):
    def test_batch_to_call(self):
        from bench.remaining.export import aggregate

        rows = [(i, i * 20, 100 + i) for i in range(1, 31)]
        _, midpoint, p95, peak = aggregate(rows, 30, 2, 1024)
        self.assertEqual((midpoint, p95, peak), (155, 290, 130))

    def test_duplicate_or_invalid(self):
        from bench.remaining.export import aggregate

        for bad in [(1, 4, 2), (2, 0, 3), (2, -1, 42), (2, 5, -4)]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                aggregate([(1, 8, 5), bad], 2, 1, 4)
