#!/bin/bash
# Correctness only. Run under a single rattle gate from a clean checkout.
set -euo pipefail
test "${COORD_GATE_ACTIVE:-}" = 1
test -z "$(git status --porcelain)"
test "$#" = 3 || { echo "usage: bash checks/wide.sh RESULT_DIR STARTER EXTRA_CORPUS" >&2; exit 2; }
mkdir "$1"
results=$(realpath "$1")
starter=$(realpath -e "$2")
extra=$(realpath -e "$3")
export PYTHONDONTWRITEBYTECODE=1
revision=$(git rev-parse HEAD)
echo "$revision" >"$results/revision"
git diff --exit-code 4328c57038b322145831999640e2fb818052daf8 HEAD -- \
    oracle UPSTREAM.lock SPEC.md args backward decoder format fse headers lzvn render tables \
    weights wire processor.bzl cli/{src,proofs} probe/{src,proofs} sliced/{src,specs,proofs} \
    slicevn/{src,specs,proofs} slicefse wide capacity checks/{scalar.sh,audit.py,host.c}
gcc -O2 -march=x86-64 -Wall -Wextra -Werror checks/host.c -o "$results/check-host"
"$results/check-host" wide >"$results/cpu"
python3 -B -m unittest -v checks.test_wide_audit checks.test_coverage
bash checks/scalar.sh "$results/baseline" "$starter" "$extra"
bazel build //cli:avx2 //cli:avx512 //probe:avx2 //probe:avx512 //fastclaims //format/claims --show_result=0
bazel test //lmd:lmd_test //fastcopy:avx2_test //fastcopy:avx512_test //fastclaims:fastclaims_test \
    //four:four_test //window:window_test //compact:compact_test //packed:packed_test //tables:tables_test --nocache_test_results --test_output=errors
python3 -B -m checks.wide_audit "$results" >"$results/actions.json"
python3 -B -m checks.short_fse "$results/actions.json" >"$results/short-fse.json"
python3 -B -m checks.short_lzvn "$results/actions.json" >"$results/short-lzvn.log"
for variant in avx2 avx512; do
    python3 -B -m oracle.phase4.verify --candidate "bazel-bin/probe/$variant" \
        >"$results/$variant-probe.json"
    python3 -B -m oracle.phase4.verify --preflight >"$results/$variant-budgets.json"
    python3 -B - "$variant" "$starter" <<'PY'
import sys, tempfile
from pathlib import Path
from oracle.verify_phase3 import negative
with tempfile.TemporaryDirectory() as directory:
    negative(Path("bazel-bin/cli", sys.argv[1]).resolve(), Path(directory), Path(sys.argv[2]))
PY
    python3 -B oracle/run_diff.py --candidate "bazel-bin/cli/$variant" --timeout 40 \
        --extra-corpus "$extra" --report "$results/$variant.jsonl"
done
python3 -B - "$results" "$revision" <<'PY'
from hashlib import sha256
from itertools import zip_longest
import json, sys
from pathlib import Path

root = Path(sys.argv[1])
actions = json.loads((root / "actions.json").read_text())
programs = actions["programs"]
pins = json.loads(Path("oracle/phase4.json").read_text())
with (root / "baseline/decoder.jsonl").open("rb") as f:
    header = json.loads(next(f))
    rows = sha256()
    for line in f:
        rows.update(line)
if (header["dirty"] or header["revision"] != sys.argv[2]
        or header["candidate"] != programs["//cli:scalar"]["binary"]
        or rows.hexdigest() != "9d3fb2586f529259bcd38fe0db9a187ef4f1a5d1bae74436715a09bc9d63f538"):
    raise ValueError("different revision, scalar program or Phase 3 corpus results")
for name in ("reference", "rattle_lzfse"):
    with (root / "baseline" / f"{name}.jsonl").open("rb") as report:
        digest = actions["comparisons"][f"//cli:{name}"]["binary"]
        if json.loads(next(report)) != dict(header, candidate=digest):
            raise ValueError(f"{name}: comparison report does not match audited program")
for name in ("avx2", "avx512"):
    probe = json.loads((root / f"{name}-probe.json").read_text())
    if (probe["binary"] != programs[f"//probe:{name}"]["binary"] or not probe["memory_only"]
            or probe["memory"] != pins["memory"] or probe["malformed"] != pins["malformed"]["count"]
            or json.loads((root / f"{name}-budgets.json").read_text()) != pins["budget"]):
        raise ValueError(f"{name}: failed memory or capacity checks")
    with (root / f"{name}.jsonl").open("rb") as wide, (root / "baseline/decoder.jsonl").open("rb") as scalar:
        next(scalar)
        if json.loads(next(wide)) != dict(header, candidate=programs[f"//cli:{name}"]["binary"]):
            raise ValueError(f"{name}: different program or test conditions")
        for index, pair in enumerate(zip_longest(scalar, wide), 2):
            if pair[0] != pair[1]:
                raise ValueError(f"{name}: different report at line {index}")
    print(name, "matched every Phase 3 result and passed", probe["memory"]["calls"], "buffer calls")
PY
test "$revision" = "$(git rev-parse HEAD)"
test -z "$(git status --porcelain)"
