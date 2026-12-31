// Standalone use of the published modules. Keep error keys without loading UI translations.
#[macro_export]
macro_rules! t {
    ($key:expr $(, $arg:expr)* $(,)?) => {{
        let _ = ($($arg,)*);
        String::from($key)
    }};
}
mod error {
    #[derive(Debug)]
    pub struct ApfsError(String);
    impl ApfsError {
        pub fn corrupt(detail: String) -> Self { Self(detail) }
    }
    pub type Result<T> = std::result::Result<T, ApfsError>;
}
mod lzvn;
mod lzfse;
type Context = ();
#[inline(never)]
fn decode(_: &mut Context, input: &[u8], out: &mut Vec<u8>) -> usize {
    lzfse::decode(input, out).unwrap_or(usize::MAX)
}
