"""Untimed checks only, using small standard streams outside the benchmark pool."""

import argparse
import json
from bench.requests import drivers, digest, packet, verify
from oracle.apple import build_cases, load_lib, ref_decode
from oracle.framing import inspect


def check(root, programs):
    lib = load_lib()
    cases = [(name, raw, stream) for name, raw, stream in build_cases(lib) if raw]
    results = {}
    issues = []
    for key, (exe, sha, support) in programs.items():
        if digest(exe) != sha:
            raise ValueError(f"changed executable {key}")
        tested, excluded = [], []
        for i, (name, raw, stream) in enumerate(cases):
            frames, error = inspect(stream)
            if error or ref_decode(lib, stream, len(raw)) != raw:
                raise ValueError(f"bad fixture {name}")
            if support is not None and any(f.tag not in support for f in frames):
                excluded.append(name)
                continue
            try:
                verify(exe, root, packet(stream, raw, 3, src=(17*i) % 64))
                tested.append(name)
            except (ValueError, OSError) as exc:
                issues.append((key, name, str(exc)))
        # A program that fails even on the unchanged raw example could pass
        # a wrong-output control for the wrong reason. Require success on
        # this same packet before changing any of its expectations.
        name, raw, stream = next(c for c in cases if c[0] == "lzfse_large_text")
        try:
            verify(exe, root, packet(stream, raw, 3))
            wrong = bytearray(raw)
            wrong[len(wrong)//2] ^= 1
            verify(exe, root, packet(stream, wrong, 3), 4)
            verify(exe, root, packet(stream, raw + b"x", 3), 4)
            verify(exe, root, packet(stream, raw, 3)[:-1], 3)
        except (ValueError, OSError) as exc:
            issues.append((key, "validator", str(exc)))
        if digest(exe) != sha:
            raise ValueError(f"changed executable {key}")
        results[key] = dict(sha256=sha, tested=tested, excluded=excluded)
    print(json.dumps(dict(programs=results, failures=issues), sort_keys=True))
    if issues:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    with drivers(parser) as (args, file, programs):
        check(file, programs)
