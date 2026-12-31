"""Controls for the exact thresholds, pinned data split and recorded sample order."""

from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from bench.calibration import decide, median2
from bench.development import EXTENDED, RATTLE, NATIVE, locked_inputs, pass_count, pin, plan, programs, replay
from bench.measure import check_gate
from bench.requests import digest


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.keys = ["fast", "other"]
        self.files = ["a", "b"]
        self.rows = []
        for key in self.keys:
            for family in self.files:
                ns = 1000000 if (key, family) == ("fast", "b") else 2000000
                self.rows.extend([("WARM", key, family, ns)] * 30)
            for mode in ("CLOCK_PAIR", "BLANK"):
                self.rows.extend([(mode, key, "a", 100)] * 100)

    def check(self):
        return decide(self.rows, self.keys, self.files)

    def test_baseline(self):
        self.assertEqual(median2([5, 1, 2, 8]), 7)
        self.assertEqual(self.check()["baseline2"], 2000000)
        self.assertTrue(self.check()["passed"])

    def test_nearest_rank_and_strict_limit(self):
        self.rows[-5:] = [("BLANK", "other", "b", 5000)] * 5
        self.assertTrue(self.check()["passed"])
        self.rows[-6] = ("BLANK", "other", "b", 5000)
        self.assertFalse(self.check()["passed"])

    def test_pairwise_limit(self):
        self.rows[-200:-100] = [("CLOCK_PAIR", "other", "b", 1100)] * 100
        self.assertFalse(self.check()["passed"])
        self.rows[-200:-100] = [("CLOCK_PAIR", "other", "b", 1099)] * 100
        self.assertTrue(self.check()["passed"])

    def test_invalid_samples(self):
        for row in (("WARM", "fast", "b", 0), ("BLANK", "fast", "a", True),
                    ("BLANK", "other", "held out", 20), self.rows[0]):
            with self.assertRaises(ValueError):
                decide(self.rows + [row], self.keys, self.files)
        with self.assertRaises(ValueError):
            decide(self.rows[1:], self.keys, self.files)


class ScheduleTests(unittest.TestCase):
    def test_gate_boundaries(self):
        self.assertEqual(pass_count("blank", "development", 5), 100)
        self.assertEqual(pass_count("calibration", "development", 5), 30)
        self.assertEqual(pass_count("development", "development", 5), 5)
        self.assertEqual(pass_count("development", "development", None), 30)
        for n in (-1, 0, 31, True):
            with self.assertRaises(ValueError):
                pass_count("calibration", "calibration", n)

    def test_receipts(self):
        names = RATTLE | EXTENDED
        passed = {key: dict(binary="abc", errors={}, passed=["a", "b"]) for key in names}
        rt = {"//probe/timing:" + k: dict(binary="abc", blank_loop=["store"]) for k in RATTLE}
        native = {k: dict(binary="abc", loops={"real": [], "blank": []}) for k in EXTENDED}
        args = SimpleNamespace(qualified="q", rattle_audit="r", native_audit="n",
                               native=Path("native"), extended=True)
        receipts = dict(q=dict(mode="untimed", raw="raw", encoded="compressed", programs=passed),
                        r=dict(programs=rt), n=native)
        with patch("bench.development.load", side_effect=receipts.__getitem__), \
                patch("bench.development.digest", return_value="abc") as digest_mock:
            params = (args, ["a", "b"], "raw", "compressed")
            self.assertEqual(set(programs(*params)), names)
            for replacement in (dict(binary="abc", errors={"b": "failed"}, passed=["a"]),
                                dict(binary="abc", errors={}, passed=["a", "a"]),
                                dict(binary="wrong", errors={}, passed=["a", "b"])):
                with patch.dict(passed, {"apple-gcc": replacement}):
                    with self.assertRaises(ValueError):
                        programs(*params)
            digest_mock.return_value = "changed"
            with self.assertRaises(ValueError):
                programs(*params)
            digest_mock.return_value = "abc"
            native.pop("compcol-rustc")
            with self.assertRaises(ValueError):
                programs(*params)

    def test_partition(self):
        dev, files, _, _, _ = locked_inputs()
        self.assertEqual((len(dev), len(files)), (33, 55))
        keys = RATTLE | NATIVE
        for stage in ("calibration", "development"):
            order = list(plan(stage, 0, "11" * 32, dev, keys))
            self.assertCountEqual([f for f, _, _ in order], dev)
            self.assertEqual(order, list(plan(stage, 0, "11" * 32, dev, reversed(sorted(keys)))))
            for _, _, group in order:
                self.assertCountEqual(group, keys)
        with self.assertRaises(ValueError):
            list(plan("final", 0, "11" * 32, dev, keys))

    def test_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = folder / "development-000.jsonl"
            seed = "00" * 32
            order = [["a", "WARM", ["k"]]]
            from json import dumps
            header = dict(seed=seed, stage="development", index=0, count=1, order=order)
            row = dict(family="a", key="k", mode="WARM", ns=100)
            good = dumps(header) + "\n" + dumps(row) + "\n"
            args = (folder, "development", 1, 1, ["a"], ["k"])
            path.write_text(good)
            checksum = path.with_suffix(".sha256")
            checksum.write_text(digest(path) + "\n")
            self.assertEqual(list(replay(*args)), [("WARM", "k", "a", 100)])
            path.write_text(good.replace("100", "101"))
            with self.assertRaisesRegex(ValueError, "changed measurement"):
                list(replay(*args))
            for bad in (good + good, good.replace('"family": "a"', '"family": "x"'),
                        dumps(header) + "\n"):
                path.write_text(bad)
                checksum.write_text(digest(path) + "\n")
                with self.assertRaises((ValueError, RuntimeError)):
                    list(replay(*args))

    def test_refuse_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "run.json"
            pin(path, {"hash": "a"})
            pin(path, {"hash": "a"})
            with self.assertRaises(ValueError):
                pin(path, {"hash": "b"})
        with patch.dict("os.environ", {"COORD_GATE_ACTIVE": ""}):
            with self.assertRaises(RuntimeError):
                check_gate()
