#include "assets/lzfse.h"
#include <cstdlib>
#include <new>

// Align only the caller's initially reserved vector. All resize operations
// during decoding use the normal allocation path and invalidate a moved slot.
static bool reserving;
void *operator new(std::size_t n) {
    void *p = nullptr;
    if (reserving) {
        if (!posix_memalign(&p, 64, n)) return p;
    } else if (auto *v = std::malloc(n ? n : 1)) {
        return v;
    }
    throw std::bad_alloc();
}
void operator delete(void *p) noexcept { std::free(p); }
void operator delete(void *p, std::size_t) noexcept { std::free(p); }

extern "C" void *make_vector(size_t cap, uint8_t **bytes) {
    auto *v = new ipa::Bytes;
    reserving = true;
    v->resize(cap);
    reserving = false;
    *bytes = v->data();
    return v;
}
extern "C" size_t fill_vector(void *slot, const uint8_t *src, size_t len,
                              uint8_t *original, size_t cap) {
    auto &v = *static_cast<ipa::Bytes *>(slot);
    v.clear();
    try {
        ipa::assets::detail::lzfse_decode({src, len}, v, cap);
    } catch (...) {
        return SIZE_MAX;
    }
    return v.data() == original && v.capacity() == cap ? v.size() : SIZE_MAX;
}
extern "C" int valid_vector(void *slot, uint8_t *original, size_t cap, size_t n) {
    auto &v = *static_cast<ipa::Bytes *>(slot);
    return v.data() == original && v.capacity() == cap && v.size() == n;
}
extern "C" void release_vector(void *slot) { delete static_cast<ipa::Bytes *>(slot); }
