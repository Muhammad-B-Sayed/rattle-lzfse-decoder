#!/usr/bin/env bash
set -euo pipefail
test "$COORD_GATE_ACTIVE" = 1
work=$(realpath "$1")
name=$2
folder=$work/rust/$name
mkdir -p "$folder"
case "$name" in
    rushido) cp "$work"/src/3/rust/crates/apfs-core/src/compression/{lzvn,lzfse}.rs "$folder/" ;;
    apfs_mac) cp "$work"/src/4/rawfs/src/fs_hfsplus_lzfse.rs "$folder/" ;;
    debar) ;;
    *) exit 2 ;;
esac
{
    sed '/^#\[cfg(feature = "rust")\]/,$d' bench/native/driver.rs
    cat "bench/remaining/$name.rs"
    sed -n '/^fn stamp()/,$p' bench/native/driver.rs
} > "$folder/main.rs"
if [[ $name == debar ]];then
    cat >"$folder/Cargo.toml" <<'MANIFEST'
[package]
name = "debar-bench"
version = "0.1.0"
edition = "2024"
[[bin]]
name = "debar-bench"
path = "main.rs"
[dependencies]
debar-formats = { path = "../../src/5full/crates/formats" }
debar-matching = { path = "../../src/5full/crates/matching" }
[profile.release]
lto = "fat"
codegen-units = 1
MANIFEST
    cp "$work/src/5full/Cargo.lock" "$folder/"
    cd "$folder"
    RUSTFLAGS="-C target-cpu=native" cargo build -j 3 --release
    cp target/release/debar-bench "$work/bin/$name"
else
    rustc --edition=2024 --crate-name=lbt -Copt-level=3 -Ctarget-cpu=native -Clto=fat \
        -Cembed-bitcode=yes -Ccodegen-units=1 "$folder/main.rs" -o "$work/bin/$name"
fi
