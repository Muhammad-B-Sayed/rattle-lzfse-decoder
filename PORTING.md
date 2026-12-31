# Code map

Follow the bytes through one of two paths. The reference decoder defines the
answer. Optimized implementations must prove the same result, including
which error occurs first.

| Step | Code | Role |
| --- | --- | --- |
| Parse the file | [wire](wire/src/lib.rt), [format](format/src/lib.rt) | Identify block tags, byte ranges and the end marker. |
| Define the result | [Stream.antt](format/specs/Stream.antt) | State the common specification against which the implementations are checked. |
| Decode with a growing buffer | [decoder](decoder/src/lib.rt), [lzvn](lzvn/src/lib.rt), [fse](fse/src/lib.rt) | Run the scalar file decoder. |
| Reconstruct entropy tables | [headers](headers/src/lib.rt), [weights](weights/src/lib.rt), [tables](tables/src/lib.rt) | Interpret V1 and V2 headers and build state transitions. |
| Read compressed bits | [backward](backward/src/lib.rt), [window](window/src/lib.rt) | Consume payloads from the end while checking each read. |
| Decode into caller memory | [sliced](sliced/src/lib.rt), [slicevn](slicevn/src/lib.rt), [slicefse](slicefse/src/lib.rt) | Check the available space and preserve the unused tail on success. |
| Accelerate the main loop | [fastfse](fastfse/src/lib.rt), [packedbook](packedbook/src/lib.rt), [lmd](lmd/src/driver.rt) | Read lengths and distances from packed tables and process commands in order. |
| Copy the output | [wide](wide/src/lib.rt), [fastcopy](fastcopy/src/lib.rt) | Handle literal runs and overlapping matches. |
| Read and write files | [cli](cli/src/driver.rt), [render](render/src/lib.rt) | Parse arguments, write bytes and report failures. |

## Where to start

- For a format question, read the [specification](SPEC.md) and [compatibility ledger](COMPATIBILITY.md).
- For a proof, follow the [scope](PROOF_SCOPE.md) to the contract and proof files in the corresponding crate.
- For a behavior change, keep changes to the [independent comparison](oracle/README.md) separate from the decoder. Test both the correct build and deliberate faults.
- For performance, compare the [in-memory timing programs](probe/timing/) under the [benchmark protocol](bench/README.md). CLI timings include file operations and allocation.

The [original decoder plan](docs/decoder-plan.md), [FSE plan](docs/fse-plan.md)
and [speed plan](docs/speed-plan.md) describe earlier design decisions.
The project currently implements decoding only.
