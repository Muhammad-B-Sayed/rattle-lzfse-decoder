"""Check the real and blank loops in candidate drivers, independent of eligibility."""

import re
import subprocess
from hashlib import sha256

from bench.native.audit import inspect, parse, path
from checks.audit import require


def swift(text):
    """Audit the C caller and follow both Swift thunks to decompressAll."""

    def body(symbol):
        label = f" <{symbol}>:\n"
        require(text.count(label) == 1, "missing or duplicated " + symbol)
        return text.split(label, 1)[1].split("\n\n", 1)[0]

    # Bytes also exports a wall clock for its other users. No driver branch
    # may target that function, and it must account for the extra clock read.
    timestamp = "$s5Bytes9TimestampV3nowACvgZ"
    require(
        text.count(f"<{timestamp}>") == 1 and body(timestamp).count("<clock_gettime@") == 1,
        "unexpected timestamp references",
    )
    clocks = re.findall(r"call\s+[0-9a-f]+ <clock_gettime@", text)
    require(len(clocks) == 2 and body("stamp").count("<clock_gettime@") == 1, "unknown clock read")
    for source, target in [
        ("decode", "bytes_decode"),
        ("bytes_decode", "$s5Drive10decompressySiSv_SVSiSvSitF"),
    ]:
        first = next(iter(parse(body(source)).values()))
        require(
            re.fullmatch(r"jmp [0-9a-f]+ <" + re.escape(target) + r">", first), "missing Swift thunk"
        )
    adapter = body("$s5Drive10decompressySiSv_SVSiSvSitF")
    require(
        len(
            re.findall(r"call\s+[0-9a-f]+ <\$s16BytesCompression12LZFSEDecoderV13decompressAll", adapter)
        )
        == 1,
        "missing Swift decoder call",
    )
    result = inspect("bytes-swift", body("main") + "\n" + body("stamp"))
    result["extra_clock"] = timestamp
    return result


def native(key, text):
    # GCC specializes decode when the context parameter is unused. Require the
    # same unique implementation and call target before adapting the spelling.
    if key == "bytes-swift":
        return swift(text)
    name = "decode.constprop.0"
    if key.endswith("-gcc") and f"<{name}>:" in text:
        symbols = re.findall(r"^([0-9a-f]+) <decode(?:\.constprop\.\d+)?>:$", text, re.MULTILINE)
        require(len(symbols) == 1, "multiple decoder copies")
        calls = re.findall(r"call\s+([0-9a-f]+) <decode\.constprop\.0>", text)
        require(
            len(calls) == 2 and all(int(c, 16) == int(symbols[0], 16) for c in calls),
            "ambiguous decode calls",
        )
        result = inspect(key, text.replace(f"<{name}>", "<decode>"))
        result["specialization"] = name
        return result
    return inspect(key, text)


def go(text):
    ops = parse(text)
    addr = list(ops)

    def hits(suffix):
        return [p for p, op in ops.items() if op.startswith("call ") and op.endswith(suffix)]

    (start,) = hits(" <time.Now>")
    (end,) = hits(" <time.Since>")
    calls = hits(" <main.decode>")
    require(len(calls) == 2, "expected two calls to the Go decoder")
    stores = [a for a, op in ops.items() if re.fullmatch(r"mov QWORD PTR \[\w+\+\w+\*1\+0x38\],\w+", op)]
    require(len(stores) == 2, "expected a real and blank slot write")
    (real,) = [a for a in stores if ops[a].endswith(",rax")]
    (blank,) = [a for a in stores if a != real]
    (timed,) = [a for a in calls if 0 < addr.index(real) - addr.index(a) <= 4]
    (warm,) = [a for a in calls if a != timed]
    offset = addr.index(warm)
    require(
        any(re.fullmatch(r"cmp \w+,0x3", ops[q]) for q in addr[offset : offset + 18]),
        "missing three warmups",
    )
    loops = {}
    for name, pc in [("blank", blank), ("real", real)]:
        idx = addr.index(pc)
        (head,) = [
            int(ops[q].split()[1], 16)
            for q in addr[idx + 1 : idx + 20]
            if ops[q].startswith("jb ") and int(ops[q].split()[1], 16) < pc
        ]
        require(0 < pc - head < 112 and (name != "real" or head <= timed), "wrong loop range")
        loops[name] = {
            "start": path(ops, start, head),
            "end": path(ops, pc, end),
            "store": hex(pc),
            "head": hex(head),
        }
    return {"start": hex(start), "end": hex(end), "warm": hex(warm), "call": hex(timed), "loops": loops}


def audit(key, exe):
    args = ["objdump", "-d", "-Mintel", "--no-show-raw-insn"]
    if key.endswith("-go"):
        args.append("--disassemble=main.run")
    else:
        args.append("-C")
    raw = subprocess.check_output([*args, exe])
    text = raw.decode()
    result = go(text) if key.endswith("-go") else native(key, text)
    return {**result, "listing": sha256(raw).hexdigest()}
