"""The pinned Apple C reference. The starter's v2 conversion only accepts one block."""
from __future__ import annotations

import ctypes
import hashlib
import json
import mmap
import multiprocessing
import re
import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOCK = (HERE.parent / "UPSTREAM.lock").read_text()
LIB_LZFSE = (HERE.parent / re.search(r"^  local_library: (.+)$", LOCK, re.M)[1]).resolve()
MANIFEST = json.loads((HERE / "phase2.json").read_text())


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load_lib() -> ctypes.CDLL:
    if not LIB_LZFSE.exists():
        raise FileNotFoundError("missing pinned Apple library")
    if digest(LIB_LZFSE.read_bytes()) != MANIFEST["library_sha256"]:
        raise ValueError("reference-digest: unreviewed Apple library")
    block = LOCK.partition("\nreference_lzfse:\n")[2].partition("\nenvironment:")[0]
    if re.findall(r"^  commit: ([0-9a-f]{40})$", block, re.M) != [MANIFEST["source"]]:
        raise ValueError("reference-source: UPSTREAM.lock mismatch")
    lib = ctypes.CDLL(str(LIB_LZFSE))
    lib.lzfse_encode_scratch_size.restype = ctypes.c_size_t
    lib.lzfse_decode_scratch_size.restype = ctypes.c_size_t
    lib.lzfse_encode_buffer.argtypes = [
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
    ]
    lib.lzfse_encode_buffer.restype = ctypes.c_size_t
    lib.lzfse_decode_buffer.argtypes = [
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
    ]
    lib.lzfse_decode_buffer.restype = ctypes.c_size_t
    return lib


def validate_zero_raw(lib, source, size):
    """Check the sparse CLI limit fixture without making a Python copy of either buffer."""
    scratch = ctypes.create_string_buffer(lib.lzfse_decode_scratch_size())
    with mmap.mmap(-1, size + 64) as dst:
        n = lib.lzfse_decode_buffer(ctypes.addressof(ctypes.c_char.from_buffer(dst)), len(dst),
                                     ctypes.addressof(ctypes.c_char.from_buffer(source)), len(source),
                                     scratch)
        if n != size or digest(memoryview(dst)[:size]) != MANIFEST["sparse_zero_sha256"]:
            raise ValueError("Apple default-budget fixture failed")


def ref_encode(lib: ctypes.CDLL, data: bytes) -> bytes:
    dst_cap = max(len(data) + 4096, 4096)
    dst = ctypes.create_string_buffer(dst_cap)
    src = ctypes.create_string_buffer(data, max(len(data), 1))
    scratch = ctypes.create_string_buffer(lib.lzfse_encode_scratch_size())
    n = lib.lzfse_encode_buffer(dst, dst_cap, src, len(data), scratch)
    if n == 0:
        raise RuntimeError("lzfse_encode_buffer returned 0")
    return dst.raw[:n]


def ref_decode(lib: ctypes.CDLL, enc: bytes, expected_cap: int) -> bytes:
    dst_cap = max(expected_cap + 64, 64)
    dst = ctypes.create_string_buffer(dst_cap)
    src = ctypes.create_string_buffer(enc, max(len(enc), 1))
    scratch = ctypes.create_string_buffer(lib.lzfse_decode_scratch_size())
    n = lib.lzfse_decode_buffer(dst, dst_cap, src, len(enc), scratch)
    if n >= dst_cap:
        raise ValueError("reference decode returned capacity")
    return dst.raw[:n]


def _decode_v1_freq_value(bits: int) -> tuple[int, int]:
    nbits_table = (
        2, 3, 2, 5, 2, 3, 2, 8, 2, 3, 2, 5, 2, 3, 2, 14,
        2, 3, 2, 5, 2, 3, 2, 8, 2, 3, 2, 5, 2, 3, 2, 14,
    )
    val_table = (
        0, 2, 1, 4, 0, 3, 1, -1, 0, 2, 1, 5, 0, 3, 1, -1,
        0, 2, 1, 6, 0, 3, 1, -1, 0, 2, 1, 7, 0, 3, 1, -1,
    )
    b = bits & 31
    n = nbits_table[b]
    if n == 8:
        return 8 + ((bits >> 4) & 0xF), 8
    if n == 14:
        return 24 + ((bits >> 4) & 0x3FF), 14
    return val_table[b], n


