"""Exercise both stages with synthetic bytes, clocks and drivers only."""

import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from bench.development import pin
from bench.remaining.test_roster import choice, h, inventory
from bench.requests import Mode, digest, packet
from bench.reserved.prepare import CALLS, loaded
from bench.reserved.run import Field, approved, check_selection, collect, replay, score, stage_info
from bench.statistics.field import fingerprint
from bench.statistics.score import N


def state():
    return dict(at_ns=1, khz=1000, temperature_mC=50000, sibling_ticks=[0] * 10)


class FakeMachine:
    def __init__(self, cpu, host):
        self.cpu = cpu

    def identity(self):
        return {"cpu": self.cpu}

    def snapshot(self):
        return state()

    def run(self, exe, binary, path, blob, request_digest):
        ns = 100 if exe == "candidate" else 120
        cap, calls = struct.unpack_from("<II", blob, 16)
        return dict(ns=ns, reply=f"OK {ns} 0 0 {cap} {calls}", request=request_digest,
                    peak_kib=32, migrations=0, minor=0, major=0, voluntary=0, involuntary=0,
                    before=state(), after=state())


class FakeField:
    host = None

    def __init__(self):
        self.plan = {
            "clock_policy": {"synthetic": True},
            "inventory": dict(inventory(), machine={"cpu": 6}),
            "chosen": choice(),
            "integration": [f"rehearsal-{i}" for i in range(11)],
            "files": {f"final-{i}": CALLS for i in range(11)},
        }
        self.drivers = {
            k: ("candidate" if g == "rattle" else "rival", h(k))
            for g, k in self.plan["chosen"].items()
        }
        self.info = {f: dict(raw_bytes=3) for f in self.plan["files"]}

    def packet(self, family):
        return packet(family.encode(), b"abc", CALLS, mode=Mode.WARM)

    def verify(self):
        pass


