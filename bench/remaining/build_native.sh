#!/usr/bin/env bash
set -euo pipefail
test "$COORD_GATE_ACTIVE" = 1
w=$(realpath "$1")
name=$2
p=$w/bin/$name
python3 -B bench/remaining/native.py "$name" >"$p.c"
case $name in
    pascal)
        tool=$w/deps/fp/usr/lib/x86_64-linux-gnu/fpc/3.2.2
        mkdir -p "$w/pascal"
        cp bench/remaining/pascal/*.pas "$w"/src/9/kernel/runtime/*.pas "$w/pascal/"
        (cd "$w/pascal"; "$tool/ppcx64" -Fu"$tool/units/x86_64-linux/rtl" -Cg -O4 -XX -Xs -olibport.so Port.pas)
        gcc -O3 -march=native -flto -DNDEBUG "$p.c" -L"$w/pascal" -Wl,-rpath,"$w/pascal" -lport -o "$p"
        exit 0 ;;
    granny) dir=$w/src/0/src/codec ;;
    ios) dir=$w/src/1/app/src/main/cpp ;;
    orbis) dir=$w/orbis; mkdir -p "$dir"; python3 -B bench/remaining/orbis.py "$w" >"$dir/reader.cpp" ;;
    *) exit 2 ;;
esac
for cc in gcc clang;do
    cxx=g++
    ld=(-Wl,--gc-sections)
    flags=(-O3 -DNDEBUG -flto -march=native -fno-strict-aliasing -ffunction-sections -fdata-sections)
    if [[ $cc == clang ]];then cxx=clang++;ld+=(-fuse-ld=lld);fi
    if [[ $name == granny ]];then
        "$cc" "${flags[@]}" -I"$dir/include" "$dir"/lib/*.c "$p.c" "${ld[@]}" -o "$p-$cc"
    else
        "$cc" "${flags[@]}" -c "$p.c" -o "$p-$cc.o"
        if [[ $name == ios ]];then
            sources=(-include memory "$dir"/assets/lzfse.cpp "$dir"/core/{error,fmt}.cpp bench/remaining/ios.cpp)
        else
            sources=("$dir/reader.cpp")
        fi
        "$cxx" "${flags[@]}" -std=c++23 -I"$dir" "${sources[@]}" "$p-$cc.o" "${ld[@]}" -o "$p-$cc"
    fi
done
if [[ $name == orbis ]];then
    # Keep GCC's default result alongside this variant, even when it fails admission.
    gcc "${flags[@]}" -fno-aggressive-loop-optimizations -c "$p.c" -o "$p-relaxed.o"
    g++ -std=c++23 "${flags[@]}" -fno-aggressive-loop-optimizations "$p-relaxed.o" \
        "$dir/reader.cpp" -Wl,--gc-sections -o "$p-relaxed-gcc"
fi
