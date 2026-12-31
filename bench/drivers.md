# Reproducing the development panels

## Full comparison

Use `--field` on both `bench/native/build.py` and `bench.development`
in the commands below. This selects all 27 native configurations plus
the three Rattle builds. The [panel](native/panel.py) groups them by
decoder. The field includes both 7-Zip compilers, both Keramics builds,
both Ferrosys versions, the Anay and Verg forks and the repaired Nabil fork.
The executable name `nabil-comments-rustc` identifies that repair.
The [builder](native/additional.py) checks the original, removes one
stray plus sign on each of five documentation lines, and checks both
the resulting source and the saved diff. No executable statement changes.

The Rust builds copy [pinned Cargo locks](native/locks) into the private
driver directories. Populate the local Cargo cache first. Cargo uses
`--frozen` to prevent network access or dependency changes during a build.
The 7-Zip adapter uses the common C request loop and a [bounded C++ stream](native/seven.cpp).
The [Keramics adapter](native/keramics.rs) checks the reported output size.
Inspect the emitted instructions again after changing the compiler or flags.

The historical build 34 field run used additional scripts outside the
checkout. See the [current comparison](results/README.md) for the expanded
field. Rebuild, qualify and run the entire
panel together before selecting any programs. The smaller panels below are
useful for testing the measurement code but cannot establish a field win.

Run the separate format smoke check **after** the 55-file qualification
when checking the full panel. The smoke command returns a failure if a
decoder cannot handle a smaller example. Keep that report even when the
decoder passes all primary files. The first full rebuild produced four
such results, described in the [adapter notes](alternatives/adapter-checks.md).
The smoke command continues to fail on these examples. It never marks a
failed example as passed.

## Smaller panels

This panel tests the timing equipment on 33 development families. It includes
three proved decoders, Apple C and three other C implementations, plus two
Rust implementations. The C builds use both GCC and Clang. For lzfse-ex we
also exercise its status API. Every build must decode all 55 inputs before
it can enter this panel. Further engines and any change to the decoders
require a fresh paired selection run. These results cannot select the final
field or establish a speed claim.

The extended panel adds the second Crush revision, both revisions of the
Rust wrapper with the C code built by each compiler, and the compcol
streaming decoder. To prepare that panel, add `--extended` to both
`bench/native/build.py` and `bench.development`. Use a separate run
directory. The checker expects 19 native programs and three Rattle
programs. No successful subset can pass for the extended panel. Keep
the two interfaces and two revisions together when ranking Crush.

For the Rust wrapper, Cargo builds the C library with its own build
script. The GCC build emits link-time optimization objects. On this
toolchain the Rust library contains those objects but its archive index
lacks the entry for `crushlzfse_decode_buffer`. The original archive
made by `gcc-ar` has that entry. Pass that library to the final link
only. Putting it in every Rust invocation would make the build script
depend on its own output. Both C versions keep optimization enabled
and use the original decoder code.

Run at the repository root with a private directory in `$POOL`. Its
`sources`, `apple-pool` and `alternatives/checked` directories hold the
[originals and packets](sources/README.md) and [archives](alternatives/README.md).
Set `$RUN` to a new output directory for each build. The commands below assume this
checkout lives under the shared projects directory. Keep compiler logs and
source archives local.

```sh
export POOL RUN
mkdir "$RUN"
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- bash -ec '
  python3 -B -m unittest -v bench.test_requests bench.test_development \
      bench.statistics.test_score bench.statistics.test_development bench.statistics.test_field \
      bench.sources.test_partition checks.test_wide_audit
  gcc -O2 -march=x86-64 checks/host.c -o "$RUN/host"
  "$RUN/host" wide
  bazel build //probe/timing:scalar //probe/timing:avx2 //probe/timing:avx512
  python3 -B bench/native/build.py "$POOL/alternatives/checked" "$RUN/bin"
  python3 -B -m bench.audit "$RUN/rattle"
  python3 -B -m bench.native.audit "$RUN/bin" "$RUN/native"
  python3 -B -m bench.controls "$RUN/bin"
  python3 -B -m bench.qualify "$POOL/sources" "$POOL/apple-pool" \
      "$RUN/qualified.json" --rattle --native "$RUN/bin"
  python3 -B -m bench.smoke --rattle --native "$RUN/bin" > "$RUN/smoke.json"
'
```

## What each process does

