"""Independent negative controls for the Phase 3 suite and command protocol."""

import copy
import tempfile
from pathlib import Path
import unittest
from collections import Counter

from oracle.apple import HERE, digest, load_lib
from oracle.checks import Mismatch, run_trial
from oracle.framing import EXIT, LIMIT, EOS
from oracle.fse_cases import anchors, conflicts, dense, frame, raw, samples, source_corpus
from oracle.fse_model import EXITS, evaluate, rows
from oracle.phase3 import (
    charge,
    extra_checks,
    extra_inputs,
    fingerprint,
    load_pins,
    migrate,
    operations,
    probes,
    verify_pins,
)
from oracle.trace_check import Compare, storage_class

DOUBLE = HERE / "test_fse_candidate.py"
DENSE_DIGEST = "8a1e3ecdac164c73aa2cfa6bbd04c24eeddd87deb31d9caf3a8c093a6d27cbee"


class Phase3(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.samples = {n: x for n, x, _, _ in samples()}
        cls.pins = load_pins()

    def reject(self, data, trial, fault, kind):
        with self.assertRaises(Mismatch) as bad:
            run_trial(DOUBLE, data, trial, 8, fault)
        self.assertEqual(bad.exception.kind, kind, str(bad.exception))

    def isolate(self, data, trial, fault, kind):
        with self.subTest(trial=trial.label, fault=fault):
            run_trial(DOUBLE, data, trial, 8)
            self.reject(data, trial, fault, kind)
            run_trial(DOUBLE, data, trial, 8)

    def test_fixed_claims(self):
        hand = (
            b"F bvx2 0 128 136 4 32 128 128 4 1 0 0 0 0 0 0 0 0 0\n"
            b"X 0 0 0 88 128 0 0 0 0 0 0\n"
            b"X 0 1 1 88 128 0 0 0 0 0 0\n"
            b"X 0 2 2 88 128 0 0 0 0 0 0\n"
            b"X 0 3 3 88 128 0 0 0 0 0 0\n"
            b"C 0 0 128 64 64 64 64 4 0 1 1 0 0 0 4 4\n"
        )
        basic = evaluate(self.samples["constant"])
        self.assertEqual(basic.output, b"XXXX")
        self.assertEqual(basic.commands.sha256, digest(hand))
        self.assertEqual(basic.tables.lines, 1769)
        self.assertEqual(evaluate(self.samples["omit-later"]).error, ("missing_weights", 168))
        for j, (width, base) in enumerate(((5, 32), (4, 0), (4, 16))):
            counts = [0] * 4 + [3, 61] + [0] * 14
            self.assertEqual(rows("L", counts, 64)[j], (4, width, base, 0, 4))
            case = self.samples[f"split.{j}.v1"]
            text = (
                f"F bvx1 0 772 781 4 50 770 772 4 1 0 {width-8} 0 0 0 0 {j} 0 0\n"
                + "".join(f"X 0 {i} {i} 88 772 0 0 0 0 0 0\n" for i in range(4))
                + f"C 0 0 772 {64+width} 64 64 64 4 0 1 1 {base} 0 0 4 4\n"
            )
            self.assertEqual(evaluate(case).commands.sha256, digest(text.encode()))
        for version in (1, 2):
            self.assertEqual(evaluate(self.samples[f"M0-reuse.v{version}"]).output, b"XXXXXXXX")
            self.assertEqual(evaluate(self.samples[f"replace.96.v{version}"]).output, b"XYXYXY")
            self.assertEqual(evaluate(self.samples[f"replace.80.v{version}"]).output, b"XYXXXX")

    def test_migration(self):
        from oracle.apple import load_lib
        from oracle.cases import builtins
        from oracle.checks import invocations

        old_ids = set()
        actual = {}
        for c in builtins(load_lib()):
            old = list(invocations(c))
            if any(t.code == 10 for t in old):
                old_ids.update(c.name + "/" + t.label for t in old if t.code == 10)
                list(migrate(c, old, actual))
        self.assertEqual(set(actual), old_ids)
        self.assertEqual(actual, self.pins["migration"])
        self.assertEqual(Counter(v[0] for v in actual.values()), {0: 49, 11: 6, 14: 24, 17: 6})
        self.assertEqual(actual["v1.unpadded/decode"], [14, "ERR command_padding 850"])
        self.assertEqual(actual["v1.literal-min/decode"], [14, "ERR literal_offset 772"])

    def test_conflicts(self):
        checked = set()
        for name, first, second, a, b, limit in conflicts():
            self.assertNotIn(name, checked)
            checked.add(name)
            for stream, reason in ((a, first), (b, second)):
                answer = evaluate(stream, limit)
                self.assertEqual(answer.error[0], reason, name)
                shifted = evaluate(raw(b"") + stream, limit)
                self.assertEqual(shifted.error, (reason, answer.error[1] + 8), name)
                trial = next(operations(answer, limit, explicit=True))
                run_trial(DOUBLE, stream, trial, 5)
            # Identical literal-state labels cannot expose which lane failed first.
            if first != second:
                trial = next(operations(evaluate(a, limit), limit, explicit=True))
                fault = f"report:{EXITS[second]}:{second}"
                self.reject(a, trial, fault, "exit" if EXITS[first] != EXITS[second] else "reason")
        self.assertEqual(len(checked), 44)

    def test_positions_and_reasons(self):
        cases = [(data, LIMIT) for name, data in self.samples.items() if not name.startswith("dense.")]
        for _, _, _, both, repair, limit in conflicts():
            cases.extend([(both, limit), (repair, limit)])
        found = set()
        for data, limit in cases:
            result = evaluate(data, limit)
            if not result.error or result.error[0] in found:
                continue
            reason = result.error[0]
            found.add(reason)
            trial = next(operations(result, limit, explicit=True))
            other = next(
                (s for s, k in EXITS.items() if s != reason and k == trial.code),
                "bad_tag" if reason != "bad_tag" else "missing_eos",
            )
            for t in (trial, *probes(result, limit, explicit=True)):
                self.reject(data, t, "offset", "offset")
                self.reject(data, t, f"report:{trial.code}:{other}", "reason")
        self.assertFalse(set(EXITS) - set(EXIT) - found)

    def test_batch_controls(self):
        data = self.samples["batches"]
        result = evaluate(data)
        self.assertEqual(len(result.commands.batches), 3)
        self.assertEqual(len(result.tables.batches), 3)
        self.assertEqual(result.error[0], "raw_count")
        for trial in probes(result):
            for fault in ("drop-batch", "repeat-batch", "swap-batches", "alter-record"):
                self.reject(data, trial, fault, "record")
        for trial in extra_checks("batches", data, result):
            run_trial(DOUBLE, data, trial, 8)
            if trial.layout == "order":
                self.reject(data, trial, "early-diagnostic", "record")
            if trial.layout == "later-write":
                self.isolate(data, trial, "ignore-late", "later-write")
                self.isolate(data, trial, "mixed-late", "later-write")
                self.isolate(data, trial, "alter-record", "record")

    def test_anchors(self):
        for label, data, reason, offset in anchors():
            for prefix in (b"", raw(b"")):
                packet = prefix + data + EOS
                answer = evaluate(packet)
                self.assertEqual(answer.error, (reason, offset + len(prefix)))
                trial = next(operations(answer))
                run_trial(DOUBLE, packet, trial, 8)
                fault = {
                    "literal_bits": "literal-start",
                    "m_bits": "late-anchor",
                    "d_bits": "late-anchor",
                    "extra_weights": "floor-extra",
                }.get(reason)
                if fault:
                    self.isolate(packet, trial, fault, "offset")
                if reason == "literal_bits":
                    self.assertEqual(answer.commands.lines, 2)

    def test_isolated_faults(self):
        witnesses = dict(self.samples)
        witnesses["residual"] = frame(groups={"L": {4: 62, 5: 2}}, cmd=bytes(9), mb=-7) + EOS
        witnesses["negative"] = frame(1, lb=-9) + EOS
        witnesses["positive"] = frame(1, mb=1) + EOS
        for key, fault, index, kind in [
            ("sum.L.-1.v2", "undersum", 0, "exit"),
            ("omit-later", "inherit", 0, "exit"),
            ("constant", "bad-width", 0, "exit"),
            ("residual", "no-residual", 0, "exit"),
            ("anchor.excess", "ignore-extra", 0, "exit"),
            ("positive", "clamp-offset", 0, "exit"),
            ("negative", "clamp-offset", 0, "reason"),
            ("eight.-1.v2", "cursor", 0, "exit"),
            ("no-literals.-1.v2", "cursor", 0, "exit"),
            ("high-literal.v1", "ignore-padding", 0, "exit"),
            ("high-command.v2", "ignore-padding", 0, "exit"),
            ("replace.96.v2", "single-lane", 0, "bytes"),
            ("replace.96.v1", "stuck-state", 0, "exit"),
            ("past.65536.0.v2", "narrow-D", 0, "exit"),
            ("past.65536.0.v1", "no-history", 0, "exit"),
            ("reset.direct.1", "carry-fse", 0, "exit"),
            ("reset.raw.2", "carry-fse", 0, "exit"),
            ("reset.lzvn.2", "carry-fse", 0, "exit"),
            ("M0-far.v1", "omit-committed", 4, "record"),
            ("M0-far.v2", "failed-command", 4, "record"),
            ("batches", "omit-committed", 4, "record"),
        ]:
            data = witnesses[key]
            trial = list(operations(evaluate(data)))[index]
            self.isolate(data, trial, fault, kind)

    def test_no_skipped_inspectors(self):
        trials = list(operations(evaluate(self.samples["constant"])))
        info = {"name": "constant", "trials": fingerprint(trials)}
        charge(trials, info)
        for mode in ("fse-tables", "lmd-stream"):
            with self.assertRaisesRegex(ValueError, "missing or altered"):
                charge([t for t in trials if t.label != mode], info)

    def test_real_extra(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "source").write_bytes(source_corpus())
            original, encoded = extra_inputs(load_lib(), folder)
            self.assertEqual(original[2][1].output, encoded[2][1].output)
            self.assertGreaterEqual(len(encoded[2][-1].trace.batches), 3)
            for info, data, trials in (original, encoded):
                for trial in trials:
                    run_trial(DOUBLE, data, trial, 30)
                charge(trials, info)

    def test_corruption(self):
        for name, fault, index, why in [
            ("constant", "flip", 0, "bytes"),
            ("replace.96.v2", "stale-M0", 0, "bytes"),
            ("split.1.v1", "split", 3, "record"),
            ("split.1.v1", "split", 4, "record"),
            ("replace.80.v1", "refill", 4, "record"),
        ]:
            data = self.samples[name]
            trial = list(operations(evaluate(data)))[index]
            self.reject(data, trial, fault, why)

    def test_over_cap_control(self):
        # This test never substitutes for dense.64/lmd-stream.budget.1.
        self.assertEqual(storage_class(evaluate(dense(1), 1).commands), "inline")
        self.assertEqual(storage_class(evaluate(dense(2), 1).commands), "inline")
        full = evaluate(dense(64), 1).commands
        self.assertEqual(storage_class(full), "trace_limit")
        self.assertEqual((full.lines, full.size, full.sha256), (3200064, 118052289, DENSE_DIGEST))
        self.assertEqual(len(full.batches), 64)
        self.assertTrue(all(b[2] == 50001 for b in full.batches))
        self.assertEqual(self.pins["cases"]["dense.64"]["commands"], DENSE_DIGEST)
        for name in ("apple.varied", "apple.varied.v1"):
            self.assertGreater(self.pins["cases"][name]["command_bytes"], 16 << 20)
        self.assertEqual(self.pins["trace_limit"], 0)

    def test_incremental_comparison(self):
        expected = evaluate(self.samples["constant"]).commands
        with self.assertRaises(Mismatch):
            Compare(expected, b"", Mismatch).finish()
        with self.assertRaises(Mismatch):
            Compare(expected, b"", Mismatch).feed(bytes(expected.size + 1))
        result = evaluate(b"bvx$")
        with self.assertRaises(Mismatch):
            Compare(result.tables, b"", Mismatch).feed(b"X")
        trailer = b"ERR raw_count 0\n"
        joined = Compare(result.tables, trailer, Mismatch)
        for byte in trailer:
            joined.feed(bytes([byte]))
        joined.finish()

    def test_inventory_removal(self):
        for key in ("error", "input", "observations", "tables", "commands", "trials", "budget"):
            bad = copy.deepcopy(self.pins)
            bad["cases"]["constant"][key] = "mutated"
            with self.assertRaises(ValueError):
                verify_pins(bad, self.pins)
        for name in ("dense.64", "batches", "apple.varied", "order.frame", "repair.frame"):
            bad = copy.deepcopy(self.pins)
            del bad["cases"][name]
            with self.assertRaises(ValueError):
                verify_pins(bad, self.pins)
        bad = copy.deepcopy(self.pins)
        bad["cases"]["extra"] = bad["cases"]["constant"]
        with self.assertRaises(ValueError):
            verify_pins(bad, self.pins)


if __name__ == "__main__":
    unittest.main()
