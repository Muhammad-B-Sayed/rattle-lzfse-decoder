import itertools
import unittest
from collections import defaultdict

from bench.remaining.noise import PAIRS, schedule, summary


class Controls(unittest.TestCase):
    def test_counterbalance(self):
        s = list(schedule(["x", "y"], ["left", "right"], "32" * 32))
        self.assertEqual(s, list(schedule(["y", "x"], ["right", "left"], "32" * 32)))
        orders = defaultdict(list)
        for i, f, k, order in s:
            self.assertEqual(i, len(orders[f, k]))
            orders[f, k].append(order)
        self.assertEqual(len(orders), 4)
        for pair in orders.values():
            self.assertEqual(len(pair), PAIRS)
            self.assertEqual(pair.count("AB"), PAIRS // 2)
            self.assertTrue(all(a != b for a, b in itertools.pairwise(pair)))

    def test_label_and_order_differ(self):
        slots = {
            "A": [110, 100] * 12,
            "B": [100, 110] * 12,
            "first": [110] * 24,
            "second": [100] * 24,
        }
        report = summary({"f": slots})["comparisons"]
        self.assertTrue(report["label"]["median"]["pass"])
        self.assertFalse(report["order"]["p95"]["pass"])
        slots["B"].pop()
        with self.assertRaises(ValueError):
            summary({"f": slots})

    def test_slow_tail(self):
        a = [100] * 24
        b = [100] * 22 + [112, 117]
        result = summary({"f": {"A": a, "B": b, "first": a, "second": b}})[
            "comparisons"
        ]
        self.assertTrue(result["label"]["median"]["pass"])
        self.assertFalse(result["label"]["p95"]["pass"])
