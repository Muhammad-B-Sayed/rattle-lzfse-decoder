// Extra public entry points, appended to the main Rust driver only in extended builds.
#[cfg(feature = "crush")]
type Context = ();

#[cfg(feature = "crush")]
#[inline(never)]
fn decode(_: &mut Context, input: &[u8], out: &mut Vec<u8>) -> usize {
    crushlzfse::decompress_into(out, input).unwrap_or(usize::MAX)
}

#[cfg(feature = "compcol")]
type Context = compcol::lzfse::Decoder;

#[cfg(feature = "compcol")]
#[inline(never)]
fn decode(ctx: &mut Context, input: &[u8], out: &mut Vec<u8>) -> usize {
    use compcol::{Decoder, Status};

    ctx.reset();
    let (mut consumed, mut written) = (0usize, 0usize);
    loop {
        let finishing = consumed == input.len();
        let call = if finishing {
            ctx.finish(&mut out[written..])
        } else {
            ctx.decode(&input[consumed..], &mut out[written..])
        };
        let Ok((step, status)) = call else {
            return usize::MAX;
        };
        if step.consumed > input.len() - consumed || step.written > out.len() - written {
            return usize::MAX;
        }
        consumed += step.consumed;
        written += step.written;
        if matches!(status, Status::StreamEnd) {
            return if consumed == input.len() { written } else { usize::MAX };
        }
        if (step.consumed == 0 && step.written == 0)
            || (matches!(status, Status::InputEmpty) && (finishing || consumed != input.len()))
            || (matches!(status, Status::OutputFull) && written == out.len())
        {
            return usize::MAX;
        }
    }
}
