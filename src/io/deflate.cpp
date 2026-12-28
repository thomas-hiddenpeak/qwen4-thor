#include "q4t/io/deflate.h"

#include <algorithm>
#include <array>
#include <bit>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

namespace q4t::io {
namespace {

// RFC 1951, sections 3.2.5..3.2.7. Prefixes are transmitted most significant
// bit first. All other integers start with the least significant bit.
constexpr int kSymbols = 288;
constexpr int kEob = 256;
constexpr int kBlock = 16383;
constexpr int kWindow = 32768;
constexpr int kLongest = 258;
constexpr int kDistance = kWindow - kLongest - 4;
constexpr std::array<int, 29> kLengths{
    3,  4,  5,  6,  7,  8,  9,  10, 11,  13,  15,  17,  19,  23, 27,
    31, 35, 43, 51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258};
constexpr std::array<int, 19> kWidthOrder{16, 17, 18, 0, 8,  7, 9,  6, 10, 5,
                                          11, 4,  12, 3, 13, 2, 14, 1, 15};

class Stream {
 public:
  Stream(size_t limit, size_t bytes) : limit_(limit) {
    bytes_.reserve(std::min(limit, bytes + bytes / 1024 + 32));
  }
  void Put(unsigned value, int width) {
    bits_ |= value << count_;
    count_ += width;
    while (count_ >= 8) {
      if (bytes_.size() == limit_) {
        full_ = true;
      } else {
        bytes_.push_back(static_cast<char>(bits_));
      }
      bits_ >>= 8;
      count_ -= 8;
    }
  }
  void Align() { Put(0, (8 - count_) % 8); }
  void Copy(std::string_view data) {
    if (data.size() > limit_ - bytes_.size()) {
      full_ = true;
    } else {
      bytes_.append(data);
    }
  }
  bool Full() const { return full_; }
  std::string Take() { return std::move(bytes_); }

 private:
  std::string bytes_;
  size_t limit_;
  unsigned bits_ = 0;
  int count_ = 0;
  bool full_ = false;
};

using Counts = std::array<int, kSymbols>;
struct Codes {
  Counts widths{};
  Counts prefixes{};
  int used = 0;

  void Assign() {
    std::array<int, 16> counts{}, next{};
    for (int n : widths) {
      if (n) ++counts[n];
    }
    for (int n = 1; n <= 15; ++n) {
      next[n] = (next[n - 1] + counts[n - 1]) * 2;
    }
    for (int i = 0; i < used; ++i) {
      const int n = widths[i];
      if (!n) continue;
      unsigned prefix = next[n]++;
      for (int j = 0; j < n; ++j) {
        prefixes[i] = prefixes[i] * 2 + (prefix & 1);
        prefix >>= 1;
      }
    }
  }

  void Write(Stream& out, int symbol) const {
    out.Put(prefixes[symbol], widths[symbol]);
  }
};

// Stable choices for equal weights matter for the encoded size of the tree
// header. Use subtree height as the secondary weight, right child on a tie.
struct Tree {
  struct Node {
    int weight = 0;
    int height = 0;
    int parent = -1;
    int length = 0;
  };
  std::array<Node, kSymbols * 2> nodes{};
  std::array<int, kSymbols + 1> heap{};
  int size = 0;

  bool Before(int a, int b) const {
    return nodes[a].weight == nodes[b].weight
               ? nodes[a].height <= nodes[b].height
               : nodes[a].weight < nodes[b].weight;
  }

  void Sink(int at) {
    const int node = heap[at];
    while (2 * at <= size) {
      int pick = at * 2;
      if (pick < size && Before(heap[pick + 1], heap[pick])) ++pick;
      if (Before(node, heap[pick])) break;
      heap[at] = heap[pick];
      at = pick;
    }
    heap[at] = node;
  }