class Reserved(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch("bench.reserved.run.Machine", FakeMachine))
        self.enterContext(patch("bench.reserved.run.clock.install"))
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.field = FakeField()
        self.plan = self.field.plan
        self.info = stage_info(self.plan, "integration", h("approval"), None)
        self.folder = self.root / "integration"

    def stage(self):
        return collect(self.field, self.folder, self.info, set())

    def read(self, receipt, seen=None):
        return list(replay(self.field, self.folder, self.info, receipt,
                           set() if seen is None else seen))

    def test_full_synthetic_replay(self):
        receipt = self.stage()
        used = set()
        self.assertEqual(len(self.read(receipt, used)), 11 * 33)
        final = stage_info(self.plan, "final", h("approval"), receipt)
        folder = self.root / "final"
        seal = collect(self.field, folder, final, used.copy())
        rows = replay(self.field, folder, final, seal, used)
        result = score(self.field, final, rows)
        self.assertEqual(len(used), 1 + N)
        self.assertEqual(result["threshold_hundredths"]["joint"], 110)
        self.assertEqual(result["wins"]["joint"][120], 0)
        self.assertEqual(len(result["per_file"]), 33)
        self.assertTrue(all(len(x) == 11 for x in result["per_file"].values()))
        self.assertEqual(result["sensitivity"]["draws"], 100000)
        self.assertFalse(any(result["nonwins"].values()))
        self.assertEqual(len(result["GB_s"]), 33)

    def test_changed_library_or_executable(self):
        host = self.root / "host"
        host.write_text("probe")
        exe = self.root / "launcher"
        exe.write_text("original")
        self.plan["inventory"]["machine"]["host_probe"] = digest(host)
        self.plan.update(libraries={}, dependencies={"library": h("lib")})
        field = Field.__new__(Field)
        field.base, field.host, field.plan = self.root, host, self.plan
        field.drivers = {"test": (exe, digest(exe))}
        with patch("bench.reserved.run.dependencies", return_value={"library": h("lib")}) as deps:
            field.verify()
            deps.return_value = {"library": h("different")}
            with self.assertRaisesRegex(ValueError, "dependency"):
                field.verify()
            deps.return_value = {"library": h("lib")}
            exe.write_text("other")
            with self.assertRaisesRegex(ValueError, "executable"):
                field.verify()

    def test_cannot_replace_winner_with_another_qualified_build(self):
        pin(self.root / "inventory.json", self.plan["inventory"])
        pin(self.root / "crosscheck.json", dict(chosen=self.plan["chosen"],
                                              inventory=digest(self.root / "inventory.json")))
        pin(self.root / "ready.json", {})
        pin(self.root / "rechecked.json", {})
        with patch.multiple("bench.reserved.run", REPLAY=digest(self.root / "crosscheck.json"),
                            ADMISSION=digest(self.root / "ready.json"),
                            RECHECK=digest(self.root / "rechecked.json")):
            check_selection(self.plan, self.root)
            previous = self.plan["chosen"]["rattle"]
            self.plan["chosen"]["rattle"] = "avx512" if previous != "avx512" else "avx2"
            with self.assertRaisesRegex(ValueError, "selection"):
                check_selection(self.plan, self.root)

    def test_approval_binds_both_reviews(self):
        pin(self.root / "proposal.json", self.plan)
        with self.assertRaises(FileNotFoundError):
            approved(self.root, h("missing"))
        record = {"proposal": fingerprint(self.plan), "decision": "approved"}
        for label in ("implementation", "measurement"):
            path = self.root / (label + ".md")
            path.write_text("synthetic " + label)
            record[label] = digest(path)
        path = self.root / "approval.json"
        pin(path, record)
        expected = digest(path)
        self.assertEqual(approved(self.root, expected), self.plan)
        with self.assertRaises(ValueError):
            approved(self.root, h("substitute"))
        (self.root / "implementation.md").write_text("changed")
        with self.assertRaises(ValueError):
            approved(self.root, expected)
        (self.root / "implementation.md").write_text("synthetic implementation")
        (self.root / "proposal.json").write_text("{}")
        with self.assertRaises(ValueError):
            approved(self.root, expected)

    def test_no_timed_loader_probe(self):
        with self.assertRaises(ValueError):
            loaded({}, self.field.packet("rehearsal-0"))

    def test_no_redraw_or_resume(self):
        with patch.object(self.field, "verify", side_effect=ValueError("library")):
            with self.assertRaisesRegex(ValueError, "library"):
                self.stage()
        self.assertTrue((self.folder / "pass-000.partial").exists())
        with self.assertRaises(FileExistsError):
            self.stage()

    def test_seal_and_seeds(self):
        receipt = self.stage()
        seen = set()
        self.read(receipt, seen)
        with self.assertRaises(ValueError):
            self.read(receipt, seen)
        with self.assertRaises(FileExistsError):
            self.stage()
        with self.assertRaises(ValueError):
            self.read(h("replacement"))
        (self.folder / "pass-001.partial").touch()
        with self.assertRaises(ValueError):
            self.read(receipt)

    def test_no_final_without_integration(self):
        with self.assertRaises(ValueError):
            stage_info(self.plan, "final", h("approval"), None)

    def test_reject_even_resealed_bad_observations(self):
        self.stage()
        path = self.folder / "pass-000.jsonl"
        original = path.read_text().splitlines(keepends=True)
        for name, value in (
            ("reply", "OK 1 0 0 70 4"), ("binary", h("other")), ("key", "other"),
            ("request", h("packet")), ("migrations", 1), ("minor", -1),
            ("before", dict(state(), khz=0)), ("drop", None),
        ):
            with self.subTest(name=name):
                lines = original.copy()
                if name == "drop":
                    lines.pop()
                else:
                    lines[1] = json.dumps(dict(json.loads(lines[1]), **{name: value})) + "\n"
                path.write_text("".join(lines))
                path.with_suffix(".sha256").write_text(digest(path) + "\n")
                receipt = self.folder / "receipt.json"
                hashes = {p.name: digest(p) for p in self.folder.iterdir() if p != receipt}
                receipt.write_text(json.dumps(hashes))
                with self.assertRaises(ValueError):
                    self.read(digest(receipt))


if __name__ == "__main__":
    unittest.main()
