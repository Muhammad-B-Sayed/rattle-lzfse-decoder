# Development results on Linux x86-64

See the [reserved-file comparison](reserved/README.md) for the final
ranking. The results below show how we chose the programs for that test.

Rattle reached **2.811 GB/s** on a single AMD Ryzen 9 8945HS core.
On this set of 33 files it decoded 17.1% faster than Crush, the fastest
rival, and 82.4% faster than Apple's open-source C implementation. Rattle
won all 30 passes. Its smallest lead over any external build in a complete
pass was 14.3%.

## Check the numbers

Run this from the repository root with Python 3.11 or newer.

```sh
python3 -B bench/results/verify.py
```

The [checker](verify.py) verifies the [file digests](manifest.json), reads
[67,320 timed batches](batches.csv.gz) and recomputes the [2,244 per-file
results](files.csv). It selects the fastest build in each family and
recalculates the overall ranking and the win count. It needs neither
the toolchain nor the original test files. The CSVs support checking
the arithmetic. Repeating the measurements requires the original inputs
and the [timing protocol](../README.md).

## What ran

We tested 68 builds in 33 decoder families. Each had to return the exact
length and contents of all 55 files before timing. The selected 33
builds passed all 55 checks again. The [fixed split](../sources/partition.json)
keeps 11 integration and 11 final files out of the development run.
The [compressed inputs](../sources/encoded.json) contain V2 blocks and
end markers. The results do not measure V1, LZVN or raw block speed.

For each build and file we started a fresh process, warmed it up three
times and timed four decodes into separate caller buffers. Each buffer
had room for twice the original file size plus 64 bytes. The work
included required allocations, resets and output copies. File reads
and checking the returned bytes happened outside the timer. We changed
the file and program order randomly on every pass. We used four calls
after one and two failed the [clock checks](../timing.md).

Each file has equal weight in the geometric mean of decoded bytes per
second. The selection uses exact products of batch times and keeps one
build per family for the whole comparison. The table reports decimal
gigabytes per second. Peak memory in the CSVs covers the whole process,
including buffers and the runtime. The median and 95th percentile use
the average time per call within each batch.

## Results by family

| Rank | Decoder | Selected build | GB/s |
| ---: | --- | --- | ---: |
| 1 | Rattle | `avx512` | 2.81097 |
| 2 | Crush | `crushhead-clang-rustc` | 2.40088 |
| 3 | Zazzcat | `zazz-clang` | 2.24574 |
| 4 | Ferrosys | `ferro1-rustc` | 2.14948 |
| 5 | BytesCompression | `bytes-swift` | 2.07364 |
| 6 | lzfse_rust | `rust-rustc` | 1.73988 |
| 7 | Prax | `prax-gcc` | 1.66893 |
| 8 | Blacktop | `cgo-clang` | 1.56932 |
| 9 | Apple C | `apple-clang` | 1.54110 |
| 10 | Orbiscrude | `orbis-relaxed-gcc` | 1.47694 |
| 11 | xxfclib | `xxfclib-gcc` | 1.41974 |
| 12 | Gaster | `gaster-gcc` | 1.30668 |
| 13 | Bitten | `bitten-gcc` | 1.21841 |
| 14 | Compcol | `compcol-rustc` | 1.18132 |
| 15 | iOSStore | `ios-clang` | 1.13252 |
| 16 | lzfse-ex | `ex-clang` | 1.02609 |
| 17 | GraphyxOS | `graphyx-clang` | 0.85933 |
| 18 | Scion | `scion-gcc` | 0.84508 |
| 19 | Debar | `debar` | 0.82870 |
| 20 | ClokeOS | `cloke-clang` | 0.80890 |
| 21 | 7-Zip | `seven-gcc` | 0.76285 |
| 22 | OTEZIP | `ote-gcc` | 0.74027 |
| 23 | Granny Smith | `granny-clang` | 0.70458 |
| 24 | go-hfsplus | `hfsplus-go` | 0.64812 |
| 25 | Ruvm | `ruvm-rustc` | 0.64581 |
| 26 | Machlator | `machlator` | 0.58838 |
| 27 | Rushido | `rushido` | 0.55710 |
| 28 | go-apfs | `apfs-go` | 0.54992 |
| 29 | FreePascalOS | `pascal` | 0.46352 |
| 30 | Hashido | `hashido` | 0.45181 |
| 31 | apfs-mac | `apfs_mac` | 0.38490 |
| 32 | CompressionWorkbench | `workbench` | 0.28834 |
| 33 | Keramics | `kerhead-rustc` | 0.14661 |

## Variation and individual files

- [Timing order](identical.json). We ran each of the two leading programs
  against itself with two labels, alternating the order over 24 pairs
  per file. The largest difference by label or order was 0.13% for
  medians and 2.24% for 95th percentiles. The limits were 2% and 5%.
- [Host activity](host.json). All 30 passes count. The two logical CPUs
  sharing the core were 6 and 14. We ran on CPU 6. Grouping passes
  afterward by activity on CPU 14, the lead over Crush was 16.4% in
  the quieter half and 17.8% in the busier half.
- [File mix](sensitivity.json). We sampled 33 whole files with replacement
  100,000 times, keeping the paired measurements together. The middle
  95% of the leads over Crush ran from 14.6% to 19.6%. This describes
  sensitivity to these files only.
- Crush won the Lato font file. Rattle reached 95.8% of the selected
  Crush build's throughput on that input. Every other file favored
  Rattle against every rival build.
- The AVX2 and AVX-512 Rattle builds reached 2.804 and 2.811 GB/s
  respectively. Their small difference does not establish which
  instruction set is faster on another workload.

## Scope of the comparison

The [initial comparison](../drivers.md), [embedded decoders](../secondary/README.md)
and [final ten projects](../remaining/README.md) document the builds
and adaptations. The fastest of the last ten was the Linux adaptation of
Orbiscrude at 1.477 GB/s. Its original GCC configuration failed the main
checks. Clang and a GCC build with aggressive loop optimizations disabled
passed V2. Both adaptations crashed on a separate V1 example. These
observations concern the tested ports. Granny Smith, Machlator and
FreePascalOS also failed the extra V1 cases.

For proof obligations and limits, see [what the decoder proves](../../PROOF_SCOPE.md).
The speed numbers describe the in-memory decoder. File I/O and the
command-line adapter have different costs.
