struct Context(keramics_compression::LzfseContext);

impl Default for Context {
    fn default() -> Self {
        Self(keramics_compression::LzfseContext::new())
    }
}

#[inline(never)]
fn decode(ctx: &mut Context, input: &[u8], out: &mut Vec<u8>) -> usize {
    match ctx.0.decompress(input, out) {
        Ok(()) => ctx.0.uncompressed_data_size,
        Err(_) => usize::MAX,
    }
}
