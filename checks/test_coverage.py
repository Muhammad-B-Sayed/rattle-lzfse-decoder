"""Negative controls for the FSE memory checks and combined correctness record."""

from io import BytesIO
import json
from pathlib import Path
import struct
import tempfile
import unittest

from checks import complete
from checks import command_faults
from checks.window_faults import FAULTS
from checks.short_fse import snapshots
from checks.ordered_cases import counts as expected_counts, ordered
from checks.command_audit import CODE
from oracle.phase4.protocol import Mismatch, check


class PairedCopies(unittest.TestCase):
    def test_boundaries(self):
        samples = {s.name: s for s in snapshots()}
        self.assertEqual(len(samples), 62)
        for version in (1, 2):
            for i in range(3):
                small = samples[f"short.v{version}.0.1.{31+i}.16"]
                large = samples[f"wide.v{version}.{36+i}"]
                self.assertEqual((small.hits32, small.hits64), (i, 0))
                self.assertEqual((large.hits32, large.hits64), (0, int(i > 0)))
                self.assertEqual(len(small.output) - 80, 31 + i)
                self.assertEqual(len(large.output) - 83, 63 + i)
                for sample in (small, large):
                    for fill in (0x55, 0xaa):
                        for spare in (0, 64):
                            item = sample.request(fill, spare)
                            self.assertEqual(item.request.fill, fill)
                            self.assertEqual(item.request.capacity, len(sample.output) + spare)
                            self.assertEqual(item.expectations()[0].output, sample.output)

    def test_literal_and_match_limits(self):
        rows = {s.name: s for s in snapshots()}
        for v in (1, 2):
            for l, m, h32, h64 in ((16, 24, 1, 0), (17, 24, 0, 0), (3, 64, 0, 2), (3, 65, 0, 0)):
                sample = rows[f"edge.v{v}.{l}.{m}"]
                self.assertEqual((sample.hits32, sample.hits64), (h32, h64))
                self.assertEqual(len(sample.output), 80 + 2 * (l + m))
                self.assertEqual(sample.request(0x55, 64).expectations()[0].output, sample.output)

    def test_overlapping_snapshots(self):
        samples = {s.name: s for s in snapshots()}
        for v in (1, 2):
            for width, distance, count in ((32, 17, 16), (64, 33, 8)):
                for length in (0, 3):
                    prefix = f"overlap.v{v}.{width}.{length}."
                    for m in (distance, distance + 1):
                        sample = samples[prefix + str(m)]
                        self.assertEqual(len(sample.output), 80 + count * (length + m))
                        self.assertEqual(sample.hits32 > 0, m == distance and width == 32)
                        self.assertEqual(sample.hits64 > 0, m == distance and width == 64)
                        self.assertEqual(sample.output[80:80+length], bytes(range(128, 128+length)))
                        self.assertEqual(sample.request(0xaa, 64).expectations()[0].output, sample.output)

    def test_first_byte_past_end(self):
        samples = {s.name: s for s in snapshots()}
        for name in ("wide.v1.36", "short.v2.0.1.31.16"):
            sample = samples[name]
            item = sample.request(0x55, 64)
            q = item.request
            guard = bytes([q.guard]) * 64
            start = (struct.pack("<4sIBB", b"LP4R", 1, q.src, q.dst)
                     + f"OK {len(sample.output)}\n".encode()
                     + guard + sample.stream + guard + guard + sample.output)
            response = bytearray(start + bytes([q.fill]) * 64 + guard)
            check(BytesIO(response), q, item.expectations())
            response[len(start)] ^= 1
            with self.assertRaisesRegex(Mismatch, "suffix"):
                check(BytesIO(response), q, item.expectations())

    def test_store_counts(self):
        addresses = {"fse": {"match32": [["10"]], "match64": [["20"]]},
                     "lzvn": {"match32": [["30"]], "match64": [["40"]]},
                     "returned": {"match32": [["50"]], "match64": [["60"]]}}
        files, report = {}, dict(apple=158, malformed=96, programs={})
        rejected = [s.name for s in snapshots() if s.hits32 or s.hits64]
        report["control"] = dict(prior_calls=1707, rejected=rejected)
        for variant in ("scalar", "avx2", "avx512"):
            files["//probe:" + variant] = dict(binary=variant, short_transfers=addresses,
                                                 sites={CODE: [112, 128, 144, 160]})
            entry = dict(binary=variant, calls=1016)
            if variant != "scalar":
                entry["counts"] = {s.name: list(expected_counts(s)) for s in list(snapshots()) + ordered()}
                entry["stores"] = list(range(16, 161, 16))
                entry["lzvn"] = [0, 0, 1, 1] + [0] * 6
            report["programs"][variant] = entry
        complete.paired_report(files, report)
        report["control"]["rejected"] = rejected[1:]
        with self.assertRaisesRegex(ValueError, "fault evidence"):
            complete.paired_report(files, report)
        report["control"]["rejected"] = rejected
        entry = report["programs"]["avx512"]
        for key, bad in (("binary", "scalar"), ("calls", 247), ("lzvn", [0]*4), ("stores", [32, 16, 48, 64])):
            with self.subTest(key=key), self.assertRaises(ValueError):
                current = entry[key]
                entry[key] = bad
                try:
                    complete.paired_report(files, report)
                finally:
                    entry[key] = current
        for name, i in (("wide.v2.37", 1), ("short.v1.0.1.32.16", 0), ("wide.v1.36", 2),
                        ("v1.m33.d32.repeat1.short0", 8), ("v2.m65.d33.repeat1.short1", 9)):
            counts = entry["counts"][name]
            counts[i] ^= 1
            with self.assertRaisesRegex(ValueError, "paired stores"):
                complete.paired_report(files, report)
            counts[i] ^= 1


