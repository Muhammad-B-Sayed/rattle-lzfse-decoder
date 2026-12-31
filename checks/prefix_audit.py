"""Check every instruction and both exits of the four-lane literal loop."""

from checks.audit import require


def prefix_body(body):
    registers = ["r12", "r13", "r14", "r15"]
    cursor = ["r10", *registers]
    offsets = ["", "+0x8", "+0x10", "+0x18", "+0x20"]
    state = "mov rsi,QWORD PTR [rsp+0x8]"
    expected = [f"vmovq xmm{i},{r}" for i, r in enumerate(registers)]
    expected.append(state)
    expected.extend(f"mov {r},QWORD PTR [rsi{o}]" for r, o in zip(cursor, offsets))
    expected.append("mov eax,0x0")
    top = len(expected)
    expected += ["cmp rax,r9", "je", "cmp r10,0x40", "jb"]
    expected.extend(f"mov {r}d,DWORD PTR [rdi+{r}*4]" for r in registers)
    expected += [
        "sub r10,0x39", "mov rcx,r10", "shr r10,0x3", "and rcx,0x7",
        "add rcx,0x39", "mov r11,QWORD PTR [rdx+r10*1]",
    ]
    for r, offset in zip(registers, ["", "+0x1", "+0x2", "+0x3"]):
        expected += [
            f"mov BYTE PTR [r8+rax*1{offset}],{r}b", f"shr {r},0x8",
            f"sub rcx,{r}", "shrx rsi,r11,rcx", f"bzhi rsi,rsi,{r}",
            f"shr {r},0x8", f"add {r},rsi",
        ]
    expected += ["and rcx,0xff", "lea r10,[rcx+r10*8]", "add rax,0x4", "jmp"]
    stop = len(expected)
    expected.append(state)
    expected.extend(f"mov QWORD PTR [rsi{o}],{r}" for r, o in zip(cursor, offsets))
    expected.extend(f"vmovq {r},xmm{i}" for i, r in enumerate(registers))
    expected.append("ret")
    require(len(body) >= len(expected), "truncated literal loop")
    targets = {top + 1: stop, top + 3: stop, stop - 1: top}
    for i, (want, (pc, op)) in enumerate(zip(expected, body)):
        if i in targets:
            dest = body[targets[i]][0]
            offset = int(dest, 16) - int(body[0][0], 16)
            require(op == f"{want} {dest} <four::prefix::asm-code+{offset:#x}>",
                    f"wrong literal branch at {pc}: {op}")
        else:
            require(op == want, f"wrong literal instruction at {pc}: {op}, expected {want}")
    return body[:len(expected)]


def prefix_wrapper(bodies):
    code = "four::prefix::asm-code"
    pc = bodies[code][0][0]
    ops = [op for _, op in bodies["four::prefix"]]
    require(bodies.get("_overflow"), "missing literal stack check")
    overflow = bodies["_overflow"][0][0]
    require(ops[:8] == [
        "sub rsp,0x18", "cmp rsp,r15", f"jl {overflow} <_overflow>",
        "mov rax,QWORD PTR [rsp+0x20]", "mov QWORD PTR [rsp],rax",
        f"call {pc} <{code}>", "add rsp,0x18", "ret",
    ], "changed literal calling convention")
    require(all(op == 'int3' for op in ops[8:]), "unexpected trailing wrapper code")
    return bodies["four::prefix"][:8]


def negative_controls(bodies):
    """Reject edits to the actual listing, including branches with the right mnemonic."""
    def reject(check, changed):
        try:
            check(changed)
        except ValueError:
            return
        raise ValueError("literal audit missed a changed instruction")

    code = prefix_body(bodies["four::prefix::asm-code"])
    wrapper = prefix_wrapper(bodies)
    for i, (pc, op) in enumerate(code):
        altered = code.copy()
        altered[i] = pc, "nop"
        reject(prefix_body, altered)
        if op.startswith(("jmp ", "je ", "jb ")):
            # Keep the printed target label and change only the numeric address.
            name, _, label = op.split()
            altered[i] = pc, f"{name} {code[1][0]} {label}"
            reject(prefix_body, altered)
    reject(prefix_body, code[:-1])
    for i, (pc, _) in enumerate(wrapper):
        altered = wrapper.copy()
        altered[i] = pc, "nop"
        reject(prefix_wrapper, {**bodies, "four::prefix": altered})
