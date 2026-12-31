"""Synthetic checks only. No release selection or real reserved results."""

import unittest
from copy import deepcopy
from dataclasses import replace
from hashlib import sha256

from bench.remaining.field import ANCILLARY
from bench.remaining.roster import (
    GROUPS,
    RIVALS,
    Observation,
    check_pool,
    check_roster,
    score_review_copy,
    verify_replay,
)
from bench.statistics.field import fingerprint
from bench.statistics.score import N, radius, score


def h(name):
    return sha256(name.encode()).hexdigest()


def inventory():
    return {
        "groups": dict(GROUPS),
        "programs": {k: h(k) for k in GROUPS},
        "support_files": {k: h(k) for k in ANCILLARY},
        "families": [f"input-{i}" for i in range(33)],
    }


def choice():
    return {family: key for key, family in sorted(GROUPS.items())}


class Intake(unittest.TestCase):
    def setUp(self):
        self.inv = inventory()
        self.chosen = choice()
        self.pool = [f"input-{i}" for i in range(55)]
        self.raw, self.encoded = h("raw"), h("encoded")
        self.summary = {
            "chosen": self.chosen,
            "observations": 67320,
            "builds": dict.fromkeys(GROUPS),
        }
        self.replay = {
            "chosen": self.chosen.copy(),
            "programs": 68,
            "GB_s": dict.fromkeys(GROUPS),
        }
        self.recheck = {
            "raw": self.raw,
            "encoded": self.encoded,
            "mode": "untimed",
            "programs": {
                k: {"binary": h(k), "errors": {}, "passed": list(self.pool)}
                for k in self.chosen.values()
            },
        }

    def validate(self):
        verify_replay(
            self.inv,
            self.summary,
            self.replay,
            self.recheck,
            self.pool,
            self.raw,
            self.encoded,
        )

    def test_all_families(self):
        self.validate()
        self.assertEqual(len(GROUPS), 68)
        self.assertEqual(len(RIVALS), 32)
        self.assertNotIn("orbis-gcc", GROUPS)
        self.assertIn("orbis-relaxed-gcc", GROUPS)
        self.assertEqual(GROUPS["apfs-go"], GROUPS["apfs3-go"])

    def test_missing_unselected_configuration(self):
        for key in GROUPS:
            bad = deepcopy(self.inv)
            del bad["programs"][key], bad["groups"][key]
            with self.assertRaisesRegex(ValueError, "roster"):
                check_roster(bad)

    def test_repeated_and_substituted_programs(self):
        self.inv["programs"]["ios-gcc"] = self.inv["programs"]["ios-clang"]
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.validate()
        self.inv = inventory()
        self.inv["groups"]["ios-clang"] = "Apple"
        with self.assertRaisesRegex(ValueError, "roster"):
            self.validate()

    def test_library_missing(self):
        for key in ANCILLARY:
            bad = deepcopy(self.inv)
            del bad["support_files"][key]
            with self.assertRaisesRegex(ValueError, "support"):
                check_roster(bad)

    def test_replay_selects_different_binary(self):
        self.replay["chosen"]["crush"] = "crush-clang"
        with self.assertRaisesRegex(ValueError, "replay"):
            self.validate()

    def test_recheck_must_cover_every_file(self):
        k = self.chosen["Machlator"]
        self.recheck["programs"][k]["passed"][-1] = self.pool[0]
        with self.assertRaisesRegex(ValueError, "incomplete qualification"):
            self.validate()
        with self.assertRaisesRegex(ValueError, "pool"):
            check_pool(
                self.recheck, self.inv["programs"], self.pool, self.raw, self.encoded
            )


class ExpandedScore(unittest.TestCase):
    def setUp(self):
        self.plan = {
            "inventory": inventory(),
            "chosen": choice(),
            "files": {f"f{i}": 2 for i in range(11)},
        }
        self.identity = fingerprint(self.plan)
        self.support = fingerprint(self.plan["inventory"]["support_files"])

    def samples(self, winning=N):
        for index in range(N):
            for f, calls in self.plan["files"].items():
                for engine, k in self.plan["chosen"].items():
                    ns = 100 if engine == "rattle" else 120
                    if engine == "Machlator" and index >= winning:
                        ns = 100
                    yield Observation(index, f, k, h(k), self.support, calls, ns)

    def test_exact_boundary(self):
        minimum = N // 2 + radius(len(RIVALS)) + 1
        self.assertEqual(minimum, 50)
        for wins in (minimum - 1, minimum):
            scored = score_review_copy(self.plan, self.identity, self.samples(wins))
            self.assertEqual(scored["field_win"], wins == minimum)
            self.assertEqual(scored["wins"]["joint"][101], wins)
            self.assertEqual(scored["wins"]["joint"][120], 0)

    def test_missing_rival_even_if_consistent(self):
        omit = self.plan["chosen"]["Machlator"]
        rows = (r for r in self.samples() if r.key != omit)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            score_review_copy(self.plan, self.identity, rows)
        del self.plan["chosen"]["Machlator"]
        with self.assertRaisesRegex(ValueError, "selected roster"):
            score_review_copy(self.plan, fingerprint(self.plan), self.samples())

    def test_changed_library_or_measurement(self):
        row = next(self.samples())
        for bad in (
            replace(row, binary=h("other")),
            replace(row, support=h("changed")),
            replace(row, key="orbis-gcc"),
            replace(row, calls=1),
            replace(row, ns=0),
        ):
            with self.assertRaises(ValueError):
                score_review_copy(self.plan, self.identity, [bad])
        self.plan["inventory"]["support_files"]["bin/mach.jar"] = h("swapped")
        with self.assertRaisesRegex(ValueError, "review copy"):
            score_review_copy(self.plan, self.identity, self.samples())

    def test_original_guard_is_still_strict(self):
        with self.assertRaisesRegex(ValueError, "competitor"):
            score(self.plan["files"], RIVALS, [])