class CombinedEvidence(unittest.TestCase):
    def test_command_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "revision").write_text("rev\n")
            checks = [dict(name=f[0], ok=True) for f in command_faults.changes]
            self.assertEqual(len(checks), 13)
            for name in [item["name"] for item in checks] + ["baseline", "restored"]:
                (folder / (name + ".log")).write_text("test log")
            report = dict(checks=checks, restored=True, files=command_faults.digest(Path("lmd")))

            def verify(**changes):
                (folder / "summary.json").write_text(json.dumps(report | changes))
                return complete.coverage(folder, "commands", "rev")

            self.assertEqual(verify()["rejected"], sorted(complete.COMMAND_FAULTS))
            for i in range(len(checks)):
                with self.subTest(i=i), self.assertRaisesRegex(ValueError, "incomplete"):
                    verify(checks=checks[:i] + checks[i+1:])
            for change in [dict(restored=False), dict(checks=checks + checks[:1]),
                           dict(checks=[checks[0] | dict(ok=False)] + checks[1:]), dict(files={})]:
                with self.assertRaises(ValueError):
                    verify(**change)
            (folder / "restored.log").write_text("")
            with self.assertRaisesRegex(ValueError, "empty command log"):
                verify()

    def test_joint_program_and_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "revision").write_text("rev\n")
            for tag in ("avx2", "avx512"):
                folder = root / tag
                folder.mkdir()
                (folder / "revision").write_text("rev\n")
                probe, cli = folder / "wrong-probe", folder / ("wrong-" + tag)
                probe.write_bytes(b"probe")
                cli.write_bytes(b"file")
                complete.write(folder / "probe-rejection.json",
                               dict(revision="rev", binary=complete.digest(probe),
                                    failure="period.65536.v1: prefix at call 1"))
                rows = [dict(candidate=complete.digest(cli), revision="rev", dirty=False),
                        dict(trial="past.65536.0.v1/decode", failure="bytes byte=65536"),
                        dict(summary=dict(mismatches=1))]
                (folder / "rejection.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            self.assertEqual(set(complete.coverage(root, "joint", "rev")), {"avx2", "avx512"})
            probe = root / "avx2/wrong-probe"
            probe.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "avx2: wrong joint"):
                complete.coverage(root, "joint", "rev")
            probe.write_bytes(b"probe")
            report = root / "avx512/rejection.jsonl"
            report.write_text(report.read_text().replace("byte=65536", "byte=65535"))
            with self.assertRaisesRegex(ValueError, "avx512: wrong joint"):
                complete.coverage(root, "joint", "rev")

    def test_full_record_requires_proofs_and_fresh_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "baseline").mkdir()
            for folder in (root, root / "baseline"):
                (folder / "revision").write_text("rev\n")
            files = {name: dict(binary=name) for name in complete.PROGRAMS | complete.COMPARISONS.keys()}
            proofs = ["capacity", "fastclaims", "format/claims"]
            swap = ["real-scalar", "linkage", 0]
            path = root / "actions.json"
            for standalone, rejection in [(proofs[:-1], swap), (proofs, [])]:
                path.write_text(json.dumps(dict(programs=files, comparisons={}, standalone=standalone,
                                                swap=dict(rejection=rejection))))
                with self.assertRaisesRegex(ValueError, "standalone proofs or processor swap"):
                    complete.coverage(root, "full", "rev")
            header = dict(revision="rev", candidate="//cli:reference", dirty=False)
            for change in [dict(revision="old"), dict(candidate="other"), dict(dirty=True), {}]:
                (root / "baseline/reference.jsonl").write_text(json.dumps(header | change) + "\n")
                why = "report header" if change else "comparison results"
                with self.subTest(change=change), self.assertRaisesRegex(ValueError, why):
                    complete.reports(root, "rev", files)

    def test_expected_faults_are_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = {"windows": [f.name for f in FAULTS],
                     "copies": [f"{k}-{v}" for k in complete.COPY_FAULTS for v in ("avx2", "avx512")]}
            for stage, names in cases.items():
                self.assertEqual(len(names), 48 if stage == "windows" else 30)
                folder = root / stage
                folder.mkdir()
                (folder / "revision").write_text("rev\n")
                report = folder / "rejections.jsonl" if stage == "windows" else root / "copies.log"
                for missing in names:
                    report.write_text("".join('{"name": "' + v + '"}\n' for v in names if v != missing))
                    with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, "incomplete"):
                        complete.coverage(folder, stage, "rev")

    def test_mixed_revisions_and_changed_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            run = root / "windows"
            run.mkdir()
            rev = "a" * 40
            (run / "revision").write_text(rev + "\n")
            (root / "windows.log").write_text("passed\n")
            rows = run / "rejections.jsonl"
            records = ['{"name": "' + f.name + '"}\n' for f in FAULTS]
            rows.write_text("".join(records))
            result = complete.receipt(root, "windows", rev)
            complete.write(root / "windows.json", result)
            with self.assertRaisesRegex(ValueError, "wrong revision"):
                complete.collect(root, "b" * 40)
            with self.assertRaises(FileNotFoundError):
                complete.collect(root, rev)
            (root / "windows.log").write_text("other\n")
            with self.assertRaisesRegex(ValueError, "evidence changed"):
                complete.collect(root, rev)
            for wrong in (records[1:], records + records[:1], records[1:] + records[-1:]):
                rows.write_text("".join(wrong))
                with self.assertRaisesRegex(ValueError, "incomplete windows"):
                    complete.receipt(root, "windows", rev)
