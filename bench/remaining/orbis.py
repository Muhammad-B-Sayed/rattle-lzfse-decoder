"""Use the pinned V1/V2 path without the Windows codecs and platform headers.

This only supports complete V1/V2 streams in the experiment. Raw and LZVN
entry points stop the process. Their upstream decoder code is not linked.
"""

import sys
from pathlib import Path

SUPPORT = r"""
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <bit>
#include <array>
#include <iterator>
namespace iso {
using uint8=uint8_t; using uint16=uint16_t; using uint32=uint32_t; using uint64=uint64_t;
using int8=int8_t; using int16=int16_t; using int32=int32_t;
using std::end;
using TRANSCODE_FLAGS=int;
struct codec_defaults {};
struct uncompressed_decoder {
    const uint8 *process(uint8 *&, uint8 *, const uint8 *, const uint8 *, int) { std::abort(); }
};
namespace LZVN {
    struct _decoder : uncompressed_decoder {
        bool end_of_stream;
        void init() { std::abort(); }
    };
}
template<class T> inline T load_packed(const void *p) {
    std::array<unsigned char,sizeof(T)> data;
    memcpy(data.data(),p,sizeof(T));
    return std::bit_cast<T>(data);
}
template<class T> inline void copy_packed(void *d,const void *s) {
    T data = load_packed<T>(s);
    memcpy(d,&data,sizeof(T));
}
template<class T> inline void clear(T &val) { memset(&val,0,sizeof(T)); }
template<class A, class B> inline auto min(A a,B b) { return a < b ? a : b; }
template<class T> inline T bits(int n) { return n == 64 ? ~T(0) : (T(1)<<n)-1; }
inline bool between(int v,int low,int high) { return low <= v && v <= high; }
inline int leading_zeros(unsigned v) { return std::countl_zero(v); }
#define num_elements(a) std::size(a)
#define num_elements32(a) int(std::size(a))
namespace LZFSE { struct compressed_state; }
"""
CALL = r"""
static_assert(sizeof(lzfse_block_v2)==32 && sizeof(lzfse_block_v1)==772);
extern "C" size_t unpack_stream(const uint8 *src, size_t n, uint8 *dst, size_t cap) {
    LZFSE::decoder reader;
    auto *at = dst;
    auto consumed = reader.process(at, dst+cap, src, src+n, 0);
    return consumed == src+n ? size_t(at-dst) : SIZE_MAX;
}
"""


def emit(source, start, end):
    rows = source.read_text().splitlines()
    print("\n".join(rows[start - 1 : end]))


if __name__ == "__main__":
    codec = Path(sys.argv[1]) / "src/2/shared/common/codec"
    header = codec / "apple_compression.h"
    body = codec / "apple_compression.cpp"
    print(SUPPORT)
    emit(codec / "codec.h", 194, 211)
    emit(header, 108, 178)
    emit(header, 229, 244)
    print("} } using namespace iso;")
    emit(body, 699, 1177)
    emit(body, 1732, 1860)
    print(CALL)
