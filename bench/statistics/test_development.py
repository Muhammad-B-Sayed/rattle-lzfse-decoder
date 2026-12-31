import unittest

from bench.statistics.development import describe


class DevelopmentTests(unittest.TestCase):
    def setUp(self):
        self.keys = ["avx512", "avx2", "apple-gcc", "crush-clang-rustc", "crushhead-clang"]
        self.files = {"large": {"raw": 10000}, "small": {"raw": 100}}
        self.rows = [("WARM", k, f, v["raw"] * i) for k in self.keys
                     for f, v in self.files.items() for i in range(1, 31)]

    def test_calibration_is_separate(self):
        data = describe(self.rows, self.keys, self.files, 2, False)
        self.assertNotIn("chosen", data)
        record = data["builds"]["avx2"]["files"]["small"]
        self.assertEqual(record["call_median_ns"], 775)
        self.assertEqual(record["batch_p95_ns"], 2900)

    def test_selection(self):
        data = describe(self.rows, self.keys, self.files, 2, True)
        self.assertEqual(data["chosen"], {"rattle": "avx2", "apple": "apple-gcc",
                                          "crush": "crush-clang-rustc"})
        self.rows[0] = ("WARM", "avx512", "large", 9999)
        self.assertEqual(describe(self.rows, self.keys, self.files, 2, True)["chosen"]["rattle"],
                         "avx512")

    def test_incomplete_or_bad(self):
        for rows in (self.rows[1:], self.rows + [self.rows[0]],
                     self.rows + [("BLANK", "avx2", "large", 10)]):
            with self.assertRaises(ValueError):
                describe(rows, self.keys, self.files, 2, True)
