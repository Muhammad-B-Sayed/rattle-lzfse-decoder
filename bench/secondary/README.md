# Additional decoder checks

These tools compare exact builds on the development split. They leave the original nine-rival registry and its release scorer alone. The [23 leads](leads.json) came from searching code by block magic, FSE fields, decoder symbols and copy operations, as well as repository names and package indexes. Each entry links a source file at an exact revision and records its digest. A lead may share an engine with another package.

## Which programs enter

The expanded experiment begins with all 30 original builds. The [controller](extended.py) checks their identities against the earlier benchmark, applies the 55-file byte and count checks to additional builds, then repeats the same checks on the combined field. Every program must process all 55 primary streams to enter. These files contain only V2 blocks and end markers. The [cross-block cases](history.py) and [format tests](../smoke.py) report limitations separately. A successful primary test says nothing about V1 or LZVN support.

The [C and C++ builds](embedded.py) use the original C timing loop and compiler options. Prax keeps its workspace and resets it inside the measured call. GraphyxOS and Gaster take caller scratch. Scion uses C syntax throughout its decoder. We compile the unmodified source as C. The xxfclib build links its own memory and processor support. The standalone Ruvm Rust module uses the project's slice driver. Refract expects eight readable bytes beyond the input. Its padded checks remain in the inventory with an explicit exclusion.

The [other C builds](extra.py) include the C decoder in Blacktop's Go wrapper and OTEZIP method 99. Blacktop's two C entry points count as one family. OTEZIP creates and releases its stream in each call. Its adapter checks end of stream and consumed input, and passes the returned byte count to the common checker. Its usual archive interface has the original size. This adapter supplies only the destination capacity.

The [Go adapter](go/main.go) drives [two APFS versions and go-hfsplus](apfs.py) with one application thread. It checks both guard regions, keeps a separate warmup slot and uses the monotonic component of Go's time readings. Go's runtime can still perform housekeeping. The two APFS versions share their main decoder and differ in validation. They compete within one family. The [Swift adapter](BytesAdapter.swift) reuses a decoder, makes a fresh output span over each slot and checks the consumed and produced counts. The C clock surrounds the entire call into Swift.

Several GCC builds drop an unused context argument and rename the resulting function. The [audit](audit.py) checks both call targets before applying the normal loop checks. In Swift, Bytes exports a separate wall clock. The audit accounts for that symbol, checks the C driver's monotonic clock and follows both jumps through to the call to decompressAll.

## Follow up on the other leads

The [source list](leads.json) has one entry per project and a digest for the linked file. A null group means the project is outside the timed panel. Refract has a group for tracking both excluded builds. The three previously known projects tested here are Blacktop, OTEZIP and go-apfs-v2. Count each engine once, even if several projects or compilers use it.

