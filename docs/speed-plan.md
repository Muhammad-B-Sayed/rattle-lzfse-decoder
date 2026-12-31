# Phase 4 performance and benchmark plan

Start after [Phase 3](fse-plan.md) passes the full format suite. The goal
is to beat optimized Apple C, independent Rust and the fastest other
qualified decoders on the same real streams. See the later
[development results](../bench/results/README.md).
The [proof design](fast-contracts.md) sets the proposed destination and
copy contracts. The [timing protocol](../bench/README.md) proposes
the split and decision rule for separate review.

## One answer for every path

Define `decode_into(src, dst)` using the same `specs.decode` as Phase 3,
with limit `dst.len()`. Given disjoint slices, prove that success returns
the exact byte count and bytes and preserves the rest of the destination.
Failure returns the same reason and position with no usable count. Scratch
contents may change on failure. The allocating API and CLI retain their
existing publication rules. No double decode or pre-validation.

1. First prove a scalar slice writer. The caller initializes the whole
   destination. Its logical history ends at the current cursor. Each
   command must preserve the suffix from the admitted block end onward.
   Block success restores the suffix from the logical cursor. Avoid
   per-byte remainders and vector growth. Audit the emitted checks.
2. Isolate copy kernels in `wide/`. Literal loads stay inside the supplied
   source. Match loads fit [0,end), stores fit [cursor,end), and only
   committed history affects the logical output. For D ≥ W read W bytes
   before each store. At D = W the next load must see that store.
