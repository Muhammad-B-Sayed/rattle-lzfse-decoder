// Only the crate's error type lives outside the compression module.
mod fs_core {
    #[derive(Debug)]
    pub enum FsError { Corrupt(String) }
    pub type Result<T> = std::result::Result<T, FsError>;
}
mod fs_hfsplus_lzfse;
type Context = ();
#[inline(never)]
fn decode(_: &mut Context, input: &[u8], out: &mut Vec<u8>) -> usize {
    out.clear();
    let cap = out.capacity();
    match fs_hfsplus_lzfse::lzfse(input, out, cap) {
        Ok(n) if n == out.len() => n,
        _ => usize::MAX,
    }
}
