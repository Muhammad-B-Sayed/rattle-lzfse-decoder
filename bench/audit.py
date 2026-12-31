"""Verify the Rattle timing programs independently of the correctness CLI."""

import json
import os
from pathlib import Path
import re
import sys

from checks.audit import require
from checks.wide_audit import CPU, STANDALONE, actions, binary, calls, dependencies, leaves, wide_sources

PROGRAMS = {f"//probe/timing:{v}" for v in CPU}
NOW = "std::time::instant::impl-Instant::now"


def clock_path(bodies, variant):
    run = f"{variant}::run"
    decode = f"{variant}::decode"
    calls(bodies, "_start", f"{variant}::main")
    calls(bodies, f"{variant}::main", run)
    calls(bodies, decode, "sliced::decode_into")
    calls(bodies, NOW, "_clock_gettime")
    wrapper = [op for _, op in bodies["_clock_gettime"]]
    require("call rax" in wrapper and "mov eax,0xe4" in wrapper and "syscall" in wrapper,
            "clock dispatch changed")
    clocks = calls(bodies, run, NOW)
    entries = calls(bodies, run, decode)
    require(len(clocks) == 2 and len(entries) == 5, "unexpected clock or decoder call sites")
    first, last = [int(address, 16) for address in clocks]
    values = [int(v, 16) for v in entries]
    require(values[2] < first < values[3] < values[4] < last, "inspect driver layout")
    # The untimed path is laid out between the timed back edge and end clock.
    # Check the branch that skips it, rather than just counting calls.
    body = bodies[run]
    i = next(j for j, (address, _) in enumerate(body) if address == entries[3])
    loop = [op for _, op in body[i+1:i+6]]
    require(loop[:3] == ["mov QWORD PTR [r12+0x28],rax", "add r12,0x30", "test rbx,rbx"],
            "count write or slot advance changed")
    branch = re.match(r"jne ([0-9a-f]+) ", loop[3])
    require(branch and first < int(branch[1], 16) < values[3] and
            loop[4].startswith(f"jmp {clocks[1]} "), "timed back edge or exit changed")
    stop = next(j for j, (address, _) in enumerate(body) if address == clocks[1])
    blank = [op for _, op in body[stop-4:stop]]
    require(blank[:3] == ["mov QWORD PTR [rbx+0x28],r8", "add rbx,0x30", "test r11,r11"]
            and blank[3].startswith("jne "), "blank status loop changed")
    return dict(clock_calls=clocks, warm_calls=entries[:3], timed_call=entries[3],
                verification_call=entries[4], timed_loop=loop, blank_loop=blank,
                clock="CLOCK_MONOTONIC, vDSO lookup with syscall fallback")


def main(folder):
    require(os.environ.get("COORD_GATE_ACTIVE") == "1", "use the rattle gate")
    folder.mkdir()
    wide_sources()
    programs = actions(PROGRAMS, STANDALONE)
    for label, info in programs.items():
        variant = label.split(":")[1]
        expected = dependencies("probe", variant) - {"render/render"}
        require(set(info["typing"]) == expected, f"{label}: {set(info['typing']) ^ expected}")
        require(info["processor"] == CPU[variant], label)
        digest, bodies = binary(folder, label)
        info.update(binary=digest, extra_axioms=0, **clock_path(bodies, variant))
        if variant == "scalar":
            require(not any(n.startswith("lanes::") for n in bodies), "unexpected scalar provider")
        else:
            info.update(**leaves(bodies, "timing", variant))
    require(len({r["binary"] for r in programs.values()}) == len(PROGRAMS), "duplicate program")
    record = dict(programs=programs, standalone=sorted(STANDALONE))
    with (folder/"actions.json").open("x") as out:
        print(json.dumps(record, indent=2, sort_keys=True), file=out)
    print("Checked all three timing providers, clocks, decode loops and proof inputs")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