3. For D = 1 broadcast a byte. For 1 < D < W use the
   [bounded doubling rule](fast-contracts.md#copy-laws-and-vector-paths).
   Start at the original period. Only advance by the proved valid part
   of each store. Initialized scratch may occupy unused lanes. Require
   W bytes of room to the block end or use narrower or exact copies.
   Consider constant swizzles or proved leaf assembly for D in 2 through
   15. Check the actual lowering of every shuffle.
4. Keep four literal states in locals. Check zero total width first
   with no payload load, then use an eight-byte window only for at least
   64 bits above the floor. Otherwise use exact reads. Literal quartets
   use at most 40 bits and L, M and D together use at most 54. Prove
   each step in order, including short reads on the switch to exact
   decoding, saved command positions and zero-width state changes.
5. Both scalar and AVX2 builds require x86-64-v3. Choose distinct
   kernels by dependency, then audit the reachable instructions.
   The AVX-512 build needs the full
   [processor and OS check](fast-contracts.md#executables-and-correctness-checks)
   including VBMI, VBMI2, VNNI and VPOPCNTDQ. Refuse to execute on an
   unsupported host. Keep assembly small, total and leaf-only. No
   unproved decoder shortcut in the benchmark adapter.

Run the complete comparison on each variant and separately check the
[direct memory protocol](slice-protocol.md). Check the budget certificate
for large CLI limits. Keep any unverified guard-page experiment separate
from the required verified executables. Cover exact and spare space,
limits, histories crossing block kinds, alignment and all tails. Repeat
proof, shared-rule and output mutations for each changed path. Require
proof design and implementation reviews before speed claims.

## Competitor selection

The correctness oracle stays pinned. Compile a separate speed build of
[Apple C](https://github.com/lzfse/lzfse/tree/e634ca58b4821d9f3d560cdc6df5dec02ffc93fd)
and use [lzfse_rust 0.2.1](https://docs.rs/lzfse_rust/0.2.1/lzfse_rust/)
as the required Rust baseline. Neither may be omitted from the primary
comparison. Test the fastest documented in-memory API for each.

The initial GitHub and crates.io survey found the following additional
candidates. These are leads for qualification, with no assumed ranking.

| Candidate | What to check |
| --- | --- |
| [Zazzcat C](https://github.com/david-brandt-the-icelander/lzfse-compression/tree/ffc2935f07c7ae363fbb3457cc358ee22051fc90) | Independent C implementation. Include its fastest compatible decode path. |
| [lzfse-ex](https://github.com/YadeWira/lzfse-ex/tree/c351933249368916003b48b97bff9062993ce280) | Test this C fork separately and identify which decoder code differs. |
| [ferrosys-lzfse 0.10.1](https://crates.io/crates/ferrosys-lzfse/0.10.1), [crushlzfse 0.1.0](https://crates.io/crates/crushlzfse/0.1.0), [compcol 0.8.3](https://docs.rs/compcol/0.8.3/compcol/lzfse/) | Check implemented tags, caller buffers, streaming costs and any shared backends. |
| [Go](https://github.com/go-compressions/lzfse/tree/3ec23573833e7423384dc886d0a1d87112534080) | Check native build, supported streams and allocation model. |
| [Swift lzfse2](https://github.com/raliclo/lzfse2/tree/a0ce6dccb1bcfdadc2f2a4906ad3e756d726f4b8) | Evaluate its own standard-stream decoder on Linux, excluding private formats and Apple wrappers. |

Refresh the search before freezing the benchmark. Include newly found
independent decoders and report every exclusion with evidence. Record
upstream revision, package checksum, compiler, flags, adapter diff,
thread count and format coverage. Separate wrappers of the same backend.
If a decoder supports only part of the corpus, publish its results for
that part without counting missing cases as wins. If an important decoder
cannot run here, limit the claim to the tested field and host.

Build C with `-O3 -march=native -DNDEBUG -flto`. Try GCC and Clang with
working linkers and keep the faster eligible result under a predeclared
selection rule on development inputs. Build Rust release binaries with
`-C opt-level=3 -C target-cpu=native`, fat LTO, embedded bitcode and one
codegen unit. Apply flags through the release profile and record effective
rustc lines. Use each other language's optimized release mode. Preserve
semantics and validation in every adapter. Record Rattle's whole-program
O3 verdict and effective target flags. Check the final binaries actually
use the intended libraries, dispatch and instruction sets.

## Test protocol

- Freeze a content-addressed corpus and partition before tuning. Keep
  60% for development, 20% for integration and 20% unseen until the audit,
  grouped by source to keep related files together. Use 11 distinct
  held-out families with one multi-MB file from each. Silesia
  alone is too small for this split. Record licenses, fetch
  instructions or reproducible generation, raw and encoded hashes, sizes,
  block kinds and counts. Use Silesia or licensed multi-MB text, source,
  JSON and ELF files. Include binaries with mixed content, long histories,
  highly repetitive data and incompressible bytes. Use genuine Apple LZVN
  files below 4 KiB. Verify their tags. Report raw blocks, converted v1,
  stress cases and small files separately from real multi-MB v2 files.
- Encode once outside timing with the pinned Apple encoder. Verify exact
  bytes and counts against the original on every implementation. Include
  mixed streams. Use identical compressed bytes, output capacity with spare
  room, input alignment policy and preallocated scratch across trials where
  supported. Retain Apple's scratch clearing on every call. Use Zazzcat's
  [reusable decoder](https://github.com/david-brandt-the-icelander/lzfse-compression/blob/ffc2935f07c7ae363fbb3457cc358ee22051fc90/include/lzfse_zazzcat.h#L101-L116)
  for the reusable-buffer test.
  Keep allocation-required APIs visible in a separate comparison
  with the equivalent allocating Rattle API. Include normal table construction,
  dispatch and validation in each decode. Do not cache a prior decode or
  skip writes. Use a new process per batch. Verify output
  after timing and consume every result so the compiler cannot remove work.
  File I/O, process startup, compression and report generation are outside.
- Use the shared coordinator. Check status first. All Rattle builds, proofs
  and correctness work use the exclusive `rattle` profile. Run release
  timings only under `bench`. Never nest gates. Pin one physical core,
  record its SMT sibling activity, CPU, OS, compiler versions, frequency
  policy and thermal state. Keep multithreaded results separate. Calibrate
  timer overhead and batch length. Report cold runs and warmed batches
  separately. Rotate contenders in reproducibly randomized paired rounds.
- Freeze the batches, warmup, exclusions and metric before opening held-out
  results. Use 30 paired passes for selection and 64 for the final score.
  Report median and p95 time, decoded decimal MB/s and GB/s, small-file
  latency, peak memory and fallback counts. Publish individual files,
  per-class ratios, losses and the paired geometric mean of speed ratios on
  the frozen multi-MB set. Use one primary file per family. Average paired
  log ratios over 64 passes and give each family equal weight. Resample
  sources as clusters with paired observations intact, using at least
  100,000 bootstrap draws and a published seed for sensitivity only.
  Do not use those draws to declare a win. Lock the competitor list
  and the primary comparison before measuring the held-out files.
- Require byte equality first. The earlier proposal used the 0.05/K
  bootstrap quantile for each of K primary comparisons. The review found
  excessive false wins with ten independent sources. Do not use that rule
  for a 95% claim. Use the [fixed-file rule](../bench/statistics/pass-design.md).
  A field win requires a corrected majority beating all rivals in the same
  passes and every overall geometric mean strictly above the same margin.
  Do not select a different fastest Rattle build per
  file after measuring. Report each loss and the number of comparisons.
  Pin the tested build and raw results for a separate benchmark audit.
  Replacing inputs or changing flags after looking at held-out results
  requires a fresh holdout. Do not present a machine-specific result as
  a universal record.

If we lose, identify the limiting loop with counters, generated code and
controlled changes. Separate table setup, bit refills, copy cost, branch
misses and memory bandwidth. Compare an isolated operation with a measured
ceiling on the same hardware. Attribute at least 90% of measured run
time to nonoverlapping regions. For each, divide its work by the best
justified throughput ceiling. Show the assumptions, including possible
overlap, and count unaccounted time as zero in the optimistic prediction.
Validate the prediction against the measured build before extrapolating.
A fast microbenchmark alone does not establish an upper bound. If the
optimistic total could still win, the performance work stays open.
If the evidence establishes a limiting resource, publish the gap and
supporting measurements, obtain explicit review of the shortfall and leave
the speed goal marked unmet. Phase 5 waits for the Phase 4 decision.
