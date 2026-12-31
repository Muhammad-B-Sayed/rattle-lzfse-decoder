"""Run with python3 -m unittest oracle.test_controls under the shared gate."""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from oracle.apple import HERE, LOCK, MANIFEST, bvx2_block_to_bvx1, classify, digest, load_lib
from oracle.cases import builtins, extra_cases, good, inventory, raw, verify_inventory, word
from oracle.checks import Mismatch, default_limit, invocations, run_trial
from oracle.framing import EOS, EXIT
from oracle.instructions import BODY_ERRORS, TABLE, evaluate
from oracle.run_diff import check_coverage, check_observations, check_phase, sparse_trace, trial_key

DOUBLE = HERE / "test_candidate.py"

# Each tuple isolates one behavior. In particular, a different error with the
# same numeric status must not pass. Labels select trials here, never in the double.
FAULTS = [
    *((("err.shift.end" if reason == "short_end" else "err.shift."+reason), command, fault, "offset")
      for reason in sorted(BODY_ERRORS) for command in ("decode", "ops")
      for fault in ("block-relative", "payload-start")),
    *(("err.remembered."+size, "decode", "zero-reuses", "exit")
      for size in ("small", "medium", "large")),
    ("err.history.literal_overrun", "decode", "skip-later-counts", "exit"),
    ("err.history.match_overrun", "decode", "skip-later-counts", "exit"),
    ("err.shift.raw_count", "decode", "skip-later-counts", "exit"),
    ("lzvn.unset.gap", "decode", "carry-gap", "exit"),
    ("err.end.4", "broken-diagnostic", "ignore-diagnostic", "exit"),
    ("one", "usage.ops.9", "ops-plus", "exit"),
    *((f"vn.replace.{form}.{reuse}", "decode", "stale-distance", "bytes")
      for form in ("small", "medium", "large") for reuse in ("short", "long", "previous")),
    ("vn.sticky", "ops", "trace-length", "record"),
    ("vn.sticky", "ops.sink", "ignore-sink", "exit"),
    ("err.end.4", "ops.sink", "mixed-sink", "stderr"),
    ("lzvn.unset.spill", "ops", "omit-prefix", "record"),
    ("lzvn.unset.reset.short", "ops", "failed-op", "record"),
    ("lzvn.unset.reset.short", "decode", "carry", "exit"),
    ("lzvn.unset.reset.previous", "decode", "carry", "exit"),
    ("vn.sticky", "decode", "clear-literal", "exit"),
    ("vn.long-sticky", "decode", "clear-nop", "exit"),
    ("vn.history", "decode", "forget-history", "exit"),
    ("vn.overlap", "decode", "snapshot", "bytes"),
    ("vn.after", "decode", "early-distance", "exit"),
    ("vn.match.271", "decode", "bias", "exit"),
    ("err.missing", "decode", "accept-missing", "exit"),
    ("err.end.4", "decode", "report:20:missing_end", "reason"),
    ("lzvn.unset.long", "decode", "report:19:far_distance", "reason"),
    ("vn.overlap", "decode", "reject-vn", "unexpected-unsupported"),
    ("vn.default.over", "decode", "ignore-limit", "exit"),
    ("vn.default.at", "ops", "small-default", "exit"),
    ("vn.prefixed3", "ops.budget.4", "ignore-limit", "exit"),
    ("err.prefixed4", "ops", "zero-offset", "offset"),
    ("one", "decode", "flip", "bytes"),
    ("one", "decode", "short", "length"),
    ("one", "decode", "extra-byte", "length"),
    ("one", "existing", "stale-tail", "length"),
    ("end", "decode", "omit-empty", "missing-output"),
    ("one", "decode", "hang", "timeout"),
    ("one", "decode", "crash", "crash"),
    ("one", "decode", "reject-raw", "unexpected-unsupported"),
    ("one", "decode", "stderr", "stderr"),
    ("one", "decode", "stdout", "stdout"),
    ("one", "budget.0", "ignore-limit", "exit"),
    ("one", "usage.11", "accept-bad-limit", "exit"),
    ("one", "hardlink", "accept-alias", "exit"),
    ("prefix-error", "same", "early-alias", "exit"),
    ("prefix-error", "decode", "partial", "unexpected-output"),
    ("prefix-error", "existing", "partial", "sentinel-changed"),
    ("prefix-error", "existing", "remove", "sentinel-changed"),
    ("prefix-error", "frames", "omit-prefix", "record"),
    ("prefix-error", "frames", "extra-frame", "record"),
    ("prefix-error", "decode", "offset", "offset"),
    ("eos.extra", "decode", "accept-trailing", "exit"),
    ("raw-span", "decode", "report:12:short_header", "reason"),
    ("v1.total", "decode", "report:14:header_size", "reason"),
    ("short.bvxn", "decode", "report:10:unsupported_bvxn", "unexpected-unsupported"),
    ("lzfse_large_text", "frames", "swap-spans", "record"),
    ("sentinel.bvx1", "frames", "skip-frame", "record"),
    ("high.v2.0", "frames", "narrow-size", "record"),
    ("high.v2.8", "frames", "narrow-count", "record"),
    ("high.v1.0.8", "frames", "narrow-state", "record"),
    ("high.v1.1.0", "frames", "signed-min", "record"),
    ("padding.v2.8", "frames", "unused-bit", "record"),
    ("one", "sink", "ignore-sink", "exit"),
    ("prefix-error", "sink", "ignore-sink", "exit"),
    ("prefix-error", "sink", "mixed-sink", "stderr"),
    ("one", "hardlink", "clobber-alias", "input-changed"),
    ("one", "symlink", "clobber-alias", "input-changed"),
    ("one", "hardlink", "unlink-alias", "alias-changed"),
    ("one", "symlink", "unlink-alias", "alias-changed"),
    ("prefix-error", "hardlink", "early-alias", "exit"),
    ("prefix-error", "symlink", "early-alias", "exit"),
    ("one", "decode", "replace-input", "input-replaced"),
    ("one", "existing", "replace-output", "output-replaced"),
    ("one", "unwritable", "change-directory", "directory-changed"),
    ("one", "decode", "fallback", "fallback"),
    ("one", "decode", "tmp", "unexpected-files"),
    ("one", "usage.none", "usage-tmp", "unexpected-files"),
    ("one", "usage.none", "no-args", "exit"),
    ("one", "usage.reserved", "reserved-output", "exit"),
    ("one", "usage.frames-flag", "reserved-frames", "exit"),
    ("one", "dash", "dash", "exit"),
    ("one", "relative", "relative", "exit"),
    ("one", "budget.4294967296", "limit32", "exit"),
    ("one", "usage.growth", "wrap-growth", "exit"),
    ("v1.total-low", "decode", "one-sided-total", "exit"),
    ("v1.literal-min", "frames", "literal-offset16", "record"),
    ("raw1m", "decode", "small-default", "exit"),
    ("raw64k", "short-write", "single-write", "exit"),
    ("vn.seven", "decode", "minimum-five", "exit"),
    ("vn.payload16", "decode", "narrow-vn", "exit"),
    ("v1.lit16", "frames", "v1-size16", "exit"),
    ("v1.lmd16", "frames", "v1-size16", "exit"),
    ("v1.max-sum", "frames", "v1-max", "exit"),
    ("v2.header16", "frames", "header16", "reason"),
    ("wide.v1", "frames", "narrow-raw", "record"),
    ("wide.v2", "frames", "narrow-raw", "record"),
    ("prefix-error", "decode", "malformed-error", "stderr"),
    ("shift.v2.minimum", "decode", "zero-offset", "offset"),
    ("shift.v1.total-cut", "decode", "zero-offset", "offset"),
    ("shift.v1.sum", "decode", "zero-offset", "offset"),
    ("shift.v1.lit", "decode", "zero-offset", "offset"),
    ("shift.vn.seven", "decode", "zero-offset", "offset"),
]

