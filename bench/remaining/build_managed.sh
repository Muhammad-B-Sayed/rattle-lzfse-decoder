#!/usr/bin/env bash
set -euo pipefail
test "$COORD_GATE_ACTIVE" = 1
w=$(realpath "$1")
mode=$2
if [[ $mode == machlator ]]; then
    j=$(cat "$w/java.path")
    k="$w/deps/kotlin-stdlib.jar"
    "$j" -Xmx1g -cp "$w/deps/*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler \
        -no-reflect -no-stdlib -jvm-target 21 -cp "$k" -d "$w/bin/mach.jar" \
        bench/remaining/Mach.kt "$w"/src/8/android-app/src/main/kotlin/com/K1rAQu/Machlator/Lzfse.kt
    cat >"$w/bin/machlator" <<WRAPPER
#!/bin/bash
exec "$j" -XX:ActiveProcessorCount=1 -XX:+UseSerialGC -Xms256m -Xmx512m -Xbatch -XX:ObjectAlignmentInBytes=64 -XX:+UseCompressedClassPointers -cp "$k:$w/bin/mach.jar" MachKt "\$@"
WRAPPER
else
    case $mode in
        hashido)
            dir=$w/src/6/src/Apfs.Core
            # The standalone compiler has no regex source generator. Keep the same culture pattern.
            sed '/^    \[GeneratedRegex/d; s/partial Regex CultureName();/Regex CultureName() => new("^[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8}){0,3}$");/' \
                "$dir/Localization/Languages.cs" >"$w/Languages.cs"
            files=(-define:HASHIDO "$dir"/Compression/*.cs "$dir"/ApfsException.cs "$dir"/Localization/CoreText.cs "$w/Languages.cs")
            ;;
        workbench) files=("$w"/src/7/Compression.Core/Streams/Lzfse/*.cs);;
        *) exit 2;;
    esac
    runtime=/usr/share/dotnet/shared/Microsoft.NETCore.App/10.0.14
    refs=("$runtime"/*.dll)
    dotnet "$w"/deps/roslyn/tasks/netcore/bincore/csc.dll -nologo -unsafe -nullable:enable \
        -optimize+ -out:"$w/bin/$mode.dll" -target:exe -nostdlib "${refs[@]/#/-r:}" \
        bench/remaining/Managed.cs "${files[@]}"
    echo '{"runtimeOptions":{"tfm":"net10.0","framework":{"name":"Microsoft.NETCore.App","version":"10.0.14"}}}' >"$w/bin/$mode.runtimeconfig.json"
    cat >"$w/bin/$mode" <<WRAPPER
#!/bin/bash
export DOTNET_TieredCompilation=0 DOTNET_PROCESSOR_COUNT=1 DOTNET_gcServer=0
exec /usr/bin/dotnet "$w/bin/$mode.dll" "\$@"
WRAPPER
fi
chmod +x "$w/bin/$mode"