  Codes Build(const Counts& freq, int limit) {
    Codes result;
    for (int i = 0; i < kSymbols; ++i) {
      if (!freq[i]) continue;
      result.used = i + 1;
      nodes[i].weight = freq[i];
      heap[++size] = i;
    }
    // A one-symbol alphabet still has one-bit codes. Dummy symbols never
    // contribute to the payload cost.
    while (size < 2) {
      int dummy = result.used < 3 ? result.used++ : 0;
      nodes[dummy].weight = 1;
      heap[++size] = dummy;
    }
    for (int i = size / 2; i > 0; --i) Sink(i);
    std::array<int, kSymbols * 2> order{};
    int count = 0;
    int parent = kSymbols;
    while (size > 1) {
      int a = heap[1];
      heap[1] = heap[size--];
      Sink(1);
      int b = heap[1];
      order[count++] = a;
      order[count++] = b;
      nodes[a].parent = nodes[b].parent = parent;
      nodes[parent].weight = nodes[a].weight + nodes[b].weight;
      nodes[parent].height = 1 + std::max(nodes[a].height, nodes[b].height);
      heap[1] = parent++;
      Sink(1);
    }
    int excess = 0;
    std::array<int, 16> lengths{};
    for (int i = count - 1; i >= 0; --i) {
      Node& node = nodes[order[i]];
      node.length = nodes[node.parent].length + 1;
      if (node.length > limit) {
        node.length = limit;
        ++excess;
      }
      if (order[i] < kSymbols) {
        ++lengths[node.length];
        result.widths[order[i]] = node.length;
      }
    }
    if (excess) {
      // Split a shorter leaf and discard an excess deepest leaf. Reassign
      // the longest codes first in the same order as the heap removals.
      for (; excess > 0; excess -= 2) {
        int n = limit - 1;
        while (!lengths[n]) --n;
        --lengths[n];
        lengths[n + 1] += 2;
        --lengths[limit];
      }
      int n = limit;
      for (int i = 0; i < count; ++i) {
        if (order[i] >= kSymbols) continue;
        while (!lengths[n]) --n;
        result.widths[order[i]] = n;
        --lengths[n];
      }
    }
    result.Assign();
    return result;
  }
};

struct Alphabet {
  Codes data;
  Codes distances;
};

const Alphabet& Fixed() {
  static const Alphabet codes = [] {
    Alphabet pair;
    pair.data.used = kSymbols;
    for (int i = 0; i < kSymbols; ++i) {
      pair.data.widths[i] = i < 144 ? 8 : i < 256 ? 9 : i < 280 ? 7 : 8;
    }
    pair.distances.used = 32;
    std::fill_n(pair.distances.widths.begin(), 32, 5);
    pair.data.Assign();
    pair.distances.Assign();
    return pair;
  }();
  return codes;
}

struct WidthRun {
  int code;
  int extra;
  int bits;
};

struct Header {
  std::vector<WidthRun> runs;
  Counts freq{};
  Codes widths;
  int used = 0;

  void Add(int symbol, int extra = 0, int bits = 0) {
    runs.push_back({symbol, extra, bits});
    ++freq[symbol];
  }
  void Pack(const Codes& codes) {
    for (int pos = 0; pos < codes.used;) {
      const int n = codes.widths[pos];
      int last = pos + 1;
      while (last < codes.used && codes.widths[last] == n) ++last;
      int length = last - pos;
      pos = last;
      if (n) {
        Add(n);
        --length;
      }
      while (length >= 3) {
        if (n) {
          int take = std::min(6, length);
          Add(16, take - 3, 2);
          length -= take;
        } else if (length >= 11) {
          int take = std::min(138, length);
          Add(18, take - 11, 7);
          length -= take;
        } else {
          Add(17, length - 3, 3);
          length = 0;
        }
      }
      while (length-- > 0) Add(n);
    }
  }

  int Prepare(const Alphabet& codes) {
    Pack(codes.data);
    Pack(codes.distances);
    widths = Tree{}.Build(freq, 7);
    used = 19;
    while (used > 4 && !widths.widths[kWidthOrder[used - 1]]) --used;
    int bits = 14 + 3 * used;
    for (auto r : runs) bits += widths.widths[r.code] + r.bits;
    return bits;
  }

