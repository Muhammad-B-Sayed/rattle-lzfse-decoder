#!/usr/bin/env bash
# Linux x86-64 build tools, kept in a private directory. The system supplies .NET 10.0.14.
set -euo pipefail
test "$COORD_GATE_ACTIVE" = 1
work=$(realpath "$1")
mkdir -p "$work"/{deps,bin,controls}
cp bench/remaining/deps.sha256 "$work/deps/"
cd "$work/deps"

fetch() {
    if ! test -e "$1"; then
        curl -fsSL --max-time 180 --retry 2 --proto '=https' "$2" -o "$1.download"
        mv "$1.download" "$1"
    fi
}
for name in fp-compiler fp-units-rtl; do
    fetch "$name.deb" "https://deb.debian.org/debian/pool/main/f/fpc/$name-3.2.2_3.2.2+dfsg-46_amd64.deb"
done
fetch roslyn.zip https://api.nuget.org/v3-flatcontainer/microsoft.net.compilers.toolset/5.0.0/microsoft.net.compilers.toolset.5.0.0.nupkg
fetch jre.deb 'https://deb.debian.org/debian/pool/main/o/openjdk-21/openjdk-21-jre-headless_21.0.13+9-1~deb13u2_amd64.deb'
jar() {
    fetch "$2.jar" "https://repo.maven.apache.org/maven2/org/jetbrains/${1:+$1/}$2/$3/$2-$3.jar"
}
for n in kotlin-compiler-embeddable kotlin-stdlib kotlin-script-runtime kotlin-daemon-embeddable; do
    jar kotlin "$n" 2.2.21
done
jar kotlin kotlin-reflect 1.6.10
jar kotlinx kotlinx-coroutines-core-jvm 1.8.0
jar "" annotations 13.0
sha256sum --check deps.sha256
echo '7334a11777942862fa97f8d16f23a391f85e6c3a3fc8ea73e0cc30adc52c8299  jre.deb' | sha256sum --check
mkdir fp jre roslyn
for name in fp-*.deb;do ar p "$name" data.tar.xz |tar -xJf - -C fp;done
ar p jre.deb data.tar.xz |tar -xJf - -C jre
unzip -q roslyn.zip 'tasks/netcore/bincore/*' -d roslyn
# Debian's absolute JRE configuration links point outside a local extraction.
python3 - <<'PY'
from pathlib import Path
root = Path("jre").resolve()
for path in root.rglob("*"):
    if path.is_symlink() and str(path.readlink()).startswith("/etc/java-"):
        target = root / str(path.readlink())[1:]
        if target.exists():
            path.unlink()
            path.symlink_to(target)
PY
echo "$work/deps/jre/usr/lib/jvm/java-21-openjdk-amd64/bin/java" >"$work/java.path"
