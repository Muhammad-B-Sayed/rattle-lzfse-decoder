"""Artificial cases only. No timing, file contents or candidate selection."""

import unittest

from bench.statistics.score import N, radius, score

FILES = {f"family-{i}": i + 1 for i in range(11)}
RIVALS = ("apple", "lzfse_rust", "crush", "zazz", "ferrosys", "compcol", "ex", "keramics", "seven")


def rows(pair, baseline=100):
    for r in range(N):
        for f, count in FILES.items():
            apple, rust = pair(r, f)
            yield r, f, "rattle", count, baseline * count
            for engine in RIVALS:
                yield r, f, engine, count, (apple if engine == "apple" else rust) * count


class Decision(unittest.TestCase):
    def test_strict_thresholds(self):
        result = score(FILES, RIVALS, rows(lambda r, f: (101, 102)))
        self.assertEqual(result["wins"]["apple"][101], 0)
        self.assertEqual(result["threshold_hundredths"]["lzfse_rust"], 101)
        self.assertFalse(result["field_win"])

    def test_joint_boundary(self):
        minimum = N // 2 + radius(len(RIVALS)) + 1
        self.assertEqual(radius(5), 15)
        self.assertEqual(minimum, 49)
        for wins in (minimum - 1, minimum):
            result = score(FILES, RIVALS, rows(lambda r, f: (110, 120) if r < wins else (100, 100)))
            self.assertEqual(result["field_win"], wins == minimum)

    def test_different_winning_passes(self):
        # Rotate which rival ties. Every rival loses most passes.
        rivals = RIVALS
        data = ((r, f, e, n, n * (100 if e in ("rattle", rivals[r % len(rivals)]) else 110))
                for r in range(N) for f, n in FILES.items() for e in ("rattle", *rivals))
        result = score(FILES, rivals, data)
        self.assertEqual(result["wins"]["joint"][101], 0)
        for e in rivals:
            self.assertGreater(result["lower_chance"][e][101], 0.5)
        self.assertFalse(result["field_win"])

    def test_large_loss_blocks_win(self):
        result = score(FILES, RIVALS, rows(lambda r, f: (105 if r else 1, 110)))
        self.assertGreater(result["lower_chance"]["joint"][101], 0.5)
        self.assertLess(result["geometric_mean"]["apple"], 1)
        self.assertFalse(result["field_win"])

    def test_frequent_margin_must_also_clear_the_mean(self):
        # One opponent clears 1.01 on 50 passes. Its overall ratio is 1.000667...
        data = rows(lambda r, f: (101001 if r < 50 else 96800, 120000), baseline=100000)
        result = score(FILES, RIVALS, data)
        self.assertEqual(result["wins"]["joint"][101], 50)
        self.assertGreater(result["lower_chance"]["joint"][101], 0.5)
        self.assertGreater(result["geometric_mean"]["apple"], 1)
        self.assertLess(result["geometric_mean"]["apple"], 1.01)
        self.assertEqual(result["threshold_hundredths"]["apple"], 100)
        self.assertEqual(result["threshold_hundredths"]["joint"], 100)
        self.assertFalse(result["field_win"])

    def test_mean_at_threshold_is_a_tie(self):
        # Relative to 1.01, 56 factors of 2 and 8 factors of 1/128
        # cancel exactly, while the strict pass count still qualifies.
        data = rows(lambda r, f: (25856 if r < 56 else 101, 16000), baseline=12800)
        result = score(FILES, RIVALS, data)
        self.assertGreater(result["lower_chance"]["joint"][101], 0.5)
        self.assertAlmostEqual(result["geometric_mean"]["apple"], 1.01)
        self.assertFalse(result["field_win"])

    def test_equal_family_weights(self):
        result = score(FILES, RIVALS, rows(lambda r, f: (200 if f == "family-0" else 100, 150)))
        self.assertAlmostEqual(result["geometric_mean"]["apple"], 2**(1/11))
        self.assertAlmostEqual(result["geometric_mean"]["lzfse_rust"], 1.5)

    def test_complete_subset_is_not_a_field(self):
        for missing in RIVALS:
            subset = tuple(k for k in RIVALS if k != missing)
            data = (row for row in rows(lambda r, f: (110, 120)) if row[2] != missing)
            with self.assertRaisesRegex(ValueError, "competitor"):
                score(FILES, subset, data)
        for names in [(*RIVALS, "apple"), (*RIVALS, "unknown"),
                      tuple("rust" if k == "lzfse_rust" else k for k in RIVALS)]:
            with self.assertRaisesRegex(ValueError, "competitor"):
                score(FILES, names, ())

    def test_reject_incomplete_or_invalid_inventory(self):
        data = list(rows(lambda r, f: (110, 120)))
        with self.assertRaisesRegex(ValueError, "inventory"):
            score(dict(list(FILES.items())[:-1]), RIVALS, data)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            score(FILES, RIVALS, data[:-1])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            score(FILES, RIVALS, data + data[:1])
        for value in (0, -1, None, True, 0.1):
            with self.assertRaisesRegex(ValueError, "bad observation"):
                score(FILES, RIVALS, [(*data[0][:-1], value)])
        with self.assertRaisesRegex(ValueError, "bad observation"):
            score(FILES, RIVALS, [(*data[0][:3], 2, 123)])
        for engines in (("apple",), ("rust",), ("rust", "apple", "apple"), ("rust", "apple", "joint")):
            with self.assertRaisesRegex(ValueError, "competitor"):
                score(FILES, engines, data)
