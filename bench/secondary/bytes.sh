#!/usr/bin/env bash
# Use the verified official Linux distribution locally, with no changes to the host.
set -euo pipefail
test "$COORD_GATE_ACTIVE" = 1
root=$(realpath "$1")
tool="$root/swift"
src="$root/swift-src"
archive=swift-6.4.4-RELEASE-ubuntu24.04.tar.gz
prefix="$tool/swift-6.4.4-RELEASE-ubuntu24.04/usr"
if ! test -x "$prefix/bin/swiftc"; then
    gpg --homedir "$tool/keys" --batch --status-fd=1 --verify "$tool/$archive.sig" "$tool/$archive" >"$tool/verification"
    grep -F 'VALIDSIG 52BB7E3DE28A71BE22EC05FFEF80A866B47A981F ' "$tool/verification"
    tar -xzf "$tool/$archive" --no-same-owner -C "$tool"
fi
export LD_LIBRARY_PATH="$tool/compat/usr/lib:$prefix/lib/swift/linux"
export PATH="$prefix/bin:$PATH"
swiftc --version
echo "4adc917ef28d551926039154f163be58dcae9e3407b91adbf23a1b5c90cd377c  $root/Experiments.tar.gz" | sha256sum -c -
python3 -B - "$root/Experiments.tar.gz" "$src" <<'PYTHON'
from pathlib import Path
import sys,tarfile
archive,root=map(Path,sys.argv[1:])
modules=("Bytes", "BytesCompression")
paths=set()
with tarfile.open(archive,"r|gz") as tar:
    for entry in tar:
        rel=entry.name.partition("/")[2]
        if not (entry.isfile() and rel.startswith(tuple(f"{name}/Sources/{name}/" for name in modules))
                and rel.endswith(".swift")):
            continue
        if ".." in Path(rel).parts or entry.size>2<<20:
            raise ValueError(rel)
        path=root/rel
        paths.add(path)
        path.parent.mkdir(parents=True,exist_ok=True)
        with tar.extractfile(entry) as src:
            original=src.read()
        if not path.exists():
            path.write_bytes(original)
        if path.read_bytes()!=original:
            raise ValueError("changed Swift source")
actual={p for name in modules for p in (root/name/"Sources"/name).rglob("*.swift")}
if paths!=actual or not actual:
    raise ValueError("wrong Swift sources")
PYTHON
out="$tool/work"
mkdir -p "$out"
flags=(-O -whole-module-optimization -parse-as-library -swift-version 6
       -enable-experimental-feature Lifetimes -enable-experimental-feature BuiltinModule
       -module-cache-path "$tool/cache" -I "$out" -Xcc -march=native)
for feature in ExistentialAny MemberImportVisibility InternalImportsByDefault NonisolatedNonsendingByDefault InferIsolatedConformances ImmutableWeakCaptures; do
    flags+=(-enable-upcoming-feature "$feature")
done
for name in Bytes BytesCompression; do
    directory="$src/$name/Sources/$name"
    mapfile -t files < <(find "$directory" -name '*.swift' | LC_ALL=C sort)
    if ! test -e "$out/$name.ok"; then
        echo "Building $name, ${#files[@]} files"
        swiftc "${flags[@]}" -enable-experimental-feature Extern -strict-memory-safety \
          -package-name "$name" -module-name "$name" -emit-module -emit-module-path "$out/$name.swiftmodule" \
          -emit-object -o "$out/$name.o" "${files[@]}" > "$out/$name.log" 2>&1 || {
          grep -m 6 'error:' "$out/$name.log" | cut -c1-220;exit 1; }
        touch "$out/$name.ok"
    fi
done
python3 -B - "$out" <<'PY'
from pathlib import Path
import sys
text=Path("bench/native/driver.c").read_text()
adapter='''
typedef void Context;
extern void *bytes_create(void);
extern void bytes_destroy(void *);
extern size_t bytes_decode(void *,const void *,size_t,void *,size_t);
static Context *prepare(void) {return bytes_create();}
static void release(Context *ctx) {bytes_destroy(ctx);}
static __attribute__((noinline)) size_t decode(Context *ctx, const uint8_t *src, size_t n, uint8_t *dst,size_t cap) {
    return bytes_decode(ctx,src,n,dst,cap);
}
'''
(Path(sys.argv[1])/"driver.c").write_text(text[:text.index("#if defined(ZAZZ)")]+adapter+text[text.index("enum { VERIFY"):])
PY
clang -c -O3 -march=native -DNDEBUG "$out/driver.c" -o "$out/driver.o"
swiftc "${flags[@]}" -module-name Drive bench/secondary/BytesAdapter.swift "$out/driver.o" \
  "$out/Bytes.o" "$out/BytesCompression.o" -Xlinker -rpath -Xlinker "$prefix/lib/swift/linux" -o "$tool/bytes-swift"
