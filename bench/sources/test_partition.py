"""Exercise the split on invented IDs without assigning any corpus files."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from bench.sources.partition import COUNTS, SPLITS, assign, parse_seed
from bench.sources.verify import locked_json


class TestPartition(unittest.TestCase):
    def setUp(self):
        self.inputs = []
        self.records = {}
        for group, counts in COUNTS.items():
            for i in range(sum(counts)):
                key = group + str(i)
                self.inputs.append(dict(family=key, **{"class": group},
                                        output={"sha256": "file-" + key, "bytes": 2**21},
                                        artifact={"sha256": "source-" + key}))
                self.records[key] = dict(raw_bytes=2**21, raw_sha256="file-" + key,
                                         sha256="stream-" + key, blocks={"bvx2": 1, "bvx$": 1})
        self.seed = bytes(range(32))

    def test_split(self):
        parts = assign(self.inputs, self.records, self.seed)
        self.assertEqual(parts, assign(self.inputs[::-1], self.records, self.seed))
        self.assertNotEqual(parts, assign(self.inputs, self.records, self.seed[::-1]))
        self.assertEqual([len(parts[p]) for p in SPLITS], [33, 11, 11])
        self.assertEqual(set().union(*parts.values()), {e["family"] for e in self.inputs})
        for group, counts in COUNTS.items():
            found = tuple(sum(f.startswith(group) for f in parts[p]) for p in SPLITS)
            self.assertEqual(found, counts)

    def test_short_seed_and_incomplete_input(self):
        with self.assertRaisesRegex(ValueError, "32-byte"):
            assign(self.inputs, self.records, b"bad")
        with self.assertRaisesRegex(ValueError, "number"):
            assign(self.inputs[:-1], self.records, self.seed)

    def test_family_or_bytes_cannot_be_reused(self):
        for item in ("family", "output", "artifact"):
            with self.subTest(item=item):
                bad = [dict(e) for e in self.inputs]
                bad[0][item] = bad[-1][item]
                with self.assertRaisesRegex(ValueError, "duplicate"):
                    assign(bad, self.records, self.seed)

    def test_seed_syntax(self):
        data = self.seed.hex().encode()
        self.assertEqual(parse_seed(data), self.seed)
        self.assertEqual(parse_seed(data + b"\n"), self.seed)
        for bad in (data.upper(), b" " + data, data + b"\r\n", data + b"\n\n",
                    data[:32] + b" " + data[32:], data[:-1], data + b"aa"):
            with self.assertRaises(ValueError):
                parse_seed(bad)

    def test_require_complete_apple_pool(self):
        invalid = dict(self.records)
        first = self.inputs[0]["family"]
        invalid.pop(first)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            assign(self.inputs, invalid, self.seed)
        for blocks in ({"bvx2": 0, "bvx$": 1}, {"bvx2": 2, "bvx$": 0}):
            invalid[first] = dict(self.records[first], blocks=blocks)
            with self.assertRaisesRegex(ValueError, "ineligible"):
                assign(self.inputs, invalid, self.seed)
        for n in (2**21 - 1, 6 * 2**20 + 1):
            self.inputs[0]["output"]["bytes"] = n
            invalid[first] = dict(self.records[first], raw_bytes=n)
            with self.assertRaisesRegex(ValueError, "size"):
                assign(self.inputs, invalid, self.seed)

    def test_modified_manifest(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "manifest.json")
            path.write_bytes(b"{}")
            digest = sha256(b"{}").hexdigest()
            path.with_suffix(".sha256").write_text(f"{digest}  manifest.json\n")
            self.assertEqual(locked_json(path), ({}, digest))
            path.write_bytes(b"{ }")
            with self.assertRaisesRegex(ValueError, "changed"):
                locked_json(path)