  void Write(Stream& out, const Alphabet& codes) const {
    out.Put(codes.data.used - 257, 5);
    out.Put(codes.distances.used - 1, 5);
    out.Put(used - 4, 4);
    for (int i = 0; i < used; ++i) out.Put(widths.widths[kWidthOrder[i]], 3);
    for (auto r : runs) {
      widths.Write(out, r.code);
      out.Put(r.extra, r.bits);
    }
  }
};

struct Token {
  int symbol;
  int distance_code;
  int low;
  int count;
  int offset;
  int offset_bits;
};

class Block {
 public:
  Block() { tokens_.reserve(kBlock); }
  void Literal(uint8_t value) {
    tokens_.push_back({value, 0, 0, 0, 0, 0});
    ++data_[value];
  }
  void Match(int length, int distance) {
    const int n = static_cast<int>(std::upper_bound(kLengths.begin(),
                                                    kLengths.end(), length) -
                                   kLengths.begin()) -
                  1;
    const int extra = (n < 8 || n == 28) ? 0 : n / 4 - 1;
    const unsigned index = distance - 1;
    const int bits = index < 4 ? 0 : std::bit_width(index) - 2;
    const int code = 2 * bits + (index >> bits);
    tokens_.push_back({257 + n, code, length - kLengths[n], extra,
                       static_cast<int>(index & ((1u << bits) - 1)), bits});
    ++data_[257 + n];
    ++distances_[code];
    extra_ += extra + bits;
  }
  bool Full() const { return tokens_.size() == kBlock; }

  void Flush(Stream& out, std::string_view raw, bool stored, bool final) {
    ++data_[kEob];
    const Alphabet variable{Tree{}.Build(data_, 15),
                            Tree{}.Build(distances_, 15)};
    Header header;
    const int dynamic_bits = Cost(variable) + header.Prepare(variable);
    const int fixed_bytes = (Cost(Fixed()) + 7) / 8;
    const int best = std::min(fixed_bytes, (dynamic_bits + 7) / 8);
    out.Put(final, 1);
    if (stored && raw.size() + 4 <= static_cast<size_t>(best)) {
      out.Put(0, 2);
      out.Align();
      out.Put(raw.size(), 16);
      out.Put(raw.size() ^ 0xffff, 16);
      out.Copy(raw);
    } else {
      const bool fixed = fixed_bytes == best;
      const auto& codes = fixed ? Fixed() : variable;
      out.Put(fixed ? 1 : 2, 2);
      if (!fixed) header.Write(out, codes);
      for (auto t : tokens_) {
        codes.data.Write(out, t.symbol);
        if (t.symbol > kEob) {
          out.Put(t.low, t.count);
          codes.distances.Write(out, t.distance_code);
          out.Put(t.offset, t.offset_bits);
        }
      }
      codes.data.Write(out, kEob);
    }
    data_.fill(0);
    distances_.fill(0);
    extra_ = 0;
    tokens_.clear();
  }

 private:
  int Cost(const Alphabet& codes) const {
    int bits = 3 + extra_;
    for (int i = 0; i < kSymbols; ++i) {
      bits += data_[i] * codes.data.widths[i] +
              distances_[i] * codes.distances.widths[i];
    }
    return bits;
  }
  Counts data_{};
  Counts distances_{};
  int extra_ = 0;
  std::vector<Token> tokens_;
};

// Level 6 uses a 32 KiB dictionary, 128 probes and one byte of lookahead
// before committing a match shorter than 16. Absolute positions keep sliding
// cheap, but the oldest slot at each window origin remains a sentinel.
struct Match {
  int length = 2;
  int distance = 0;
};
class Dictionary {
 public:
  explicit Dictionary(std::string_view input)
      : input_(input), heads_(kWindow), links_(kWindow) {}

