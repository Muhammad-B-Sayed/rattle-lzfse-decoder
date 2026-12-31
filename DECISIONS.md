# Decisions — rattle-lzfse

| ID | Decision | Rationale |
|---|---|---|
| D1 | Reuse pre-bootstrapped Rattle checkout at `../_toolchains/rattle/rattle` | Skips 4-to-6-hour toolchain bootstrap and pins the exact Rattle commit that proved `rattle-vcdiff`. |
| D2 | Use `--jobs=1` in `.bazelrc` and wrap builds with `_coord/gate.py` | One proof action can itself use several cores. The shared machine runs four projects. |
| D3 | Verify `bvx-` and `bvxn` (LZVN) before `bvx1`/`bvx2` (FSE) | Gives an early end-to-end verified decoder + oracle loop before tackling FSE bitstreams and table packing. |
| D4 | Keep a [separate validity adapter](cli/src/scalar.rt) for the caller-buffer decoder. | A command-line budget can exceed addressable memory. The [budget theorem](capacity/specs/Lib.antt) and inventory check justify a 4 GiB cap on this adapter alone. |
