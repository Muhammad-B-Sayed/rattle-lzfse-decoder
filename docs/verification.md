# Building and verifying the decoder

The [quick start](../README.md#build-and-check) builds a complete decoder.
The steps below cover three different questions. Do the proof obligations
hold? Do the programs agree with the reference on real files? Can we
reproduce the reported measurements?

## Run the proof checks

Run commands from the repository root. The root [Bazel module](../MODULE.bazel)
uses the compiler at `../_toolchains/rattle/rattle`. The builds check proofs
and disable fallback. Keep proof checking enabled for builds you use as
evidence.

```sh
bazel build //format/claims //format //lzvn //fse //decoder //cli:reference //cli:rattle_lzfse
bazel test //args:args_test //render:render_test //format:format_test //lzvn:lzvn_test
bazel test //weights:weights_test //tables:tables_test //backward:backward_test \
  //format/steps:steps_test //format/copies:copies_test
```

The following additional checks run the optimized implementations. Verify
[CPU and operating system support](../PROOF_SCOPE.md#processor-assumptions)
before running wide executables.

```sh
bazel build //cli:scalar //cli:avx2 //cli:avx512
bazel test //lmd:lmd_test //wide:wide_test //fastcopy:avx2_test //fastcopy:avx512_test
```

The [scalar](scalar-verification.md) and [wide](wide-verification.md) guides
explain how to inspect the proof inputs, machine code and verdicts. A passing
command-line test alone cannot establish that a particular kernel ran.

## Build the Apple reference

The comparison needs Python 3.11 or later, Git, a C compiler, CMake and Ninja.
Run this once in a clean checkout with the pinned Rattle tree in its default
location. Use [UPSTREAM.lock](../UPSTREAM.lock) to check the revisions.

```sh
mkdir -p ../_toolchains
git clone https://github.com/lzfse/lzfse.git ../_toolchains/lzfse
git -C ../_toolchains/lzfse checkout --detach e634ca58b4821d9f3d560cdc6df5dec02ffc93fd
cmake -S ../_toolchains/lzfse -B ../_toolchains/lzfse/build -G Ninja \
  -DCMAKE_POLICY_VERSION_MINIMUM=3.5 -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=ON
cmake --build ../_toolchains/lzfse/build
sha256sum ../_toolchains/lzfse/build/liblzfse.so
```

The [manifest](../oracle/phase2.json) pins this exact reference library.

```text
0fbff8b42cbb864e624305aacc6fba0ede05fe07608e674eaff7725adf2f10a5
```

The recorded build used GCC 16.2.1 and CMake 4.5 on Linux x86-64. A different
compiler or linker can produce a different digest from the same sources.
The tests reject an unrecognized binary. Keep that check intact. Changing a
pin requires separate review of the new reference and expected results.

## Compare a real decoder

First check that the reference handles all five tags. Then supply the actual
executable. For the full suite the driver records the Git revision and reads
files from both clean upstream checkouts. If you downloaded a source archive,
use a Git checkout for this part.

```sh
python3 -B oracle/run_diff.py --selftest
python3 -B oracle/run_diff.py --candidate bazel-bin/cli/rattle_lzfse --timeout 40
```

To test the optimized implementation on a compatible CPU, replace the
candidate path with `bazel-bin/cli/avx2` or `bazel-bin/cli/avx512`. The
[verification driver](../oracle/README.md) checks successes, failures,
diagnostics and intermediate records. The [compatibility ledger](../COMPATIBILITY.md)
explains how ambiguous C results are handled. The suite includes large
output and sparse-file tests. Allow adequate temporary space.

## Check published measurements

The [results and data](../bench/results/README.md) include a standalone
Python calculation. It only needs the checked-in measurements. Rebuilding
the complete field takes separate compilers, input archives and the
[benchmark protocol](../bench/README.md).

## Shared benchmark host

The original lab uses an external resource coordinator at `../_coord/gate.py`.
It is separate from the decoder and is not part of the source package.
On that host, check its status before each job. Run builds, proof checks,
tests and reference compilation with the `rattle` profile. Use `bench` for
timing. Never run one gate inside another.

```sh
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- \
  bazel build //cli:rattle_lzfse
```

Some scripts in the detailed research notes require this coordinator,
previously saved binaries and the original measurement environment.
The standalone build, decoder, reference comparison and CSV check do
not require the coordinator on an independent machine.