  int Insert(int pos) {
    if (End() - pos < 3) return 0;
    const auto* s = reinterpret_cast<const uint8_t*>(input_.data() + pos);
    unsigned key = ((s[0] << 10) ^ (s[1] << 5) ^ s[2]) & (kWindow - 1);
    return links_[pos % kWindow] = std::exchange(heads_[key], pos);
  }
  int End() const { return static_cast<int>(input_.size()); }
  int Origin() const { return origin_; }
  Match Next(int pos, int previous) {
    // At exactly the last full lookahead, the original dictionary is
    // still in use. Sliding one byte early loses a valid farthest match
    // because the first index of the new window is a sentinel.
    constexpr int kSlide = kWindow + kDistance;
    const int offset = pos - origin_;
    if (offset > kSlide || (offset == kSlide && End() - pos < kLongest + 4)) {
      origin_ += kWindow;
    }
    int at = Insert(pos);
    if (previous >= 16 || at <= origin_ || pos - at > kDistance) return {};
    const int limit = std::min(kLongest, End() - pos);
    int best = previous;
    Match result;
    if (best >= limit) return result;
    int remaining = previous < 8 ? 128 : 32;
    const char* ptr = input_.data() + pos;
    do {
      const char* other = input_.data() + at;
      if (other[best] == ptr[best] && other[best - 1] == ptr[best - 1] &&
          other[0] == ptr[0] && other[1] == ptr[1]) {
        int n = 2;
        while (n < limit && ptr[n] == other[n]) ++n;
        if (n > best) {
          best = n;
          result = {n, pos - at};
          if (best >= 128 || best == limit) break;
        }
      }
      at = links_[at % kWindow];
    } while (at > std::max(origin_, pos - kDistance) && --remaining);
    if (result.length == 3 && result.distance > 4096) return {};
    return result;
  }

 private:
  std::string_view input_;
  std::vector<int> heads_;
  std::vector<int> links_;
  int origin_ = 0;
};

uint32_t Adler(std::string_view input) {
  uint32_t sum = 1, prefix = 0;
  while (!input.empty()) {
    const auto part = input.substr(0, 4096);
    for (unsigned char byte : part) {
      sum += byte;
      prefix += sum;
    }
    sum %= 65521;
    prefix %= 65521;
    input.remove_prefix(part.size());
  }
  return (prefix << 16) | sum;
}
}  // namespace

bool EncodeZlib(std::string_view input, size_t limit, std::string* output) {
  if (output == nullptr || limit < 8 || input.size() > INT32_MAX) {
    return false;
  }
  Stream out(limit, input.size());
  out.Put(0x9c78, 16);
  Dictionary dict(input);
  Block block;
  int begin = 0;
  auto flush = [&](int end, bool final) {
    block.Flush(out, input.substr(begin, end - begin),
                begin >= dict.Origin() && end - begin <= 65535, final);
    begin = end;
  };
  Match pending;
  bool delayed = false;
  int pos = 0;
  while (pos < dict.End()) {
    Match current = dict.Next(pos, pending.length);
    if (pending.length >= 3 && current.length <= pending.length) {
      block.Match(pending.length, pending.distance);
      const int end = pos - 1 + pending.length;
      while (++pos < end) dict.Insert(pos);
      pending = {};
      delayed = false;
    } else {
      if (delayed) block.Literal(input[pos - 1]);
      delayed = true;
      pending = current;
      ++pos;
    }
    if (block.Full()) {
      flush(pos - delayed, false);
      if (out.Full()) return false;
    }
  }
  if (delayed) block.Literal(input.back());
  flush(pos, true);
  if (out.Full()) return false;
  out.Align();
  const uint32_t check = Adler(input);
  for (int shift : {24, 16, 8, 0}) out.Put((check >> shift) & 255, 8);
  if (out.Full()) return false;
  *output = out.Take();
  return true;
}

uint32_t PngCrc32(std::string_view input) {
  static constexpr auto table = [] {
    std::array<uint32_t, 256> crc{};
    for (uint32_t i = 0; i < crc.size(); ++i) {
      uint32_t n = i;
      for (int j = 0; j < 8; ++j) {
        n = (n >> 1) ^ (n & 1 ? 0xedb88320u : 0u);
      }
      crc[i] = n;
    }
    return crc;
  }();
  uint32_t crc = 0xffffffffu;
  for (uint8_t byte : input) crc = table[(crc ^ byte) & 255] ^ (crc >> 8);
  return ~crc;
}

const char* DeflateSourceSha256() {
  static_assert(sizeof(Q4T_DEFLATE_SOURCE_SHA256) == 65);
  return Q4T_DEFLATE_SOURCE_SHA256;
}

}  // namespace q4t::io
