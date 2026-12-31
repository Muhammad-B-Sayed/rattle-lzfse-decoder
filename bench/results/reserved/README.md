# LZFSE throughput on the reserved files

Rattle ranked **first among 33 decoder families** on the 11 reserved files.
The AVX-512 build decoded **2.200 GB/s** on one AMD Ryzen 9 8945HS core.
That was 10.6% faster than Crush and 74.8% faster than Apple C.
Rattle beat all 32 rivals in every one of the 64 complete passes.

The test covers in-memory decoding of Apple V2 streams on x86-64 Linux.
Each file carries the same weight. The speed of a particular file can
differ from the overall result.

## Check the result

From the repository root, run both checks with Python 3.11 or later.
They use the standard library. The first checks how we chose one build
per family. The second recalculates the final ranking and win counts.

~~~sh
python3 -B bench/results/verify.py
python3 -B checks/verify_reserved.py
~~~

The [batch data](batches.csv.gz) preserve the order, elapsed nanoseconds,
call count, decoded size, peak process memory and host observations.
The [file results](files.csv) give decimal MB/s and GB/s, median time per
call and the nearest-rank 95th percentile. Each time observation averages
the four calls in one batch. The [manifest](manifest.json) identifies
the selection, original split, host configuration, random seeds and data
digests. The checks reproduce the arithmetic. Repeating the experiment
also requires the original inputs, programs and machine settings.

## Ranking

| Rank | Decoder | Selected build | GB/s |
| ---: | --- | --- | ---: |
| 1 | Rattle | `avx512` | 2.20005 |
| 2 | Crush | `crushhead-clang-rustc` | 1.98955 |
| 3 | Zazzcat | `zazz-clang` | 1.81927 |
| 4 | Ferrosys | `ferro1-rustc` | 1.77633 |
| 5 | BytesCompression | `bytes-swift` | 1.60336 |
| 6 | lzfse_rust | `rust-rustc` | 1.44822 |
| 7 | Prax | `prax-gcc` | 1.36536 |
| 8 | Blacktop | `cgo-clang` | 1.27988 |
| 9 | Apple C | `apple-clang` | 1.25857 |
| 10 | Orbiscrude, Linux adaptation | `orbis-relaxed-gcc` | 1.16973 |
| 11 | xxfclib | `xxfclib-gcc` | 1.14223 |
| 12 | Gaster | `gaster-gcc` | 1.02933 |
| 13 | Compcol | `compcol-rustc` | 0.99659 |
| 14 | Bitten | `bitten-gcc` | 0.95804 |
| 15 | iOSStore | `ios-clang` | 0.90745 |
| 16 | lzfse-ex | `ex-clang` | 0.81309 |
| 17 | GraphyxOS | `graphyx-clang` | 0.69137 |
| 18 | Debar | `debar` | 0.67741 |
| 19 | Scion | `scion-gcc` | 0.65785 |
| 20 | ClokeOS | `cloke-clang` | 0.64681 |
| 21 | 7-Zip | `seven-gcc` | 0.63162 |
| 22 | OTEZIP | `ote-gcc` | 0.57536 |
| 23 | Granny Smith | `granny-clang` | 0.55581 |
| 24 | Ruvm | `ruvm-rustc` | 0.52859 |
| 25 | go-hfsplus | `hfsplus-go` | 0.50845 |
| 26 | Machlator | `machlator` | 0.47186 |
| 27 | go-apfs | `apfs-go` | 0.46796 |
| 28 | Rushido | `rushido` | 0.45522 |
| 29 | FreePascalOS, Linux adaptation | `pascal` | 0.39331 |
| 30 | Hashido | `hashido` | 0.38231 |
| 31 | apfs-mac | `apfs_mac` | 0.33259 |
| 32 | CompressionWorkbench | `workbench` | 0.24183 |
| 33 | Keramics | `kerhead-rustc` | 0.08520 |

## Repeatability

Rattle led by more than 5% against every rival in 62 of 64 passes.
The overall geometric mean also cleared 5% against each rival.
The observed 10.6% average lead over Crush cleared 10% in only
38 passes, below the 50 required for that stronger claim.

A pass counts at a margin only when Rattle exceeds it against every
rival on that same pass. Ties do not count. A supported margin requires
at least 50 such passes and the same strict margin in the geometric
mean against every rival. The [decision rule](../../statistics/pass-design.md)
accounts for testing eight margins across 32 rivals and the joint result.

| Required lead | Passes beating every rival |
| ---: | ---: |
| 0% | 64 |
| 1% | 64 |
| 2% | 64 |
| 5% | 62 |
| 10% | 38 |
| 20% | 0 |
| 50% | 0 |
| 100% | 0 |

The [scores](score.json) include all 64 paired ratios per rival, individual
and joint counts, corrected lower bounds and a separate sensitivity check.
We resampled 11 whole files with replacement 100,000 times, keeping the
paired passes together. The middle 95% of the resulting Rattle-to-Crush
throughput ratios ran from 1.044 to 1.159. This describes dependence
on the mix of files. It does not decide the winner.

This comparison covers the fixed 11 files, frozen builds and recorded run on this host. The bound describes repeatability during this run. It gives no confidence bound on mean speed for other files or future runs.

## Results by file type

The [full breakdown](classes.csv) covers all 33 families. Rates are
geometric means in GB/s within each class. The overall score gives
each file equal weight, so the three ELF binaries count separately.

| Class | Files | Rattle | Crush | Apple C |
| --- | ---: | ---: | ---: | ---: |
| Source code | 2 | 2.354 | 2.032 | 1.182 |
| ELF binaries | 3 | 1.732 | 1.561 | 1.059 |
| Text | 2 | 2.499 | 2.133 | 1.193 |
| JSON | 2 | 4.499 | 3.792 | 2.604 |
| Other, both fonts | 2 | 1.268 | 1.372 | 0.886 |

Rattle led on nine files. Crush led on both fonts, by 10.7% on
`fonts-ipaexfont` and 5.8% on `fonts-liberation`. Rattle reached
92.4% of Crush's throughput across those two files.

## Test conditions

The [development comparison](../README.md) selected one fixed program
per family by the lowest geometric mean of seconds per byte over 33 files.
All 68 builds passed 55 untimed byte and length checks. The selected
33 builds passed the same 55 checks again. The [assignment](../../sources/partition.json)
was fixed before tuning. The 11 integration files served for one rehearsal.
No rehearsal times enter this table.

Each of the 64 passes used a fresh random seed, randomized file order
and randomized program order within each file. Each batch ran in a fresh
process on logical CPU 6, with three warmup calls followed by four decodes
into separate buffers. The capacity was twice the original size plus
64 bytes. The comparison includes necessary initialization, scratch work,
resets and output copies. It excludes file access and validation. All
23,232 batches and 92,928 measured calls count. No samples were removed.

The [host summary](host.json) reports activity on the other logical CPU
sharing the core, CPU 14. The median of the per-pass median frequencies
was 4983 MHz. Recorded temperatures ranged from 66.5 to 81.1 °C.
Peak memory includes the runtime, input, reference bytes, scratch and
all caller buffers. It does not isolate the decoder's own allocation.

See the [measurement protocol](../../README.md), [clock checks](../../reserved/clock.md)
and [implementation notes](notes.md). The [proofs](../../../PROOF_SCOPE.md)
cover decoder behavior. The performance result is an observation on this host.