def bvx2_block_to_bvx1(enc: bytes) -> bytes:
    """Convert a real Apple single-block bvx2 stream into an exact bvx1 stream."""
    if len(enc) < 36 or enc[:4] != b"bvx2" or not enc.endswith(b"bvx$"):
        raise ValueError("expected one v2 stream")
    n_raw, v0, v1, v2 = struct.unpack_from("<I3Q", enc, 4)
    header_size = v2 & 0xFFFFFFFF

    def gf(v: int, off: int, nb: int) -> int:
        return (v >> off) & ((1 << nb) - 1)

    n_literals = gf(v0, 0, 20)
    n_lit_payload = gf(v0, 20, 20)
    n_matches = gf(v0, 40, 20)
    lit_bits = gf(v0, 60, 3) - 7
    lit_states = [gf(v1, 0, 10), gf(v1, 10, 10), gf(v1, 20, 10), gf(v1, 30, 10)]
    n_lmd_payload = gf(v1, 40, 20)
    lmd_bits = gf(v1, 60, 3) - 7
    l_state = gf(v2, 32, 10)
    m_state = gf(v2, 42, 10)
    d_state = gf(v2, 52, 10)
    n_payload = n_lit_payload + n_lmd_payload

    freqs = [0] * (20 + 20 + 64 + 256)
    pos = 32  # magic(4) + n_raw(4) + 3*u64(24)
    accum = 0
    accum_nbits = 0
    if header_size <= pos or header_size + n_payload + 4 != len(enc):
        raise ValueError("expected one v2 block with explicit weights")
    for i in range(len(freqs)):
        while pos < header_size and accum_nbits + 8 <= 32:
            accum |= enc[pos] << accum_nbits
            accum_nbits += 8
            pos += 1
        val, nbits = _decode_v1_freq_value(accum)
        if nbits > accum_nbits:
            raise ValueError("truncated frequency")
        freqs[i] = val
        accum >>= nbits
        accum_nbits -= nbits
    if pos != header_size or accum_nbits >= 8:
        raise ValueError("unused frequency bytes")

    # Note: Apple's C struct lzfse_compressed_block_header_v1 has natural 4-byte alignment
    # (2 bytes padding after d_state is NOT present because literal_state[4] is 8 bytes,
    # lmd_bits is 4 bytes, l/m/d_state are 3*u16 = 6 bytes, then uint16_t l_freq[] starts at offset 50!).
    hdr = bytearray()
    hdr += b"bvx1"
    hdr += struct.pack(
        "<IIIIIIi4Hi3H",
        n_raw,
        n_payload,
        n_literals,
        n_matches,
        n_lit_payload,
        n_lmd_payload,
        lit_bits,
        lit_states[0],
        lit_states[1],
        lit_states[2],
        lit_states[3],
        lmd_bits,
        l_state,
        m_state,
        d_state,
    )
    hdr += struct.pack("<360H", *freqs)
    # Apple's C struct lzfse_compressed_block_header_v1 has 4-byte alignment -> 2 trailing pad bytes (sizeof == 772).
    hdr += b"\x00\x00"
    if len(hdr) != 772:
        raise ValueError("incorrect v1 header width")
    payload = enc[header_size : header_size + n_payload]
    return bytes(hdr) + payload + b"bvx$"


def build_cases(lib: ctypes.CDLL) -> list[tuple[str, bytes, bytes]]:
    raws = [
        ("empty", b""),
        ("tiny_literal", b"hello lzfse"),
        ("lzvn_medium", (b"the quick brown fox jumps over the lazy dog. " * 60)),
        ("lzfse_large_text", (b"ABCDE12345_repeat_block_for_fse_tables!\\n" * 1500)),
        ("incompressible_small", bytes((i * 73 + 19) & 0xFF for i in range(512))),
        ("incompressible_large", hashlib.sha512(b"seed").digest() * 400),
    ]
    out: list[tuple[str, bytes, bytes]] = []
    bvx1_added = False
    for name, payload in raws:
        enc = ref_encode(lib, payload)
        out.append((name, payload, enc))
        if not bvx1_added and enc[:4] == b"bvx2":
            out.append((f"{name}_as_bvx1", payload, bvx2_block_to_bvx1(enc)))
            bvx1_added = True
    return out


def _probe(pipe, lib, data, capacity, fill):
    dst = ctypes.create_string_buffer(bytes([fill]) * capacity, capacity)
    src = ctypes.create_string_buffer(data, max(len(data), 1))
    scratch = ctypes.create_string_buffer(lib.lzfse_decode_scratch_size())
    n = lib.lzfse_decode_buffer(dst, capacity, src, len(data), scratch)
    if n > capacity:
        raise ValueError("oversized Apple return")
    pipe.send((n, digest(dst.raw[:n])))
    pipe.close()


def observe(lib, data, size, timeout):
    """Four fresh, bounded Linux processes. Never size the output from the edited input."""
    ctx = multiprocessing.get_context("fork")
    observations = []
    for capacity in (size + 64, size + 4096):
        for fill in (0, 170):
            read, write = ctx.Pipe(duplex=False)
            proc = ctx.Process(target=_probe, args=(write, lib, data, capacity, fill))
            proc.start()
            write.close()
            try:
                proc.join(timeout)
                if proc.is_alive():
                    proc.kill()
                    proc.join()
                    raise ValueError("Apple timeout")
                if proc.exitcode or not read.poll():
                    raise ValueError(f"Apple probe failed: exit={proc.exitcode}")
                n, sha = read.recv()
                observations.append((capacity, fill, n, sha))
            finally:
                read.close()
                proc.close()
    return observations


def classify(rows):
    if len(rows) != 4:
        raise ValueError("missing Apple observation")
    low = rows[0][0]
    if [(r[0], r[1]) for r in rows] != [(low, 0), (low, 170), (low+4032, 0), (low+4032, 170)]:
        raise ValueError("incorrect Apple capacity or fill matrix")
    if all(n == 0 for cap, fill, n, sha in rows):
        return "zero"
    if all(n == cap for cap, fill, n, sha in rows):
        return "capacity"
    if all(0 < n < cap for cap, fill, n, sha in rows):
        outputs = [(n, sha) for cap, fill, n, sha in rows]
        if outputs[:2] == outputs[2:]:
            return "stable" if outputs[0] == outputs[1] else "fill-dependent"
    raise ValueError("inconsistent Apple observations")