# Simulate choosing the later verdict, never an invalid read.
CONFLICTS = [
    ("vn.undefined", "decode", "undefined"),
    ("vn.undefined", "budget.4294967295", "missing_end"),
    ("err.cut.80", "decode", "short_literal"),
    ("err.cut.07", "decode", "missing_end"),
    ("err.literal", "decode", "literal_overrun"),
    ("err.missing", "decode", "literal_overrun"),
    ("err.literal-first", "decode", "match_overrun"),
    ("err.reuse-first", "decode", "unset_distance"),
    ("err.match-first", "decode", "zero_distance"),
    ("err.end.4.short4", "decode", "raw_count"),
    ("err.end.4.short5", "decode", "raw_count"),
    ("err.match-far", "decode", "far_distance"),
    ("err.match-nine", "decode", "far_distance"),
    ("err.literal-far", "decode", "far_distance"),
    ("err.missing-far", "decode", "far_distance"),
    ("err.early", "decode", "raw_count"),
    ("err.prefixed4", "budget.4", "far_distance"),
    ("err.shift.end", "decode", "missing_eos"),
    ("unknown", "decode", "short_header"),
    ("raw-span", "budget.0", "limit"),
    ("consume-tag", "decode", "short_payload"),
    ("v2.fixed", "decode", "header_size"),
    ("v2.minimum", "decode", "unsupported_bvx2"),
    ("cut.bvx2.32", "frames", "short_literals"),
    ("v1.sum", "decode", "payload_total"),
    ("v1.total-cut", "decode", "short_literals"),
    ("v1.lit", "frames", "short_lmd"),
    ("v1.lmd", "decode", "unsupported_bvx1"),
    ("vn.absent", "decode", "empty_lzvn"),
    ("vn.small.0", "decode", "lzvn_size"),
    ("vn.small.3", "decode", "unsupported_bvxn"),
    ("lzfse_large_text", "budget.10", "limit"),
]


class DriverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = list(builtins(load_lib()))
        cls.by_id = {c.name: c for c in cls.cases}
        verify_inventory(cls.cases)

    def trial(self, name, label):
        c = self.by_id[name]
        return c, next(t for t in invocations(c) if t.label == label)

    def isolate(self, name, label, fault, expected):
        with self.subTest(case=name, command=label, fault=fault, expected=expected):
            c, t = self.trial(name, label)
            run_trial(DOUBLE, c.stream, t, 5)
            with self.assertRaises(Mismatch) as error:
                run_trial(DOUBLE, c.stream, t, 0.3 if fault == "hang" else 5, fault)
            self.assertEqual(error.exception.kind, expected)
            run_trial(DOUBLE, c.stream, t, 5)

    def test_one_fault_at_a_time(self):
        for row in FAULTS:
            self.isolate(*row)

    def test_first_failure(self):
        for name, label, later in CONFLICTS:
            _, t = self.trial(name, label)
            code = EXIT[later]
            kind = "reason" if code == t.code else ("unexpected-unsupported" if code == 10 else "exit")
            self.isolate(name, label, f"report:{code}:{later}", kind)

    def test_default_budget(self):
        default_limit(DOUBLE, 10)
        with self.assertRaises(Mismatch) as failure:
            default_limit(DOUBLE, 10, fault="no-default")
        self.assertEqual(failure.exception.kind, "exit")
        default_limit(DOUBLE, 10)

    def test_expected_executions(self):
        for mode in ("2", "full"):
            full = mode == "full"
            execution = hashlib.sha256()
            for c in self.cases:
                if full and c.kind != "valid":
                    continue
                for t in invocations(c, full):
                    execution.update(trial_key(c, t))
            if not full:
                trace = sparse_trace()
                self.assertEqual(trace["budget"], 268435456)
                execution.update(json.dumps(trace, sort_keys=True).encode())
            self.assertEqual(execution.hexdigest(), MANIFEST["executions"][mode])

    def test_full_unsupported_faults(self):
        c = self.by_id["lzfse_large_text"]
        trial, = invocations(c, full=True)
        for fault, kind in [(None, "unsupported"), ("report:10:unsupported_bvx1", "reason"),
                            ("offset", "offset"), ("partial", "unexpected-output"),
                            (None, "unsupported")]:
            with self.subTest(fault=fault), self.assertRaises(Mismatch) as failure:
                run_trial(DOUBLE, c.stream, trial, 5, fault)
            self.assertEqual(failure.exception.kind, kind)

    def test_full_stops_on_wrong_kind(self):
        # Inject via a disposable executable, exercising the outer CLI too.
        with tempfile.TemporaryDirectory() as folder:
            wrong = Path(folder) / "wrong"
            wrong.write_text(f"""#!{sys.executable}
import os, sys
os.environ["LZFSE_TEST_FAULT"] = "report:10:unsupported_bvx1"
os.execv({str(DOUBLE)!r}, [{str(DOUBLE)!r}, *sys.argv[1:]])
""")
            wrong.chmod(0o700)
            r = subprocess.run([sys.executable, "-B", HERE / "run_diff.py", "--phase", "2-full",
                                "--candidate", wrong], capture_output=True, timeout=15)
        self.assertEqual(r.returncode, 1, r.stderr)
        _, failure, summary = map(json.loads, r.stdout.splitlines())
        self.assertEqual(failure["trial"], "lzfse_large_text/decode")
        self.assertTrue(failure["failure"].startswith("reason "))
        self.assertFalse(summary["full_only_unsupported"])
        self.assertEqual(summary["summary"]["unsupported"], 0)

    def test_full_rejection_membership(self):
        from oracle.verify_driver import check_full_run
        errors = [dict(trial=name, failure=message)
                  for name, message in MANIFEST["full_rejections"].items()]
        full = dict(full_only_unsupported=True, executed=MANIFEST["executions"]["full"],
                    summary=dict(unsupported=15, decoded=273))
        check_full_run(errors, full)
        for replacement in (errors[1], dict(errors[0], trial="one/decode"),
                            dict(errors[0], failure="unsupported ERR unsupported_bvx2 1")):
            with self.assertRaisesRegex(RuntimeError, "unexpected full-format"):
                check_full_run([replacement, *errors[1:]], full)

    def test_fixed_budgets(self):
        # Literal answers, independent of both parsers and the pinned trial digest.
        examples = {
            "adjacent": {0: ("limit", 8), 10: ("limit", 33), 22: ("limit", 55), 23: None},
            "prefix.bvxn": {0: ("limit", 0), 2: ("limit", 10), 10: ("limit", 10)},
            "prefix-error": {0: ("limit", 0), 1: ("bad_tag", 9)},
            "raw-span": {0: ("short_payload", 0)},
            "vn.prefixed2": {4: ("limit", 10), 6: None},
            "vn.prefixed3": {4: ("limit", 10), 6: None},
            "err.prefixed4": {4: ("limit", 10), 6: ("far_distance", 22)},
            "vn.undefined": {268435456: ("limit", 0), 4294967295: ("undefined", 12)},
            "vn.default.at": {268435456: ("undefined", 12)},
            "vn.default.over": {268435456: ("limit", 0)},
        }
        for name, limits in examples.items():
            for budget, expected in limits.items():
                with self.subTest(name=name, budget=budget):
                    self.assertEqual(evaluate(self.by_id[name].stream, budget)[2], expected)

    def test_structural_coverage(self):
        smaller = good("raw64k", raw(bytes(100)) + EOS, bytes(100))
        with self.assertRaisesRegex(ValueError, "missing raw size"):
            inventory([smaller if c.name == "raw64k" else c for c in self.cases])
        with self.assertRaisesRegex(ValueError, "missing adjacent"):
            inventory([c for c in self.cases if c.name != "adjacent"])
        with self.assertRaisesRegex(ValueError, "mixed valid"):
            inventory([c for c in self.cases if not c.name.startswith(("sentinel.", "prefix."))])
        for name in ("prefix.bvx1", "prefix.bvx2", "sentinel.bvx1"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "mixed valid"):
                inventory([c for c in self.cases if c.name != name])
        with self.assertRaisesRegex(ValueError, "mandatory raw decode"):
            check_coverage(MANIFEST, 100, set(MANIFEST["differences"]), False)
        with self.assertRaisesRegex(ValueError, "unused or missing difference"):
            check_coverage(MANIFEST, MANIFEST["max_valid_raw"], {"eos.extra"}, False)

    def test_active_opcode_coverage(self):
        self.assertEqual(len(TABLE), 256)
        self.assertEqual(TABLE.count("?"), 37)
        for name in ("op.06", "op.f0", "op.70", "vn.nops", "distance.medium-max", "distance.large-max",
                     "vn.replace.large.previous", "vn.replace.medium.long", "vn.replace.small.short"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "inventory opcode"):
                inventory([c for c in self.cases if c.name != name])
        only_empty = good("empty-pair", raw(b"")+raw(b"")+EOS, b"")
        with self.assertRaisesRegex(ValueError, "missing adjacent"):
            inventory([only_empty if c.name=="adjacent" else c for c in self.cases])
        for name in ("vn.shift.sticky", "lzvn.unset.spill", "vn.history"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "fixed instruction"):
                inventory([replace(self.by_id[name], ops="")])

    def test_body_error_coverage(self):
        for name in ("err.remembered.small", "err.remembered.large", "err.remembered.medium",
                     "err.history.literal_overrun", "err.history.match_overrun", "err.shift.raw_count",
                     "err.shift.short_operand", "err.shift.zero_distance"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "missing body error state"):
                inventory([c for c in self.cases if c.name != name])

    def test_selector_failures_have_no_input(self):
        for t in invocations(self.by_id["one"]):
            if t.code == 2:
                self.assertEqual(t.layout, "missing", t.label)

    def test_fill_dependent_pins(self):
        c = self.by_id["lzvn.unset.short"]
        outputs = MANIFEST["differences"][c.name]["results"]
        rows = [(cap, fill, *r) for cap in (66,4098) for fill,r in zip((0,170),outputs)]
        self.assertEqual(check_observations(c,rows), "fill-dependent")
        for bad in ([(a,b,n,digest(b"changed")) if b else (a,b,n,s) for a,b,n,s in rows],
                    [(a,b,n+1,s) for a,b,n,s in rows]):
            with self.assertRaisesRegex(ValueError, "unreviewed"):
                check_observations(c,bad)

    def test_fixed_trace_is_complete(self):
        for name in ("prefix-error", "adjacent", "high.v2.8", "padding.v1.8", "vn.undefined",
                     "lzfse_large_text", "lzfse_large_text_as_bvx1"):
            c = self.by_id[name]
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "fixed record"):
                inventory([replace(c, golden=c.golden + "\nF bvx$ 0 4 4 0")])

    def test_inventory_guards(self):
        def changed(name, **kw):
            return [replace(c, **kw) if c.name == name else c for c in self.cases]

        for reason, cases in [
            ("valid moved", changed("lzfse_large_text", kind="framing-only")),
            ("malformed moved", changed("unknown", kind="framing-only")),
            ("wrong reject label", changed("end", kind="malformed", error=("bad_tag", 0))),
            ("no strict negatives", [c for c in self.cases if c.kind != "malformed"]),
            ("family dropped", [c for c in self.cases if b"bvx1" not in c.stream]),
            ("shape dropped", [c for c in self.cases if c.name != "high.v2.0"]),
            ("repeated digest", changed("high.v2.0", stream=EOS)),
            ("same count", [replace(c, name="moved") if c.name == "one" else c for c in self.cases]),
            ("shape bytes", changed("high.v2.0", stream=self.by_id["high.v2.0"].stream[:-5]+b"X"+EOS)),
        ]:
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, "inventory"):
                verify_inventory(cases)

    def test_reference_pins(self):
        with patch.dict(MANIFEST, library_sha256="0"*64), patch("ctypes.CDLL") as loader:
            with self.assertRaisesRegex(ValueError, "reference-digest"):
                load_lib()
            loader.assert_not_called()
        with patch("oracle.apple.LOCK", LOCK.replace(MANIFEST["source"], MANIFEST["source"]+"0")):
            with patch("ctypes.CDLL") as loader, self.assertRaisesRegex(ValueError, "reference-source"):
                load_lib()
            loader.assert_not_called()
        with patch.dict(MANIFEST, phase="1"), self.assertRaisesRegex(ValueError, "phase mismatch"):
            check_phase(None)
        with self.assertRaisesRegex(ValueError, "phase mismatch"):
            check_phase("1")

    def test_differences_are_exact(self):
        rows = [(cap, fill, 1, digest(b"A")) for cap in (65, 4097) for fill in (0, 170)]
        c = self.by_id["eos.extra"]
        self.assertEqual(check_observations(c, rows), "stable")
        for altered in (replace(c, name="other"), replace(c, stream=c.stream+b"!"),
                        replace(c, error=("bad_tag", 0))):
            with self.assertRaisesRegex(ValueError, "unreviewed"):
                check_observations(altered, rows)
        with self.assertRaises(ValueError):
            check_observations(c, [(cap, f, n, digest(b"B")) for cap, f, n, _ in rows])
        with self.assertRaises(ValueError):
            classify(rows[:-1])
        with self.assertRaises(ValueError):
            classify([rows[0]] * 4)
        with self.assertRaises(ValueError):
            classify(rows[:3]+[(4097, 170, 0, digest(b""))])
        self.assertEqual(classify([(a,b,n,str(b)) for a,b,n,_ in rows]), "fill-dependent")

    def test_converter_boundaries(self):
        s = self.by_id["lzfse_large_text"].stream
        self.assertEqual(bvx2_block_to_bvx1(s), self.by_id["lzfse_large_text_as_bvx1"].stream)
        for wrong in [s[:-4]+s, s[:-1], word(s[:32]+s[158:], 24, 32),
                      word(s[:158]+b"X"+s[158:], 24, 159), word(s[:157]+s[158:], 24, 157)]:
            with self.assertRaises(ValueError):
                bvx2_block_to_bvx1(wrong)

    def test_invalid_invocations(self):
        cmd = [sys.executable, "-B", HERE / "run_diff.py"]
        for args in [[], ["--candidate", DOUBLE, "--selftest"], ["--candidate", "not-here"],
                     ["--candidate", DOUBLE, "--phase", "1"], ["--candidate", DOUBLE, "--timeout", "nan"]]:
            r = subprocess.run(cmd+args, capture_output=True, timeout=5)
            self.assertEqual(r.returncode, 2)
            self.assertNotIn(b"Traceback", r.stderr)

    def test_extra_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            with self.assertRaisesRegex(ValueError, "empty extra corpus"):
                list(extra_cases(folder))
            (folder / "sample").write_bytes(b"0123")
            c, = extra_cases(folder)
            for trial in invocations(c):
                run_trial(DOUBLE, c.stream, trial, 5)
            (folder / "sample").write_bytes(b"0123456789"*20)
            original, compressed = extra_cases(folder, load_lib())
            self.assertEqual(compressed.plain, original.plain)
            self.assertTrue(compressed.stream.startswith(b"bvxn"))
            for trial in invocations(compressed):
                run_trial(DOUBLE, compressed.stream, trial, 5)


if __name__ == "__main__":
    unittest.main()
