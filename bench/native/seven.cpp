#include <cstdint>
#include <cstddef>
#include "CPP/Common/MyInitGuid.h"
#include "CPP/7zip/Common/StreamObjects.h"
#include "CPP/7zip/Compress/LzfseDecoder.h"

struct Context {
    CBufInStream input;
    CBufPtrSeqOutStream output;
    NCompress::NLzfse::CDecoder decoder;
};

extern "C" Context *prepare() {
    return new Context;
}

extern "C" void release(Context *ctx) {
    delete ctx;
}

extern "C" __attribute__((noinline))
size_t decode(Context *ctx, const uint8_t *src, size_t size, uint8_t *dst, size_t cap) {
    const UInt64 n = size;
    ctx->input.Init(src, size);
    ctx->output.Init(dst, cap);
    ctx->decoder.LzvnMode = false;
    ICompressCoder &coder = ctx->decoder;
    const auto result = coder.Code(&ctx->input, &ctx->output, &n, nullptr, nullptr);
    if (result != S_OK || !ctx->input.WasFinished()) return SIZE_MAX;
    return ctx->output.GetPos();
}
