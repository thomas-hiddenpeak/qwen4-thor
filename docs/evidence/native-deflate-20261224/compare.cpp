// Offline differential reference. Excluded from all q4t build targets.
#ifdef NDEBUG
#error The comparison requires active assertions
#endif
#include "q4t/io/deflate.h"
#include <bit>
#include <zlib.h>
#include <string>
#include <cstdio>
#include <random>
#include <cstdint>
#include <algorithm>
#include <cassert>
int main() {
  constexpr int end = 6000;
  std::mt19937 gen(1951);
  int diff = 0, blocks[3] = {};
  long long total = 0;
  for (int i = 0; i < end; i++) {
    static int sizes[] = {0,      1,       2,      3,     7,     8,     127,
                          128,    257,     258,    259,   261,   262,   263,
                          4095,   4096,    4097,   16382, 16383, 16384, 16385,
                          32505,  32506,   32507,  32767, 32768, 32769, 65273,
                          65274,  65275,   65535,  65536, 65537, 98100, 131072,
                          262144, 1048576, 4194304};
    int mode = i % 12;
    int n = i < 456 ? sizes[i / 12] : i < 1200 ? gen() % 50000 : gen() % 3000;
    int k = 1 + gen() % 256;
    std::string s(n, 0), a = "previous", b(compressBound(n), 0);
    for (int j = 0; j < n; j++) {
      auto v = gen();
      switch (mode) {
        case 0:
          break;
        case 1:
          s[j] = j % 251;
          break;
        case 2:
          s[j] = v;
          break;
        case 3:
          s[j] = v % 2;
          break;
        case 4:
          s[j] = v % 7;
          break;
        case 5:
          s[j] = v % k;
          break;
        case 6:
          s[j] = (v % 100 < 90) ? ' ' : char(v >> 16);
          break;
        case 7:
          s[j] = j >= 32506 ? s[j - 32506] : char(v);
          break;
        case 8:
          s[j] = (j / 2000) % 2 ? v : j;
          break;
        case 9:
          s[j] = j % 8 == 0 ? char(v) : j % 4;
          break;
        case 10:
          s[j] = v % 32 == 0 ? v : std::countr_zero(v);
          break;
        default:
          s[j] = j > 32768 && v % 3 ? s[j - (gen() % 32768 + 1)] : v;
      }
    }
    total += n;
    uLongf size = b.size();
    assert(compress2((Bytef*)b.data(), &size, (const Bytef*)s.data(), s.size(),
                     6) == Z_OK);
    b.resize(size);
    assert(q4t::io::EncodeZlib(s, s.size() * 2 + 1024, &a));
    assert(q4t::io::PngCrc32(s) == crc32(0, (const Bytef*)s.data(), s.size()));
    if (a != b) {
      auto p = std::mismatch(a.begin(), a.end(), b.begin(), b.end()).first -
               a.begin();
      if (diff++ < 10)
        printf(
            "diff sample=%d n=%d mode=%d native=%zu ref=%zu at=%td "
            "near=%02x/%02x\n",
            i, n, mode, a.size(), b.size(), p, (unsigned char)a[p],
            (unsigned char)b[p]);
    }
    blocks[(b[2] >> 1) & 3]++;
    if (n < 65537 && i < 1200 && a == b) {
      std::string exact = "old", shorter = "old";
      assert(q4t::io::EncodeZlib(s, size, &exact) && exact == b);
      assert(!q4t::io::EncodeZlib(s, size - 1, &shorter) && shorter == "old");
    }
  }
  printf("zlib=%s cases=%d bytes=%lld blocks=%d,%d,%d differences=%d\n",
         zlibVersion(), end, total, blocks[0], blocks[1], blocks[2], diff);
  return !!diff;
}
