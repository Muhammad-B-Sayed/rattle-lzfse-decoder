#!/usr/bin/env bash
# Invoke under the shared coordinator from the repository root.
set -euo pipefail
src=$(python3 -B -c 'from oracle.apple import LIB_LZFSE; print(LIB_LZFSE.parent.parent / "src")')
required=$(python3 -B -c 'from oracle.apple import load_lib, MANIFEST; load_lib(); print(MANIFEST["source"])')
test "$(git -C "$src" rev-parse HEAD)" = "$required"
test -z "$(git -C "$src" status --porcelain)"
dir=$(mktemp -d)
trap 'rm -rf -- "$dir"' EXIT
cc -O2 -I"$src" oracle/check_fse_tables.c "$src/lzfse_fse.c" -o "$dir/rows"
"$dir/rows"
