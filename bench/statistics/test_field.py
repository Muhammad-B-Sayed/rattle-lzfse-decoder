"""Adversarial checks of full field identity, using artificial measurements only."""

from copy import deepcopy
from hashlib import sha256
import unittest

from bench.native import build
from bench.native.panel import ENGINES, EXTENDED, FIELD, NATIVE, RATTLE, engine
from bench.statistics.development import describe
from bench.statistics.field import fingerprint, score_locked, selection
from bench.statistics.score import N


def digest(name):
    return sha256(name.encode()).hexdigest()


class Field(unittest.TestCase):
    def setUp(self):
        self.pool = [f"f{i}" for i in range(55)]
        self.final = self.pool[-11:]
        self.files = dict.fromkeys(self.final, 1)
        self.keys = RATTLE | FIELD
        programs = {name: digest(name) for name in self.keys}
        self.run = dict(programs=programs, families=self.pool[:33], split=digest("split"),
                        raw=digest("raw"), encoded=digest("encoded"))
        self.recheck = dict(mode="untimed", raw=digest("raw"), encoded=digest("encoded"),
                            programs={k: dict(binary=h, passed=self.pool, errors={})
                                      for k, h in programs.items()})
        self.chosen = {g: min(k for k in programs if engine(k) == g) for g in ("rattle", *ENGINES)}
        self.report = dict(stage="development", files=self.pool[:33], builds=programs.copy(),
                           calibration={"passed": True}, chosen=self.chosen, run_sha256=digest("run"))
        self.lock = self.select()
        self.expected = fingerprint(self.lock)

    def select(self):
        return selection(self.run, self.report, self.recheck, self.pool, self.final)

    def observations(self):
        for r in range(N):
            for f in self.files:
                for family, k in self.chosen.items():
                    yield r, f, k, digest(k), 1, 100 if family == "rattle" else 120

    def test_inventory_and_aliases(self):
        self.assertEqual((len(NATIVE), len(EXTENDED), len(FIELD), len(ENGINES)), (12, 19, 27, 9))
        for extended, field, want in [(False, False, NATIVE), (True, False, EXTENDED),
                                      (False, True, FIELD)]:
            tasks = list(build.configurations(extended, field))
            names = set()
            for src, cc, status in tasks:
                if status is None:
                    self.assertTrue(build.cargo_lock(src).is_file())
                    name = "nabil-comments" if src == "nabil" else src
                    names.add(name + ("-" + cc if cc else "") + "-rustc")
                else:
                    names.add(src + ("-status" if status else "") + "-" + cc)
            self.assertEqual(names, want)
            self.assertEqual(len(tasks), len(names))
        self.assertEqual(engine("ferro1-rustc"), "ferrosys")
        self.assertEqual(engine("nabil-comments-rustc"), "lzfse_rust")
        self.assertEqual(engine("crushhead-clang-rustc"), "crush")
        self.assertEqual(engine("kerhead-rustc"), "keramics")
        with self.assertRaises(ValueError):
            engine("crush-unknown")
        rows = (("WARM", k, "file", 50 if k == "crushhead-gcc" else 100)
                for k in self.keys for _ in range(30))
        result = describe(rows, self.keys, {"file": {"raw": 100}}, 1, True)
        self.assertEqual(result["chosen"], {**self.chosen, "crush": "crushhead-gcc"})

    def test_validated_samples(self):
        result = score_locked(self.lock, self.expected, self.files, self.observations())
        self.assertTrue(result["field_win"])
        self.assertEqual(set(result["passes"]), set(ENGINES))

    def test_preselection(self):
        for key in ("avx512", "seven-gcc", "crushhead-clang-rustc", "ferro1-rustc"):
            report = deepcopy(self.report)
            del report["builds"][key]
            with self.assertRaisesRegex(ValueError, "incomplete"):
                selection(self.run, report, self.recheck, self.pool, self.final)
        for change in ({"passed": self.pool[1:]}, {"errors": {"f3": "failure"}}, {"binary": digest("bad")}):
            bad = deepcopy(self.recheck)
            bad["programs"][self.chosen["ferrosys"]].update(change)
            with self.assertRaisesRegex(ValueError, "recheck"):
                selection(self.run, self.report, bad, self.pool, self.final)
        self.report["stage"] = "calibration"
        with self.assertRaises(ValueError):
            self.select()

    def test_replacement_and_late_entry(self):
        for key in ("rust-rustc", "unknown-rustc"):
            self.chosen["crush"] = key
            with self.assertRaises(ValueError):
                self.select()
        del self.chosen["crush"]
        with self.assertRaisesRegex(ValueError, "selected engines"):
            self.select()

    def test_lock_and_observation_binding(self):
        bad = deepcopy(self.lock)
        bad["programs"]["ferrosys"]["binary"] = digest("changed")
        with self.assertRaisesRegex(ValueError, "field lock"):
            score_locked(bad, self.expected, self.files, ())
        wrong = self.files.copy()
        wrong["f1"] = wrong.pop(self.final[0])
        with self.assertRaisesRegex(ValueError, "final families"):
            score_locked(self.lock, self.expected, wrong, ())
        for key, binary in (("ferro2-rustc", digest("ferro2-rustc")),
                            (self.chosen["crush"], digest("changed")), ("new", digest("new"))):
            with self.assertRaisesRegex(ValueError, "executable"):
                score_locked(self.lock, self.expected, self.files, [(0, self.final[0], key, binary, 1, 100)])
