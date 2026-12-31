# Testing the last ten LZFSE leads

This extends the [earlier development comparison](../secondary/README.md). It leaves the release registry, held-out splits, decoder, proofs and oracle unchanged. The [source pins](inputs.json) identify the files for each build. The [build tool hashes](deps.sha256) include the Debar archive. Verify the separate JRE hash in [tools.sh](tools.sh).

## What we run

All ten projects expose a path that can write to bounded caller storage. The [main files](../sources/encoded.json) use only V2 and end markers. The [extra cases](../secondary/history.py) ask the second block to copy bytes decoded in the first, in V1 and V2 separately. A successful run on the main files does not imply support for all streams.

| Lead | How we run it |
| --- | --- |
| Granny Smith | Call codec_decode with the full capacity. Retain construction, history ring writes, reads into the caller's buffer and destruction. |
| iOSStore | Append into a preallocated vector. Clear inside the call. Reject a change in address, capacity or output length. Pass the standard memory header at compile time. |
| Orbiscrude | The desktop build needs Windows headers. [Extract](orbis.py) the pinned block reader, FSE implementation and copy routines into a test translation unit with Linux type and memory helpers. Assert the two header sizes. Require the final source and output positions. Raw and LZVN stop this adaptation. Use it only for the V2 comparison. |
| Rushido | Use the APFS Rust slice modules. A local error type preserves failures without the localization system. |
| apfs-mac | Use both original decoders and a local error type. Clear the vector in the measured call. Check address, capacity and returned length. |
| Debar | Use the original workspace libraries with borrowed input and its work counter. Allocate decoder memory for each call and require a finished stream and exact bytes consumed. |
| Hashido | Call the C# span decoder. The standalone compiler lacks the regex source generator, so the language preference helper constructs the same regex at runtime. |
| CompressionWorkbench | Bind non-growing input and output streams to caller memory. Count all block allocations, history, writes, flush and disposal. |
| Machlator | Use the Kotlin decoder on HotSpot. Object alignment of 64 bytes, a 16-byte array header and a 112-byte prefix align the first byte. Java bounds checks protect the far end. This alignment is inferred from VM settings. |
| FreePascalOS | Compile both original units. [Host routines](pascal/) replace kernel allocation, zeroing and moves. Link the resulting Pascal shared object to the C driver. |

GCC and Clang build the C and C++ implementations with native code generation, optimization and link-time optimization. The regular GCC Orbiscrude binary failed all 55 files. Keep its record separate. The extra GCC variant disables aggressive loop optimizations and leaves the decoder source unchanged. The [Rust](build_rust.sh) drivers use native release optimization, fat LTO and one code generation unit. The [managed drivers](build_managed.sh) limit application execution to one processor. The C# runtime disables tiered compilation. Java uses serial garbage collection and synchronous compilation. Runtime effects such as garbage collection inside a call count toward its duration.

## Run locally

Use the prior 55-build study, including its exact programs and receipts, the Apple packets, raw inputs and original development directory. Set BASE to that private working directory and FIELD to the original 30-build records. Start in the repository root with a new BASE/remaining directory. The system needs .NET 10.0.14, Rust, GCC, Clang, LLD, binutils, tar and unzip. The other tools remain local.

~~~bash
set -euo pipefail
w="$BASE/remaining"
mkdir -p "$w"
verify_lzfse_leads() {
    python3 ../_coord/gate.py status
    python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle --timeout 10800 -- "$@"
}
verify_lzfse_leads python3 -B -m bench.remaining.sources "$w"
verify_lzfse_leads bash bench/remaining/tools.sh "$w"
for lead in rushido apfs_mac debar; do
    verify_lzfse_leads bash bench/remaining/build_rust.sh "$w" "$lead"
done
for lead in hashido workbench machlator; do
    verify_lzfse_leads bash bench/remaining/build_managed.sh "$w" "$lead"
done
for lead in granny ios pascal orbis; do
    verify_lzfse_leads bash bench/remaining/build_native.sh "$w" "$lead"
