#!/usr/bin/env bash
# Run outside the gate. Each pass group releases both shared CPU slots.
set -euo pipefail
test -z "${COORD_GATE_ACTIVE:-}"
base=$(realpath "$1")
field=$2
out=$3
logs="$out/logs"
mkdir -p "$logs"
gate=(python3 "$(realpath ../_coord/gate.py)")
run_group() {
    local profile=$1 module=$2
    shift 2
    "${gate[@]}" status >"$prefix.status"
    "${gate[@]}" run --project rattle-lzfse --profile "$profile" --timeout 10800 -- \
        python3 -B -m "bench.remaining.$module" "$@" "$base" "$field" "$out" >"$prefix.log" 2>&1 ||
        { tail -20 "$prefix.log"; return 1; }
    date -u
    tail -2 "$prefix.log"
}
test -s "$out/ready.json"
for index in $(seq 1 36);do
    prefix=$(mktemp -d "$logs/stage.XXXXXXXX")/run
    run_group bench batch
    if grep -Fxq 'All passes complete' "$prefix.log";then
        prefix=$(mktemp -d "$logs/report.XXXXXXXX")/run
        run_group rattle field report
        exit 0
    fi
done
echo 'Batch limit exceeded' >&2
exit 1