Use the Go build command with `--module recovery` for a separate check of data-recovery-win. That API takes the source first. Its [outer reader](https://github.com/chenkeys/data-recovery-win/blob/4ea22cd5103b7b4c4f0af27669a7e12eaaa4a158/internal/apfs/lzfse.go#L87-L105) advances by the low 32 bits at offset eight. The [V2 header](https://github.com/chenkeys/data-recovery-win/blob/4ea22cd5103b7b4c4f0af27669a7e12eaaa4a158/internal/apfs/lzfse_v2.go#L10-L29) packs several counts there. Compare the same file with just its first block and a new end marker. This distinguishes a short decode from an argument-order mistake. Keep a failed qualification and its nonzero exit. The build has no entry in the timed registry.

The [follow-up study](../remaining/README.md) tested the following leads. These were the requirements for adapting each one.

| Projects | What the comparison must include |
| --- | --- |
| Granny Smith, Orbiscrude | Keep the history ring and final output copy in Granny Smith. Use the full codec dependency tree and verify both final positions for Orbiscrude. |
| iOSStore, apfs-mac | Reserve the caller's vector once. Check the count, address and capacity after every decode. Keep all resizing and initialization in the call. |
| Rushido, Hashido | Compare the APFS implementations before grouping them. Their match loops use the same forward byte copy. That alone does not prove they share an engine. |
| Debar, CompressionWorkbench | Retain Debar's work accounting. Include the decoded block arrays, history copies and stream writes in CompressionWorkbench. |
| Machlator, FreePascalOS | Check the single-threaded JVM configuration. Confirm that the Pascal kernel allocator can run on Linux without a decoder change. |

## Reproduce the checks

Use the [host coordinator](../../docs/verification.md#shared-benchmark-host) for each step. Build, verify and analyze with the rattle profile. Measure with the bench profile. Check status first and do not nest coordinator calls. Set OUT to a new private directory outside the checkout. Keep original sources, compiled programs and measurement files separate. The commands below assume the original 30-build development run, its receipts, its 55 original inputs and its Apple packets are available.

1. Prepare the native modules with Python's bench.secondary.modules entry point. Its arguments are a download cache and a new extraction directory. It checks the [archives and individual files](embedded.json). Pass that same cache, the raw directory, the Apple packets and a fresh destination to bench.secondary.embedded. Use bench.secondary.extra with the original archive cache, raw directory, packets and a separate destination. Inspect any build or timing check failure. Keep the logs.
2. Run bench.secondary.apfs with the archive cache, raw directory, packets, a new build directory and an absolute path to Go. Repeat in separate directories with the module option set to apfs3 and hfsplus. The tool selects Go 1.27.1 and the x86-64-v4 target. The [additional module pins](go/modules.json) cover the source files fetched for those builds.
3. Use the [pinned Swift sources](https://github.com/jshier/Experiments/tree/46e2c4f51a8cdfe864f386517329e781ce586482/BytesCompression) and [the Linux compiler](https://www.swift.org/install/linux/tarball/). Put the GitHub source archive in OUT/Experiments.tar.gz, the Swift 6.4.4 Ubuntu 24.04 distribution and signature in OUT/swift and the official keyring in OUT/swift/keys. Run bytes.sh with OUT as the argument. It verifies the release signature before first extraction, checks the source archive, compiles the two required modules and links the C driver. Use a fresh build directory when changing sources or options. The local Arch host used a private compatibility library directory. No system package change was needed.
4. Pass the original development field, raw directory, packets, original native build directory, new results directory and all additional qualification directories to bench.secondary.extended. Put the operation before the paths. Use prepare first. The required receipts cover every eligible executable, the fresh complete qualification and the separate checks. A failure in the validator controls blocks timing.
5. Use blank through 100, calibration through 30, then development through 30. Each operation takes the last pass via the through option. The original scheduler and calibration rules apply. Pause only at preselected complete pass boundaries. The report operation checks the schedules, packets, responses and calibrated batch count. It selects once per engine by the exact product of durations, then checks those binaries again on all 55 inputs.
6. Keep the [cold calls, buffer checks and scoring practice](panel.py) separate. Cold calls omit all warmups. The practice set takes development files in the original seeded order within each class. Its 64 passes exercise the arithmetic on known files. It never generates a release lock. The [replay](report.py) rejects missing, duplicate, reordered or changed observations. The [Rust diagnostic](growth.py) reports capacity and address changes on untimed requests only.

A timing result for these programs still needs an eligibility review. Record the compiler and source identities and any nonstandard build choices. Recheck the search and any new candidates before freezing the actual release field.

## Running the comparisons

Use an existing private directory for BASE, and new subdirectories for each experiment. FIELD contains the complete original development records, including the initial qualification and audits under receipts. The directory names below stand for builds made on the same host. EXTRA contains the directories with the additional executables and their qualified.json files. Keep failed builds and exclusions in the research record.

~~~bash
set -euo pipefail
run_lzfse_check() {
    local profile=$1
    shift
    python3 ../_coord/gate.py status
    python3 ../_coord/gate.py run --project rattle-lzfse --profile "$profile" --timeout 7200 -- "$@"
}

common=("$FIELD" "$BASE/sources" "$BASE/apple-pool" "$BASE/full-native-1")
for kind in cold practice; do
    run_lzfse_check bench python3 -B -m bench.secondary.panel "$kind" "${common[@]}" "$BASE/$kind"
    run_lzfse_check rattle python3 -B -m bench.secondary.report "$kind" "${common[@]}" "$BASE/$kind"
done
run_lzfse_check rattle python3 -B -m bench.secondary.panel buffers "${common[@]}" "$BASE/buffers"
run_lzfse_check rattle python3 -B -m bench.secondary.report buffers "${common[@]}" "$BASE/buffers"
run_lzfse_check rattle python3 -B -m bench.secondary.growth "${common[@]}" "$BASE/buffers" "$BASE/growth"

extra=("$BASE/hidden-cpp-3" "$BASE/hidden-embed-2" "$BASE/hidden-embed-4" "$BASE/hidden-go-1"
       "$BASE/hidden-go-hfsplus" "$BASE/hidden-go-apfs3" "$BASE/hidden-native/swift")
panel=("${common[@]}" "$BASE/expanded" "${extra[@]}")
run_lzfse_check rattle python3 -B -m bench.secondary.extended prepare "${panel[@]}"
run_lzfse_check rattle python3 -B -m bench.secondary.padding "$BASE/expanded" "$BASE/full-native-1"
run_lzfse_check bench python3 -B -m bench.secondary.extended blank "${panel[@]}" --through 100
for phase in calibration development; do
    for boundary in 15 30; do
        run_lzfse_check bench python3 -B -m bench.secondary.extended "$phase" "${panel[@]}" --through "$boundary"
    done
done
run_lzfse_check rattle python3 -B -m bench.secondary.extended report "${panel[@]}"
run_lzfse_check rattle python3 -B -m bench.secondary.crosscheck "$BASE/expanded" "$BASE/sources" "$BASE/apple-pool"
~~~

For the two embedded build directories, run the full list with the first one and use the second for an individual build retry. Each configuration ID may have only one qualification record. When all builds succeed the first time, omit the retry directory. The [cross-check](crosscheck.py) independently reconstructs the requests for every attempted call count and computes the pass margins with integer products. The [padding test](padding.py) changes only the two command prefixes and checks each variant with the Apple reference.
