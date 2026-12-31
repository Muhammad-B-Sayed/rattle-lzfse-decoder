# What the comparison covers

The primary test asks how fast a single application thread can decode a
complete Apple V2 stream into memory supplied by the caller. We used the
same files, byte checks, output capacity and batch size for each program.
The [file assignments](../../sources/partition.json) separate development,
rehearsal and final measurement. No final file contributed a speed measurement
to program selection.

## Programs and builds

The [initial inventory](../../alternatives/README.md), [additional source checks](../../secondary/README.md)
and [ten follow-up projects](../../remaining/README.md) identify source
revisions, compiler choices and changes needed to call each implementation
on Linux. The [development manifest](../manifest.json) lists every admitted
executable hash. We kept the fastest eligible build in each family using
the full development panel. No program changes with the file.

- Rattle uses the [pinned compiler](../../../UPSTREAM.lock), whole-program
  optimization and the AVX-512 caller-buffer implementation. The
  [timed entry point](../../../probe/timing/src/main.rt) calls the decoder
  directly. The scalar and AVX2 implementations competed in development.
- The C and C++ builds use GCC 16.2.1 or Clang 23.1.5, with native code
  generation, O3 and link-time optimization. The chosen Apple build uses
  Clang. The chosen Crush program calls the project's C implementation
  through Rust. Its C objects use Clang and its final link uses LLD.
- Rust builds use rustc 1.101.0, release optimization for this CPU,
  fat link-time optimization and one code generation unit. Go uses
  1.27.1 with GOAMD64 v4. The Swift port uses Swift 6.4.4.
- The managed drivers use .NET 10.0.14 and Kotlin 2.2.21 on OpenJDK
  21.0.13. Their launchers restrict the processor count to one. The
  [build scripts](../../remaining/build_managed.sh) record the VM settings.
  Runtime housekeeping and garbage collection can still affect timings.
  The JVM buffer alignment follows its object layout settings. We did
  not observe a physical Java array address on every call.

The [reviewed clock setup](../../reserved/clock.md) applies to the
reserved run only. It leaves the working clock path unchanged and stops
the entire experiment on a clock fallback. The launchers, managed code,
libraries seen in a development decode, and supporting runtime files were
checked against their recorded hashes. This check cannot identify a
library loaded only for a particular input.

## Buffers and memory

For a decoded file of N bytes, the caller supplied 2N + 64 bytes. It
prepared a warmup buffer and four separate output buffers before timing.
Before each batch the expected region in each timed buffer contained
the bitwise opposite of the expected bytes. A successful length with
a skipped write would leave a wrong byte. The checks also cover guard
bytes where supported, input integrity and address and capacity stability.

A separate untimed check gave each of the 33 selected builds N + 64 bytes
on all 33 development files. Only lzfse_rust failed the fixed-capacity
condition. The [growth check](../../secondary/growth.py) found correct
output and a larger allocation on all 33 aligned inputs. The [capacity
calculation](../../alternatives/adapter-checks.md) explains why.

Rattle constructs the entropy tables and decodes literals during each
call. The [packed table](../../../packedbook/src/lib.rt) uses 384
eight-byte command entries, 1,024 four-byte literal entries and 360
two-byte counts. The literal buffer can hold up to 40,000 decoded
literals per block. These figures describe table contents, excluding
allocator overhead. Apple reuses caller scratch and clears it inside
the call. The Rust Vec baseline clears the destination inside each call.
CompressionWorkbench pays for temporary block arrays and stream writes.
Debar creates decoder memory on each call. Peak process memory in the
table includes the driver, runtime, input and all caller buffers.
It cannot isolate the number of bytes allocated inside a decoder.

## Compatibility outside the measured files

The primary files contain V2 data blocks and end markers. They do not
measure V1, LZVN, raw block or small-file performance. Ordinary GCC
Orbiscrude failed the 55 main checks. The Linux adaptation passed with
Clang and with GCC using `-fno-aggressive-loop-optimizations`. Upstream
indexes adjacent frequency arrays through the first array. Passing these
examples does not establish portable C++ behavior. Both adaptations
crashed on a separate V1 example. FreePascalOS also uses a Linux
adaptation. It, Granny Smith, Machlator, ClokeOS, Gaster, GraphyxOS and
Scion failed the extra V1 example. Gaster also failed the medium LZVN
and small incompressible examples.

The [cross-block checks](../../secondary/history.py) ask a second block
to copy from the first at 13 distances. For V1, all 13 failed on the
selected 7-Zip, ClokeOS, Compcol, Ferrosys, FreePascalOS, Gaster,
Granny Smith, GraphyxOS, Keramics, Machlator, Orbiscrude and Scion builds.
For V2, 7-Zip alone failed all 13. The [padding check](../../secondary/padding.py)
changed only the eight unused bytes at the start of each command stream.
With both prefixes zero, 7-Zip passed all 13 V2 cases. Changing just
one prefix to zero did not suffice. These examples remain separate from
the 55 Apple streams that every admitted program decoded correctly.

## Earlier cold calls

The [cold experiment](../../secondary/panel.py) started a fresh process
per file and build, skipped warmup and measured one decode. It covered
33 development files and 30 passes, or 9,900 calls. It used an earlier
ten-build selection. These results do not establish a cold-call ranking
for the final 33 builds.

| Earlier build | GB/s |
| --- | ---: |
| `avx2` | 2.783 |
| `crush-clang-rustc` | 2.483 |
| `zazz-clang` | 2.290 |
| `ferro1-rustc` | 2.231 |
| `rust-rustc` | 1.817 |
| `apple-clang` | 1.607 |
| `ex-clang` | 1.061 |
| `compcol-rustc` | 0.896 |
| `seven-gcc` | 0.772 |
| `kerhead-rustc` | 0.154 |

## Exclusions and unmeasured costs

Refract required readable padding after the compressed input. The
data-recovery-win reader failed the main files. Neither enters the score.
APIs that must allocate a separate complete result, such as
go-compressions/lzfse, have a different output contract. We did not
time those APIs against an allocating Rattle call. Separate measurements
of decoder-only allocations and cold calls for the expanded field also
remain open. The ranking covers warmed calls into caller-provided memory.

The public searches on December 31 found no new decoder families since
the previous survey. Compcol 0.8.4 left the LZFSE source files unchanged.
We measured the pinned 0.8.3 build. The file-format package identifies
LZFSE files by type. It does not supply another decoder. The ranking
covers the tested programs only.