done
verify_lzfse_leads python3 -B -m bench.remaining.qualify "$BASE" "$w/orbischeck" "$w/bin/orbis-gcc" "$w/bin/orbis-clang"
verify_lzfse_leads bash bench/remaining/listings.sh "$w"
verify_lzfse_leads python3 -B -m bench.remaining.field prepare "$BASE" "$FIELD" "$w/all"
bash bench/remaining/run.sh "$BASE" "$FIELD" "$w/all"
~~~

Inspect all build failures and the instruction listings before accepting measurements. The [qualification step](field.py) checks the existing field, repeats the byte and count tests, checks negative controls and records secondary failures. It expects the observed failure of the original Orbiscrude GCC build. If that changes, review the new configuration and include it before freezing the experiment. Do not reuse earlier measurements after a build or machine change.

[run.sh](run.sh) handles the coordinator itself. Start it outside any gate. It releases both slots after each blank series or five paired passes. [batch.py](batch.py) replays prior batches and doubles the shared call count only after the [calibration checks](../calibration.py) fail. It stops on incomplete data. The report selects one build per family by exact timing products, rechecks all 55 inputs and [replays](../secondary/crosscheck.py) every attempted batch count. The initial five-pass [screen](screen.py) uses two calls per batch, the new builds and three previously chosen controls. Keep it separate from calibration, selection and any release claim.

## Export tables for review

Run `python3 -B -m bench.remaining.export ROOT screen OUTPUT` under the rattle profile, where ROOT contains the completed screen and the all directory. Use `combined` in place of `screen` only after both full calculations have finished. OUTPUT must be new. The two tables contain only task data. The exporter checks the intake hashes, paired pass order, individual replies, selected inputs and resulting rates. Keep the manifest with both CSV files.

The file table reports the median and nearest-rank 95th percentile of the average time per call within each batch. A batch of two calls produces one observation. The memory column is the peak of the entire process in KiB. It includes the runtime, input, reference bytes and buffers. It cannot isolate the decoder's own memory use.

## Check the larger comparison before release review

[The proposed roster](roster.py) names all 32 rivals and checks every configuration. The normal nine-rival scorer still rejects any replacement roster. Both use the same strict paired arithmetic. For the proposed 32 rivals the correction is 17 passes, so the joint threshold requires at least 50 of 64 passes. The overall geometric mean must also beat the same margin against every rival. Ties do not count.

The review check reads only development evidence and untimed qualification records. Supply the original proof receipt and the SHA-256 of the admission record saved before timing. It checks that all 30 original binaries are unchanged, the program list covers 68 builds and the recorded supporting libraries still match. Add `--completed` after the combined run to repeat the cross-check and validate the 33 winners against the 55-file recheck.

~~~bash
verify_lzfse_leads python3 -B -m bench.remaining.review "$w/all" "$PROOF_RECEIPT" "$ADMISSION_SHA256"
verify_lzfse_leads python3 -B -m unittest bench.remaining.test_roster bench.statistics.test_field bench.statistics.test_score
~~~

The [synthetic tests](test_roster.py) cover omitted or replaced binaries, changed support files, incomplete checks, ties and the exact win boundary. Passing these tests does not approve an entry, lock a winner or authorize timing the reserved files. An independent reviewer still needs to check each adapter, the host runtimes, library loading, compiler choices and eligibility.

## Independent timing control

The [identical-program check](noise.py) uses the selected Rattle executable and the fastest rival in the completed development replay. Each program competes only with itself. Run `bench.remaining.noise collect` under the bench profile, then `bench.remaining.noise report` under the rattle profile. Supply the same BASE, FIELD and combined results directory as for the development run.

For each executable and development file, draw the starting label, then alternate AB and BA for 24 pairs. Each pair uses the same input, executable and calibrated batch size, with one fresh process per label. Keep adjacent runs together and randomize the order of the pairs. Compare A with B and first with second separately. For each file, divide the two medians, repeat for the nearest-rank 95th percentiles and aggregate ratios across files by geometric mean. For either direction to pass, the larger-to-smaller ratio must be at most 1.02 for medians and 1.05 for the slower tail. These are checks of measurement noise on this host. Never pool them into the ranking.
