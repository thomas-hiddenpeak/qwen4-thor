// Offline differential reference. Excluded from all q4t build targets.
#ifdef NDEBUG
#error The comparison requires active assertions
#endif
#include "q4t/io/deflate.h"
#include <bit>
#include <zlib.h>
#include <random>
#include <cstdio>
#include <cassert>
#include <string>
int main() {
  std::mt19937 gen(1951);
  int cases = 0, diff = 0;
  for (int from : {32768, 65536, 98304})
    for (int d : {32504, 32505, 32506, 32507})
      for (int off : {-1, 0, 1, 2})
        for (int end : {48, 261, 262, 263, 790})
          for (int mode : {0, 1}) {
            int a = from + off, p = a + d;
            std::string s(p + end, 0);
            if (mode)
              for (auto& c : s) c = gen();
            for (int i = 0; i < 48; i++) s[p + i] = s[a + i] = (char)(i + 10);
            s[a - 1] = 4;
            s[p - 1] = 3;
            std::string z(compressBound(s.size()), 0), q;
            uLongf n = z.size();
            assert(compress2((Bytef*)z.data(), &n, (const Bytef*)s.data(),
                             s.size(), 6) == 0);
            z.resize(n);
            assert(q4t::io::EncodeZlib(s, s.size() * 2, &q));
            ++cases;
            if (q != z && diff++ < 10)
              printf("case=%d at=%d d=%d end=%d m=%d native=%zu ref=%zu\n",
                     cases, a, d, end, mode, q.size(), z.size());
          }
  printf("cases=%d diff=%d\n", cases, diff);
  return !!diff;
}
