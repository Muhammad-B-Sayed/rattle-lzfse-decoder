# Clock checks on the measurement host

A positive elapsed time alone cannot detect every failed clock read. The
Go, Java and .NET timing programs use runtime functions that can discard a
Linux error code. A failed start followed by a good end could then look like
a slow sample.

For this experiment the [controller](clock.py) checks the exact clock code
that Linux maps into every process. Its SHA-256 is
`a6cc048b7dd9607756c50004c78f7044a17ebf4b72c4dca8875b2a78e9fb21c5`.
It requires the same native x86-64 kernel, a TSC clock source, the same
libseccomp file and the same program and library hashes. Review a different
kernel separately.

In this image, `__vdso_clock_gettime` starts at offset 0xd00. Clock IDs
0 and 1 take the high-resolution path. There are two returns.

* At 0xdaf and 0xdb2 the function writes seconds and nanoseconds. It
  clears the return code at 0xdba and returns success at 0xdc0.
* At 0xdd4 the function prepares the clock ID for system call 228.
  The instruction at 0xddc enters the kernel. The return at 0xde6
  would pass the result back to the runtime.

Before measurement the single-threaded controller applies an inherited
Linux seccomp filter to itself and its children. For clock IDs 0 and 1
the filter stops the process on that second path, including direct system
calls by a runtime. It applies to the entire field. The normal clock path
executes the original instructions. A fallback, even one that would have
succeeded, invalidates the run. A failed process yields no sample. The
filter does not affect other processes on the host.

The controller checks both working reads and both forbidden fallbacks
before drawing the schedule. [The separate test](clock_checks.py) calls
a child with an invalid result address on the first or second read.
Unguarded controls must reach the Linux error. With the filter in place
the child must stop at the attempted system call. Neither endpoint may
supply a time. [Disposable driver copies](validator_controls.py) also
test zero and reversed intervals.

## Review the Java loop

The [HotSpot check](jvm.py) uses a development file, the selected JAR,
four slots and the launcher's original VM settings. It adds diagnostic
output outside the ranking. Compare the bytecode with the VM compilation
log and the code listings for all three modes. A compiled method can leave
compiled code while it runs. Inspect the instruction where it returns to
the interpreter.

On this build, the first two loop compilations start at bytecode 401,
while preparing the byte pattern. The optimizing compiler returns to
the interpreter at 405. The later loop at 1000, when present, checks
results after timing. No loop compilation begins within the interval.
The bytecode invokes the first clock after three warmups. Mode 4 loads
the slot capacity and stores it in the result array at bytecode 679.
Mode 3 skips both loops. Mode 1 calls decode at 712 and stores the return
value at 715. Both loops start at zero and compare the index with the
request count on every iteration. The second clock follows both loops.
The program reads back every result. These checks apply to the observed
VM and launch settings. They do not establish behavior for other VMs.
