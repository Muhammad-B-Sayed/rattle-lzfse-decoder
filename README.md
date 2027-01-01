# rattle-lzfse

Rattle LZFSE decompresses files in Apple's LZFSE format. This repository
contains the formally verified x86-64 Linux decoder written in
[Rattle](https://github.com/anthropics/rattle).

## Apple silicon

On an Apple M3, the native Rust port averaged **3.158 GB/s across 73 files**.
It was **31.9% faster than the built-in macOS decoder** and **11.4% faster
than Crush** on one thread. It beat Crush on 69 files and won all 16 rounds
overall. See the [M3 benchmarks and per-file results](bench/results/apple-m3/README.md).

The Mac port matched the Linux decoder in all 5,142 test cases, including
the error and byte position for malformed files. The full formal proof
applies to the Linux version. The Mac port is a separate implementation.

## Linux

The scalar, AVX2 and AVX-512 implementations share one mathematical
definition of decoding. The proofs cover the output bytes on success
and the first error and its position on failure.

Rattle ranked **first among 33 decoder families** in a single-core test
on an AMD Ryzen 9 8945HS. Across 11 files held out from tuning, the
AVX-512 build averaged **2.200 GB/s**, 10.6% faster than Crush and
74.8% faster than Apple C. Rattle won all 64 complete passes.
The [results and raw measurements](bench/results/reserved/README.md)
cover in-memory V2 decoding on this machine. Each file has equal weight.

This is a research project. It supports uncompressed blocks, LZVN and both
LZFSE header versions. The decoder requires a final end marker and rejects
trailing bytes. See [compatibility with Apple](COMPATIBILITY.md) for other
intentional differences. Encoding is outside the current release.

## Build and check

These commands assume an independent machine. On the shared benchmark
host, use the [resource coordinator](docs/verification.md#shared-benchmark-host).

Use x86-64 Linux, [Bazelisk](https://bazel.build/install/bazelisk) installed
as `bazel`, and the Rattle revision in [UPSTREAM.lock](UPSTREAM.lock).
The first toolchain bootstrap can take several hours. Follow Rattle's
[build instructions](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/rattle/README.md#building-from-source)
for prerequisites. From the root of this repository, set up the sibling
checkout once. Skip this step if you already have the pinned compiler.

```sh
mkdir -p ../_toolchains
git clone https://github.com/anthropics/rattle.git ../_toolchains/rattle
git -C ../_toolchains/rattle checkout --detach 3237c1496bb7566637d2bacf51c67d8c984d4e56
(cd ../_toolchains/rattle/antt && rustup target add x86_64-unknown-linux-musl)
(cd ../_toolchains/rattle/rattle && ./bootstrap.sh)
```

Build the command-line decoder with proof checking enabled. This example
creates a complete uncompressed LZFSE stream and checks the decoded bytes.
It needs no external library.

```sh
bazel build //cli:rattle_lzfse
demo=$(mktemp -d)
printf 'bvx-\005\000\000\000hellobvx$' > "$demo/hello.lzfse"
bazel-bin/cli/rattle_lzfse decode "$demo/hello.lzfse" "$demo/hello.txt"
printf 'hello' | cmp - "$demo/hello.txt"
```

A successful `cmp` prints nothing. To build with a different toolchain
location, append `--override_module=rattle=/path/to/rattle/rattle` to the
Bazel command. Keep the same pinned revision.

| Bazel target | Purpose |
| --- | --- |
| `//cli:rattle_lzfse` | Decode a file or inspect a stream |
| `//cli:reference` | Run the compact reference decoder |
| `//cli:scalar` | Exercise the scalar caller-buffer decoder through a file adapter |
| `//cli:avx2` | Exercise the AVX2 caller-buffer decoder |
| `//cli:avx512` | Exercise the AVX-512 caller-buffer decoder |

Choose a target your CPU and operating system support. The optimized
executables do not select a fallback at runtime. Check the
[processor requirements](PROOF_SCOPE.md#processor-assumptions) first.

## Use

```sh
bazel-bin/cli/rattle_lzfse decode INPUT OUTPUT [--max-output N]
bazel-bin/cli/rattle_lzfse frames INPUT
bazel-bin/cli/rattle_lzfse lzvn-ops INPUT [--max-output N]
bazel-bin/cli/rattle_lzfse fse-tables INPUT [--max-output N]
bazel-bin/cli/rattle_lzfse lmd-stream INPUT [--max-output N]
```

Use ordinary files. The default output limit is 256 MiB. A decoding error
leaves the output file untouched. A write or close error can leave a partial
file. The inspection commands show block boundaries, LZVN instructions,
entropy tables and literal or match commands. Inspection logs can be much
larger than decoded output.

For in-memory use, [decode_into](sliced/src/lib.rt) takes an input slice
and a destination slice. It returns the number of bytes written and preserves
the unused tail on success. Discard the destination on error. See the
[buffer contract](docs/fast-contracts.md#public-theorem).

## Check against Apple

Apple's C library is a test dependency. To reproduce the comparison, use a
clean Git checkout of this project and both pinned upstream repositories.
The [verification guide](docs/verification.md) covers the reference build,
its required digest, proof tests and the full comparison suite.

```sh
python3 -B oracle/run_diff.py --selftest
python3 -B oracle/run_diff.py --candidate bazel-bin/cli/rattle_lzfse --timeout 40
```

The first command tests the reference library. The second checks the
actual decoder against expected results, including malformed streams.

## How the proof works

A match can read bytes that the same match just wrote. For example, if
the output ends in `ab`, copying six bytes from two bytes back must produce
the suffix `abababab`. The reference copies one byte at a time. The wide
implementations prove that their larger copies give the same result.

Start with the [format specification](SPEC.md), the
[shared definition](format/specs/Stream.antt) and the
[proof scope and assumptions](PROOF_SCOPE.md). The [code map](PORTING.md)
links each part of the decoder to its implementation. The proofs concern
the project's definition. We test compatibility with Apple's library
separately. Rattle and AnTT are research tools with
[documented limitations](https://github.com/anthropics/rattle/blob/3237c1496bb7566637d2bacf51c67d8c984d4e56/README.md#security-considerations).

## Acknowledgments

Thank you to **Namir** for supporting the independent technical review of
rattle-lzfse. That review led to stronger tests for output limits and for
how LZVN reuses match distances.

## License

[BSD 3-Clause](LICENSE). See [third-party notices](THIRD_PARTY_NOTICES.md)
for Apple LZFSE, the toolchain and benchmark sources.