The request starts with `LBT1`. The next four bytes specify the mode, source
and destination address residues modulo 64, and a zero byte. Four little-endian
32-bit words give compressed size, raw size, destination capacity and call
count. The compressed input and original bytes follow. The decoder gets the
input and a destination of the advertised capacity. The driver reserves the
original bytes for preparation and checking.

Mode 0 runs without clocks. Modes 1 and 2 measure warm and cold calls.
Mode 3 reads the two clocks. Mode 4 walks the slots and stores counts.
Modes 0, 1, 3 and 4 run three real warmup calls on a separate slot. See
[timing.md](timing.md) for the exact order. Standard output contains
`OK nanoseconds src dst capacity count` on one line. Only untimed success
can report zero. Request, validation and clock failures exit with codes
3, 4 and 5 where handled. The controller rejects all failures and stderr.

The fault test builds temporary copies of the drivers. On a three-call
literal fixture it changes only the middle call. First it copies all 17
bytes. Then it skips byte 8 and reports 17. Finally it copies the full
payload and reports 16. The original checks must accept the first
case and reject the next two. The untimed drivers also reject a wrong
reference, a wrong length and a short request.

Inspect both sets of disassemblies. The native checker records the clock
and decoder calls, slot writes, loop strides and branches connecting the
loops to clock reads. A path through the instructions proves connectivity
only. Inspect which branches the mode selects. The Rattle checker also
matches the proved binary, the selected provider, vector instructions and
the standalone theorem actions.

## Timing development files

Pin logical CPU 6 on this host. Its sibling is 14. Check the gate before
every invocation. The controller refuses to run outside the project's
exclusive benchmark scope.

```sh
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile bench -- \
  python3 -B -m bench.development --cpu 6 --host "$RUN/host" \
  --raw "$POOL/sources" --packets "$POOL/apple-pool" --native "$RUN/bin" \
  --qualified "$RUN/qualified.json" --rattle-audit "$RUN/rattle/actions.json" \
  --native-audit "$RUN/native/actions.json" --out "$RUN/development" \
  --stop-after development
```

All primary files fall in one size class, 2 through 6 MiB. The first 100
passes rotate through the development families in their recorded order,
one family per pass. Each configuration gets a clock pair and a blank
loop in separate processes. The next 30 full passes calibrate the common
call count. Only after both limits pass do 30 new full passes measure
development performance. The calibration file uses twice the median for
exact half-nanosecond arithmetic. No overhead is subtracted.

Use `--stop-after blank` or `--stop-after calibration` for an earlier stop.
To share the host, choose breakpoints before starting. For example, add
`--through-pass 5` to stop after the first five complete passes of that
stage. Increase it to 10 next time and omit it to finish the stage.
Each pass still includes every scheduled engine. A partial stage cannot
select a winner. Never remove an interrupted pass or choose a breakpoint
based on its results.
Repeat with the same directory to continue. The controller checks the
saved machine identity, program hashes, split, receipts and Python sources.
Each pass starts with the seed, schedule and host state. The remaining
lines contain the observations in order. A partial pass blocks resumption.
Do not discard one or replace an observation. Keep the failed directory
and investigate before starting a new run.

The counters describe a whole child process, including preparation and
validation. The timer measures only the selected loop. Kernel ticks on
the sibling are coarse. Zero observed ticks do not prove an idle sibling.
The peak resident set includes driver storage. Dedicated scratch allocation
checks, alternating-input tests, additional engines, the tight capacity
check and the separate cold panel remain necessary before a final review.

## Replay the records

After a completed calibration, check the saved schedules and file
digests. Recompute the decision for every attempted batch size, starting
at one. Read the number of blocks, literal symbols and commands from the
original Apple headers. A calibration report omits configuration choices.

```sh
python3 ../_coord/gate.py status
python3 ../_coord/gate.py run --project rattle-lzfse --profile rattle -- \
  python3 -B -m bench.statistics.development "$RUN/development" \
    "$POOL/apple-pool" "$RUN/calibration.json" --stage calibration
```

For a complete development panel, change the output name and set
`--stage development`. The 30 new observations per build and file determine
the choice. Each build sees the same files at the same call count, so the
smallest product of the integer durations also has the smallest geometric
mean cost per byte. Use the sorted ID to break an exact tie. The reported
MB/s uses the median per-file batch and decimal units.
