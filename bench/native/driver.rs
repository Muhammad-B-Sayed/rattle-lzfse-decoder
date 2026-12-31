//! Single-process LBT1 adapter for Rust caller-owned buffers on Linux x86-64.
use std::alloc::{GlobalAlloc, Layout};
use std::ffi::{c_int, c_void};
use std::hint::black_box;
use std::sync::atomic::{AtomicBool, Ordering};

unsafe extern "C" {
    fn posix_memalign(out: *mut *mut c_void, align: usize, n: usize) -> c_int;
    fn malloc(n: usize) -> *mut c_void;
    fn free(p: *mut c_void);
    fn clock_gettime(clock: c_int, result: *mut i64) -> c_int;
}

// Vec<u8> cannot take an offset into another allocation. Ask the allocator
// for 64-byte alignment only while reserving a caller slot. Keep the exact
// requested capacity. malloc and posix_memalign both pair with free.
struct Allocator;
#[global_allocator]
static ALLOC: Allocator = Allocator;
static RESERVING: AtomicBool = AtomicBool::new(false);

unsafe impl GlobalAlloc for Allocator {
    unsafe fn alloc(&self, layout: Layout) -> *mut u8 {
        let align = if RESERVING.load(Ordering::Relaxed) {
            layout.align().max(64)
        } else {
            layout.align()
        };
        if align <= 16 {
            // SAFETY: x86-64 Linux malloc supplies 16-byte alignment.
            return unsafe { malloc(layout.size()).cast() };
        }
        let mut p = std::ptr::null_mut();
        // SAFETY: the alignment is a power of two and a multiple of pointer size.
        if unsafe { posix_memalign(&mut p, align, layout.size()) } != 0 {
            return std::ptr::null_mut();
        }
        p.cast()
    }

    unsafe fn dealloc(&self, p: *mut u8, _: Layout) {
        // SAFETY: every allocation above belongs to the C allocator.
        unsafe { free(p.cast()) }
    }
}

struct Slot {
    buf: Vec<u8>,
    address: usize,
    observed: usize,
}

impl Slot {
    fn new(cap: usize, pattern: &[u8]) -> Self {
        RESERVING.store(true, Ordering::Relaxed);
        let mut buf = Vec::with_capacity(cap);
        RESERVING.store(false, Ordering::Relaxed);
        buf.extend_from_slice(pattern);
        buf.resize(cap, 0xa5);
        let address = buf.as_ptr().addr();
        assert_eq!(address % 64, 0);
        assert_eq!(buf.capacity(), cap);
        Self {
            buf,
            address,
            observed: usize::MAX,
        }
    }

    fn valid(&self, expected: &[u8], cap: usize, untouched: bool) -> bool {
        self.address == self.buf.as_ptr().addr()
            && self.buf.capacity() == cap
            && self.buf.starts_with(expected)
            && (!untouched
                || (self.buf.len() == cap && self.buf[expected.len()..].iter().all(|&b| b == 0xa5)))
    }
}

#[cfg(feature = "rust")]
type Context = lzfse_rust::LzfseDecoder;
#[cfg(feature = "ferro")]
type Context = ();

#[cfg(feature = "rust")]
#[inline(never)]
fn decode(ctx: &mut Context, input: &[u8], out: &mut Vec<u8>) -> usize {
    out.clear();
    match ctx.decode_bytes(input, out) {
        Ok(n) if n == out.len() as u64 => out.len(),
        _ => usize::MAX,
    }
}

#[cfg(feature = "ferro")]
#[inline(never)]
fn decode(_: &mut Context, input: &[u8], out: &mut Vec<u8>) -> usize {
    match ferrosys_lzfse::decompress_lzfse(input, out) {
        Ok(v) if v.consumed == input.len() => v.produced,
        _ => usize::MAX,
    }
}

fn stamp() -> u64 {
    let mut t = [0i64; 2];
    // SAFETY: clock_gettime on x86-64 Linux, CLOCK_MONOTONIC and
    // writable space for the two 64-bit timespec fields.
    let rc = unsafe { clock_gettime(1, t.as_mut_ptr()) };
    assert_eq!(rc, 0);
    t[0] as u64 * 1_000_000_000 + t[1] as u64
}

const VERIFY: u8 = 0;
const COLD: u8 = 2;
const CLOCK_PAIR: u8 = 3;
const BLANK: u8 = 4;

fn run() -> Result<(), i32> {
    let path = std::env::args_os().nth(1).ok_or(2)?;
    if std::env::args_os().len() != 2 {
        return Err(2);
    }
    let file = std::fs::read(path).map_err(|_| 3)?;
    if file.len() < 24 || &file[..4] != b"LBT1" {
        return Err(3);
    }
    let (mode, src, dst) = (file[4], file[5] as usize, file[6]);
    let word = |p: usize| u32::from_le_bytes(file[p..p + 4].try_into().unwrap()) as usize;
    let (size, n, cap, count) = (word(8), word(12), word(16), word(20));
    let warm = mode != COLD;
    if mode > BLANK
        || src >= 64
        || dst != 0
        || file[7] != 0
        || size == 0
        || size > 8 << 20
        || n == 0
        || n > 8 << 20
        || cap < n
        || cap > (16 << 20) + 64
        || count == 0
        || count > 65536
        || (!warm && count != 1)
        || (count + warm as usize) * (cap + 191) > 128 << 20
        || file.len() != 24 + size + n
    {
        return Err(3);
    }
    let (original, raw) = file[24..].split_at(size);
    let mut buf = vec![0xdau8; size + 191];
    let start = 64 + (src + 64 - buf.as_ptr().addr() % 64) % 64;
    buf[start..start + size].copy_from_slice(original);
    let input = &buf[start..start + size];
    let mut ctx = Context::default();
    let pattern: Vec<_> = raw.iter().map(|b| !b).collect();
    let mut out: Vec<_> = (0..count).map(|_| Slot::new(cap, &pattern)).collect();
    let mut warmup = warm.then(|| Slot::new(cap, &pattern));
    let mut prior = [0usize; 3];
    if let Some(slot) = &mut warmup {
        for r in &mut prior {
            *r = decode(&mut ctx, input, &mut slot.buf);
        }
    }

    let before = if mode == VERIFY { 0 } else { stamp() };
    if mode == BLANK {
        for slot in &mut out {
            slot.observed = black_box(&mut slot.buf).len();
        }
    } else if mode != CLOCK_PAIR {
        for slot in &mut out {
            slot.observed = decode(&mut ctx, input, &mut slot.buf);
        }
    }
    let after = if mode == VERIFY { 0 } else { stamp() };
    if mode != VERIFY && after <= before {
        return Err(5);
    }

    if input != original
        || input.as_ptr().addr() % 64 != src
        || !buf[..start]
            .iter()
            .chain(&buf[start + size..])
            .all(|&b| b == 0xda)
    {
        return Err(4);
    }
    if let Some(slot) = &warmup {
        if prior != [n; 3] || !slot.valid(raw, cap, false) {
            return Err(4);
        }
    }
    let wanted = match mode {
        CLOCK_PAIR => usize::MAX,
        BLANK => cap,
        _ => n,
    };
    let blank = mode == BLANK || mode == CLOCK_PAIR;
    for slot in &out {
        if slot.observed != wanted || !slot.valid(if blank { &pattern } else { raw }, cap, blank) {
            return Err(4);
        }
    }
    println!("OK {} {} {} {} {}", after - before, src, dst, cap, count);
    Ok(())
}

fn main() {
    if let Err(status) = run() {
        std::process::exit(status);
    }
}
