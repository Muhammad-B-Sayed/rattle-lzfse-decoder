"""Show that the original calls miss a wrong byte in the FSE paired copies."""

from pathlib import Path
import json
import shutil
import tempfile

from oracle.phase4.protocol import DOUBLE, Mismatch, run
from oracle.phase4.verify import PINS, suite


def control(samples):
    # Change a private copy of the independent Python decoder only. The
    # fault corrupts the first match byte exactly when this FSE command
    # can use a paired snapshot. A later command cannot undo the change.
    before = """        for _ in range(match):
            out.append(out[-distance])
"""
    after = """        cursor = len(out)
        width = 32 if match <= 32 else 64
""" + before + """        if (0 < match <= min(distance, 64) and length <= 16
                and nlit - (used - length) >= 16 and target - cursor >= width):
            out[cursor] ^= 1
"""
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        probe = root / DOUBLE.name
        shutil.copy2(DOUBLE, probe)
        shutil.copy2(DOUBLE.with_name("test_candidate.py"), root)
        fse = DOUBLE.with_name("test_fse_candidate.py")
        code = fse.read_text()
        if code.count(before) != 1:
            raise ValueError("unknown FSE test double")
        (root / fse.name).write_text(code.replace(before, after))
        original = suite(probe)
        if original != json.loads(PINS.read_bytes())["memory"]:
            raise ValueError("the original FSE coverage changed")
        rejected = []
        for sample in samples:
            item = sample.request(0x55, 64)
            expected = item.expectations()
            run(DOUBLE, item.request, expected)
            try:
                run(probe, item.request, expected)
            except Mismatch as exc:
                if exc.kind != "prefix" or exc.call != 1:
                    raise
                rejected.append(sample.name)
        if rejected != [s.name for s in samples if s.hits32 or s.hits64]:
            raise ValueError(f"wrong FSE rejections: {rejected}")
        return dict(prior_calls=original["calls"], rejected=rejected)
