// Compare every legal (alphabet, symbol, weight, local row) with the pinned
// Apple builders.
#include "lzfse_internal.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>
#ifdef NDEBUG
#error Assertions must be enabled in this verification program
#endif
static size_t visits = 0, edges = 0;
static void verify(int n, int length, const uint8_t *bits,
                   const int32_t *values) {
  for (int f = 1; f <= n; ++f) {
    for (int sym = 0; sym < length; ++sym) {
      const int other = (sym >= length / 2) ? 0 : length - 1;
      const int offset = sym > other ? n - f : 0;
      uint16_t weights[256] = {0};
      weights[sym] = f;
      weights[other] = n - f;
      fse_value_decoder_entry table[1024];
      int32_t literals[1024];
      if (bits)
        fse_init_value_decoder_table(n, length, weights, bits, values, table);
      else
        assert(fse_init_decoder_table(n, length, weights, literals) == 0);
      unsigned char seen[1024] = {0};
      for (int j = 0; j < f; ++j) {
        const int i = offset + j;
        int u = f + j, width = 0;
        while (u < n) {
          u *= 2;
          ++width;
        }
        if (bits) {
          assert(table[i].delta == u - n);
          assert(table[i].total_bits == width + bits[sym]);
          assert(table[i].value_bits == bits[sym] &&
                 table[i].vbase == values[sym]);
        } else {
          fse_decoder_entry entry;
          memcpy(&entry, &literals[i], sizeof entry);
          assert(entry.symbol == sym && entry.k == width &&
                 entry.delta == u - n);
        }
        ++visits;
        for (int s = 0; s < (1 << width); ++s) {
          int next = u - n + s;
          assert(next >= 0 && next < n && !seen[next]);
          seen[next] = 1;
          ++edges;
        }
      }
      for (int s = 0; s < n; ++s)
        assert(seen[s]);
    }
  }
  printf("size %d, alphabet %d, cumulative rows %zu, edges %zu\n", n, length,
         visits, edges);
}
int main(void) {
  verify(64, 20, l_extra_bits, l_base_value);
  verify(64, 20, m_extra_bits, m_base_value);
  verify(256, 64, d_extra_bits, d_base_value);
  verify(1024, 256, NULL, NULL);
}
