#!/bin/bash
# Run from the project root in a single rattle gate. No timing here.
set -euo pipefail
test "${COORD_GATE_ACTIVE:-}" = 1
test -z "$(git status --porcelain)"
test "$#" = 3 || { echo "usage: bash checks/scalar.sh RESULT_DIR STARTER EXTRA_CORPUS" >&2; exit 2; }
mkdir "$1"
results=$(realpath "$1")
starter=$(realpath -e "$2")
extra=$(realpath -e "$3")
revision=$(git rev-parse HEAD)
echo "$revision" >"$results/revision"
base=f7b03ef7665684a38716316e8279972168fb3147
git diff --exit-code "$base" HEAD -- \
    oracle UPSTREAM.lock SPEC.md args backward decoder format fse headers lzvn render tables \
    weights wire processor.bzl cli/src/main.rt cli/src/reference.rt cli/src/driver.rt cli/proofs \
    ':(exclude)tables/src/lib.rt'
# The compact builder can call five original helpers. Require every other
# byte of the implementation, including the contracts, to remain identical.
git show "$base:tables/src/lib.rt" | \
    sed -E 's/^fn (parameters|code|divide|choose|base)\(/pub fn \1(/' | cmp - tables/src/lib.rt
sha256sum oracle/phase3.jsonl oracle/phase4.json >"$results/pins"
export PYTHONDONTWRITEBYTECODE=1

gcc -O2 -march=x86-64 -Wall -Wextra -Werror checks/host.c -o "$results/check-host"
"$results/check-host" v3 >"$results/cpu"
bazel build //cli:scalar //probe:scalar //capacity //checks:pages \
    //cli:reference //cli:rattle_lzfse --show_result=0
bazel test //wide:wide_test //slicevn:slicevn_test //sliced:sliced_test \
    --nocache_test_results --test_output=errors
python3 -B checks/audit.py "$results" >"$results/actions.json"
python3 -B checks/pages.py >"$results/pages.jsonl"
python3 -B -m oracle.phase4.verify --candidate bazel-bin/probe/scalar >"$results/probe.json"
python3 -B -m oracle.phase4.verify --preflight >"$results/budgets.json"
python3 -B - "$starter" <<'PY'
import sys, tempfile
from pathlib import Path
from oracle.verify_phase3 import negative
with tempfile.TemporaryDirectory() as directory:
    negative(Path("bazel-bin/cli/scalar").resolve(), Path(directory), Path(sys.argv[1]))
PY
python3 -B oracle/run_diff.py --candidate bazel-bin/cli/scalar --timeout 40 \
    --extra-corpus "$extra" --report "$results/decoder.jsonl"
for name in reference rattle_lzfse; do
    cmp "bazel-bin/cli/$name" "bazel-bin/cli/$name.verdict"
    python3 -B oracle/run_diff.py --candidate "bazel-bin/cli/$name" --timeout 40 \
        --extra-corpus "$extra" --report "$results/$name.jsonl"
done
python3 -B - "$results" "$revision" <<'PY'
import hashlib, json, sys
from itertools import zip_longest
from pathlib import Path

root = Path(sys.argv[1])
def load(name):
    return json.loads((root / name).read_text())

actions = load("actions.json")["programs"]
probe = load("probe.json")
pins = json.loads(Path("oracle/phase4.json").read_text())
if (probe["memory"] != pins["memory"] or probe["malformed"] != pins["malformed"]["count"]
        or probe["binary"] != actions["//probe:scalar"]["sha256"] or not probe["memory_only"]
        or load("budgets.json") != pins["budget"]):
    raise ValueError("wrong program or incomplete memory or capacity checks")
with (root / "decoder.jsonl").open() as f:
    start = json.loads(next(f))
    for line in f:
        end = json.loads(line)
counts = end["summary"]
if (start["revision"] != sys.argv[2] or start["dirty"]
        or start["candidate"] != actions["//cli:scalar"]["sha256"]
        or not counts["extra"] or counts["passes"] != 10512 + counts["extra"]
        or any(counts[k] for k in ("crashes", "fallbacks", "mismatches", "timeouts", "unsupported"))):
    raise ValueError("incomplete candidate comparison")
identities = {start["candidate"]}
for name in ("reference", "rattle_lzfse"):
    binary = Path("bazel-bin/cli", name)
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    with (root / "decoder.jsonl").open() as direct, (root / f"{name}.jsonl").open() as original:
        next(direct)
        if json.loads(next(original)) != dict(start, candidate=digest) or digest in identities:
            raise ValueError(f"{name}: wrong program or run configuration")
        identities.add(digest)
        for line, pair in enumerate(zip_longest(direct, original), 2):
            if pair[0] != pair[1]:
                raise ValueError(f"{name}: different result on line {line}")
        print("All trials and extra inputs agree with", name)
print("Scalar comparison passed", counts["passes"], "trials and", probe["memory"]["calls"], "buffer calls")
PY
test "$revision" = "$(git rev-parse HEAD)"
test -z "$(git status --porcelain)"
