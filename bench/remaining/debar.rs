use debar_formats::{DecoderMemory, Decoding, Lzfse, Object};
use debar_matching::WorkMeter;
type Context = ();
#[inline(never)]
fn decode(_: &mut Context, input: &[u8], out: &mut Vec<u8>) -> usize {
    let stream = Object::borrowed(&input, WorkMeter::unlimited());
    let memory = DecoderMemory::of_its_own(1 << 20);
    let Ok(mut decoder) = Lzfse::new(stream, &memory) else { return usize::MAX };
    let mut written = 0;
    while written < out.len() {
        let Ok(filled) = decoder.fill(&mut out[written..]) else { break };
        written += filled.written;
        if filled.decoding == Decoding::Ended && decoder.bytes_taken() == input.len() as u64 {
            return written;
        }
        if filled.decoding != Decoding::Going || filled.written == 0 { break }
    }
    usize::MAX
}
