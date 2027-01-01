# LZFSE decompression on Apple silicon

The native Rust port averaged **3.158 GB/s** on one Apple M3 running
macOS 26.6.2. It beat the built-in macOS decoder by 31.9% and Crush by
11.4% across 73 files. It led Crush on 69 files and in all 16 rounds
across the full set. Crush was faster on three fonts and the FFmpeg
utility `qt-faststart`.

| Decoder | GB/s |
| --- | ---: |
| Rattle LZFSE, native Rust port | 3.158 |
| Crush, Rust interface | 2.835 |
| Crush, C interface | 2.834 |
| Zazzcat | 2.487 |
| macOS Compression framework | 2.395 |
| Apple open-source C library | 1.673 |

The two Crush interfaces call the same C decoder. The macOS result
measures the decoder built into the operating system. The Apple C row
measures the separately compiled open-source library.

## How we measured

We used one thread and decompressed into memory. Each batch timed four
decodes after three warmups. Startup and file I/O were outside the timer.
We rotated the program order and checked each output against the original
bytes. We used the [55 earlier inputs](../../sources/README.md) and 18
additional package files. All 73 files had been measured before.

For each file, we divided the uncompressed bytes in a batch by its median
duration across rounds. The table shows the geometric mean of those speeds,
giving each file equal weight. To check the percentages, use the higher-precision
speeds in [files.csv](files.csv). Divide the port's mean by the other
decoder's mean, subtract one and multiply by 100.

## Rebuilding Crush on the Mac

We ran 12 more rounds with the same port and added two builds of
[Crush](https://github.com/ecc521/crush-lz/tree/bca07419f3ecbacbd43197f67a3332b621842bba)
compiled on the M3. The port averaged 3.254 GB/s, 11.3% faster than the
fastest Crush build at 2.924 GB/s. Columns marked "retest" or "Rebuilt"
in the CSV belong to this second run. Compare speeds within each run.
[Round results](rounds.csv) show the lead over the fastest Crush build
in each round, using the same file weighting.

## Correctness

The Mac port matched the Rattle decoder on 918 desktop cases and 4,224
additional cases. We compared the restored bytes on success and the
error and byte position on failure. The [full proof](../../../PROOF_SCOPE.md)
covers the original Linux decoder. This report documents the separately
tested Mac port. The public source tree contains the Linux implementation.
