#!/usr/bin/env bash
set -euo pipefail
test "$COORD_GATE_ACTIVE" = 1
w=$(realpath "$1")
mkdir -p "$w/controls"
python3 -B - "$w/controls/small" <<'PY'
from pathlib import Path
import sys
from bench.requests import packet
from oracle.apple import build_cases, load_lib
raw, stream = next((r,s) for name,r,s in build_cases(load_lib()) if name=="lzfse_large_text")
Path(sys.argv[1]).write_bytes(packet(stream,raw,3))
PY
for key in hashido workbench;do
    DOTNET_JitDisasm=Driver:Run DOTNET_JitStdOutFile="$w/controls/$key.asm" \
        "$w/bin/$key" "$w/controls/small"
done
"$(cat "$w/java.path")" -XX:ActiveProcessorCount=1 -XX:+UseSerialGC -Xms256m -Xmx512m -Xbatch \
    -XX:ObjectAlignmentInBytes=64 -XX:+UseCompressedClassPointers -XX:+PrintCompilation \
    -XX:+PrintFlagsFinal -cp "$w/deps/kotlin-stdlib.jar:$w/bin/mach.jar" MachKt "$w/controls/small" \
    >"$w/controls/machlator.compile"
