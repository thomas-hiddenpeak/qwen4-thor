#include "q4t/io/zip_decode.h"

#include <algorithm>
#include <array>
#include <bit>
#include <cstdint>
#include <span>
#include <utility>
#include <vector>

namespace q4t::io {
namespace {
// Zstandard frames in ZIP method 93. RFC 8878, sections 3 and 4.
// Offsets point into the already bounded output. No allocation is based on
// the declared window, and ZIP entries have no external dictionary.
using View = std::string_view;
struct Invalid {};
void Check(bool ok) {
  if (!ok) throw Invalid{};
}
View Take(View* data, size_t n) {
  Check(n <= data->size());
  const auto result = data->substr(0, n);
  data->remove_prefix(n);
  return result;
}
uint64_t Read(View* data, unsigned n = 1) {
  auto bytes = Take(data, n);
  uint64_t result = 0;
  while (n) result = (result << 8) | static_cast<uint8_t>(bytes[--n]);
  return result;
}

// Low 32 bits of XXH64 with seed zero are the optional frame checksum.
uint32_t Checksum(View data) {
  constexpr uint64_t p1 = 11400714785074694791ULL, p2 = 14029467366897019727ULL,
                     p3 = 1609587929392839161ULL, p4 = 9650029242287828579ULL,
                     p5 = 2870177450012600261ULL;
  auto round = [](uint64_t acc, uint64_t word) {
    return std::rotl(acc + word * p2, 31) * p1;
  };
  const auto size = data.size();
  uint64_t h = p5;
  if (size >= 32) {
    uint64_t lanes[]{p1 + p2, p2, 0, 0 - p1};
    while (data.size() >= 32) {
      for (auto& lane : lanes) lane = round(lane, Read(&data, 8));
    }
    h = std::rotl(lanes[0], 1) + std::rotl(lanes[1], 7) +
        std::rotl(lanes[2], 12) + std::rotl(lanes[3], 18);
    for (auto lane : lanes) h = (h ^ round(0, lane)) * p1 + p4;
  }
  h += size;
  while (data.size() >= 8)
    h = std::rotl(h ^ round(0, Read(&data, 8)), 27) * p1 + p4;
  if (data.size() >= 4) h = std::rotl(h ^ (Read(&data, 4) * p1), 23) * p2 + p3;
  while (!data.empty()) h = std::rotl(h ^ (Read(&data) * p5), 11) * p1;
  h = (h ^ (h >> 33)) * p2;
  h = (h ^ (h >> 29)) * p3;
  return static_cast<uint32_t>(h ^ (h >> 32));
}

unsigned Extract(View bytes, size_t start, unsigned width) {
  Check(width <= 31 && start + width <= bytes.size() * 8);
  if (!width) return 0;
  auto range = bytes.substr(start / 8);
  return (Read(&range, (start % 8 + width + 7) / 8) >> (start % 8)) &
         ((1u << width) - 1);
}
class Reverse {
 public:
  explicit Reverse(View bytes) : bytes_(bytes) {
    Check(!bytes.empty() && bytes.back());
    remaining_ = (bytes.size() - 1) * 8 +
                 std::bit_width(static_cast<uint8_t>(bytes.back())) - 1;
  }
  size_t Left() const { return remaining_; }
  unsigned Bits(unsigned count) {
    Check(count <= remaining_);
    remaining_ -= count;
    return Extract(bytes_, remaining_, count);
  }

 private:
  View bytes_;
  size_t remaining_;
};

struct Cell {
  unsigned symbol = 0, bits = 0, base = 0;
  unsigned Next(Reverse* in) const { return base + in->Bits(bits); }
};
class Frequencies {
 public:
  void Load(View* input, unsigned mode, std::span<const int> defaults,
            unsigned accuracy, unsigned max_symbol, unsigned max_bits) {
    if (mode == 0)
      Build(defaults, accuracy);
    else if (mode == 1) {
      unsigned value = Read(input);
      Check(value <= max_symbol);
      log_ = 0;
      cells_.assign(1, {value, 0, 0});
    } else if (mode == 2)
      ReadTable(input, max_symbol, max_bits);
    else
      Check(!cells_.empty());
  }
  void ReadTable(View* input, unsigned max_symbol, unsigned max_bits) {
    size_t pos = 0;
    auto read = [&](unsigned width) {
      const auto bits = Extract(*input, pos, width);
      pos += width;
      return bits;
    };
    const unsigned log = read(4) + 5;
    Check(log <= max_bits);
    unsigned left = 1u << log;
    std::vector<int> counts;
    while (left) {
      Check(counts.size() <= max_symbol);
      const unsigned width = std::bit_width(left + 1);
      const unsigned cutoff = (1u << width) - left - 2;
      unsigned value = read(width - 1);
      if (value >= cutoff && read(1)) value += (1u << (width - 1)) - cutoff;
      const int count = static_cast<int>(value) - 1;
      const unsigned used = count < 0 ? 1 : count;
      Check(used <= left);
      left -= used;
      counts.push_back(count);
      if (!count) {
        unsigned zeros;
        do {
          zeros = read(2);
          Check(counts.size() + zeros <= max_symbol + 1);
          counts.insert(counts.end(), zeros, 0);
        } while (zeros == 3);
      }
    }
    Take(input, (pos + 7) / 8);
    Build(counts, log);
  }
  unsigned Begin(Reverse* in) const { return in->Bits(log_); }
  Cell Get(unsigned state) const {
    Check(state < cells_.size());
    return cells_[state];
  }

 private:
  void Build(std::span<const int> counts, unsigned log) {
    const unsigned size = 1u << log;
    unsigned top = size;
    log_ = log;
    cells_.assign(size, {});
    std::vector<unsigned> next(counts.size());
    for (unsigned i = 0; i < counts.size(); ++i) {
      if (counts[i] < 0) {
        next[i] = 1;
        cells_[--top].symbol = i;
      } else
        next[i] = counts[i];
    }
    const unsigned step = (size >> 1) + (size >> 3) + 3;
    unsigned slot = 0;
    for (unsigned i = 0; i < counts.size(); ++i) {
      for (int j = 0; j < counts[i]; ++j) {
        cells_[slot].symbol = i;
        do {
          slot = (slot + step) & (size - 1);
        } while (slot >= top);
      }
    }
    Check(!slot);
    for (auto& cell : cells_) {
      unsigned value = next[cell.symbol]++;
      Check(value > 0);
      cell.bits = log + 1 - std::bit_width(value);
      cell.base = (value << cell.bits) - size;
    }
  }
  unsigned log_ = 0;
  std::vector<Cell> cells_;
};

class Literals {
 public:
  std::string Decode(View* data, size_t limit) {
    Check(!data->empty());
    const auto first = static_cast<uint8_t>(data->front());
    const unsigned type = first & 3, format = (first >> 2) & 3;
    if (type < 2) {
      const auto n =
          (format & 1) ? Read(data, format == 1 ? 2 : 3) >> 4 : Read(data) >> 3;
      Check(n <= limit);
      if (!type) return std::string(Take(data, n));
      return std::string(n, static_cast<char>(Read(data)));
    }
    const auto width = format < 2 ? 10 : format == 2 ? 14 : 18;
    const auto header = Read(data, format < 2 ? 3 : format == 2 ? 4 : 5) >> 4;
    const size_t n = header & ((1u << width) - 1);
    Check(n <= limit);
    auto encoded = Take(data, header >> width);
    if (type == 2) Build(&encoded);
    Check(max_bits_ > 0);
    std::string out;
    out.reserve(n);
    if (!format)
      Stream(encoded, n, &out);
    else {
      const size_t part = (n + 3) / 4;
      Check(n >= part * 3);
      auto lengths = Take(&encoded, 6);
      for (unsigned i = 0; i < 3; ++i)
        Stream(Take(&encoded, Read(&lengths, 2)), part, &out);
      Stream(encoded, n - 3 * part, &out);
    }
    return out;
  }

 private:
  std::vector<unsigned> Weights(View* input) {
    unsigned size = Read(input);
    std::vector<unsigned> weights;
    if (size >= 128) {
      const auto n = size - 127;
      for (unsigned i = 0; i < n; i += 2) {
        const auto pair = Read(input);
        weights.push_back(pair >> 4);
        if (i + 1 < n) weights.push_back(pair & 15);
      }
    } else {
      auto stream = Take(input, size);
      Frequencies table;
      table.ReadTable(&stream, 11, 6);
      Reverse bits(stream);
      unsigned state[]{table.Begin(&bits), table.Begin(&bits)};
      for (unsigned i = 0;; i ^= 1) {
        Check(weights.size() < 255);
        auto cell = table.Get(state[i]);
        weights.push_back(cell.symbol);
        if (cell.bits > bits.Left()) {
          Check(weights.size() < 255);
          weights.push_back(table.Get(state[i ^ 1]).symbol);
          break;
        }
        state[i] = cell.Next(&bits);
      }
    }
    return weights;
  }
  void Build(View* input) {
    auto weights = Weights(input);
    unsigned used = 0;
    for (auto weight : weights) {
      Check(weight <= 11);
      if (weight) used += 1u << (weight - 1);
    }
    max_bits_ = std::bit_width(used);
    Check(max_bits_ && max_bits_ <= 11);
    const auto missing = (1u << max_bits_) - used;
    Check(std::has_single_bit(missing));
    weights.push_back(std::bit_width(missing));
    codes_.fill(-1);
    unsigned index = 0;
    for (unsigned w = 1; w <= max_bits_; ++w) {
      for (unsigned i = 0; i < weights.size(); ++i) {
        if (weights[i] != w) continue;
        const unsigned size = 1u << (w - 1);
        Check(!(index & (size - 1)));
        codes_[(1u << (max_bits_ + 1 - w)) + (index >> (w - 1))] = i;
        index += size;
      }
    }
    Check(index == (1u << max_bits_));
  }
  void Stream(View data, size_t count, std::string* out) const {
    Reverse bits(data);
    for (size_t i = 0; i < count; ++i) {
      unsigned index = 1;
      while (codes_[index] < 0) {
        Check(index < (1u << max_bits_));
        index = index * 2 + bits.Bits(1);
      }
      out->push_back(static_cast<char>(codes_[index]));
    }
    Check(!bits.Left());
  }
  unsigned max_bits_ = 0;
  std::array<int, 4096> codes_{};
};

// Normalized frequencies specified for the three predefined tables.
constexpr int kLiteral[]{4, 3, 2, 2, 2, 2, 2, 2, 2,  2,  2,  2,
                         2, 1, 1, 1, 2, 2, 2, 2, 2,  2,  2,  2,
                         2, 3, 2, 1, 1, 1, 1, 1, -1, -1, -1, -1};
constexpr int kMatch[]{1, 4, 3, 2, 2,  2,  2,  2,  2,  1,  1, 1, 1, 1,
                       1, 1, 1, 1, 1,  1,  1,  1,  1,  1,  1, 1, 1, 1,
                       1, 1, 1, 1, 1,  1,  1,  1,  1,  1,  1, 1, 1, 1,
                       1, 1, 1, 1, -1, -1, -1, -1, -1, -1, -1};
constexpr int kOffset[]{1, 1, 1, 1, 1, 1, 2, 2, 2, 1,  1,  1,  1,  1, 1,
                        1, 1, 1, 1, 1, 1, 1, 1, 1, -1, -1, -1, -1, -1};

unsigned Length(Reverse* bits, unsigned code, bool match) {
  const unsigned exact = match ? 32 : 16;
  const unsigned start = match ? 35 : 16;
  if (code < exact) return code + (match ? 3 : 0);
  unsigned index = code - exact;
  if (index < 9) {
    constexpr unsigned extra[]{1, 1, 1, 1, 2, 2, 3, 3, 4};
    constexpr unsigned base[]{0, 2, 4, 6, 8, 12, 16, 24, 32};
    return start + base[index] + bits->Bits(extra[index]);
  }
  if (match && index == 9) return 83 + bits->Bits(4);
  if (match && index == 10) return 99 + bits->Bits(5);
  const unsigned n = match ? index - 4 : index - 3;
  return (1u << n) + (match ? 3 : 0) + bits->Bits(n);
}
class Sequences {
 public:
  void Decode(View data, size_t limit, size_t window, std::string* out) {
    const auto bytes = literals_.Decode(&data, limit - out->size());
    View literals = bytes;
    unsigned n = Read(&data);
    if (n) {
      if (n == 255)
        n = Read(&data, 2) + 0x7f00;
      else if (n >= 128)
        n = ((n - 128) << 8) + Read(&data);
      Check(n && n <= (limit - out->size()) / 3);
      const unsigned modes = Read(&data);
      Check(!(modes & 3));
      lengths_.Load(&data, modes >> 6, kLiteral, 6, 35, 9);
      offsets_.Load(&data, (modes >> 4) & 3, kOffset, 5, 31, 8);
      matches_.Load(&data, (modes >> 2) & 3, kMatch, 6, 52, 9);
      Reverse bits(data);
      unsigned length_state = lengths_.Begin(&bits);
      unsigned offset_state = offsets_.Begin(&bits);
      unsigned match_state = matches_.Begin(&bits);
      while (n--) {
        const auto l = lengths_.Get(length_state);
        const auto o = offsets_.Get(offset_state);
        const auto m = matches_.Get(match_state);
        const auto code = (1u << o.symbol) + bits.Bits(o.symbol);
        const auto match = Length(&bits, m.symbol, true);
        const auto literal = Length(&bits, l.symbol, false);
        const unsigned distance = Distance(code, literal == 0);
        Check(literal <= limit - out->size());
        out->append(Take(&literals, literal));
        Check(distance && distance <= window && distance <= out->size() &&
              match <= limit - out->size());
        const auto pos = out->size() - distance;
        for (unsigned i = 0; i < match; ++i) out->push_back((*out)[pos + i]);
        if (n) {
          length_state = l.Next(&bits);
          match_state = m.Next(&bits);
          offset_state = o.Next(&bits);
        }
      }
      Check(!bits.Left());
    } else
      Check(data.empty());
    Check(literals.size() <= limit - out->size());
    out->append(literals);
  }

 private:
  unsigned Distance(unsigned code, bool empty) {
    unsigned rank = 2;
    unsigned value = code - 3;
    if (code <= 3) {
      const auto index = code - 1 + empty;
      if (index == 3)
        value = recent_[0] - 1;
      else {
        value = recent_[index];
        rank = index;
      }
    }
    while (rank) {
      recent_[rank] = recent_[rank - 1];
      --rank;
    }
    recent_[0] = value;
    return value;
  }
  unsigned recent_[3]{1, 4, 8};
  Literals literals_;
  Frequencies lengths_, offsets_, matches_;
};
// Offset history, entropy tables, window and checksum restart at every frame.
std::string Frame(View& data, size_t size, const ZipActive& active) {
  const auto descriptor = Read(&data);
  Check(!(descriptor & 8));
  const bool single = descriptor & 32;
  uint64_t window = size;
  if (!single) {
    const auto code = Read(&data);
    const uint64_t base = uint64_t{1024} << (code >> 3);
    window = base + (base >> 3) * (code & 7);
  }
  constexpr unsigned id_size[]{0, 1, 2, 4};
  Check(Read(&data, id_size[descriptor & 3]) == 0);
  const unsigned flag = descriptor >> 6;
  const unsigned length = flag ? (1u << flag) : static_cast<unsigned>(single);
  size_t frame_limit = size;
  if (length) {
    const auto content = Read(&data, length);
    Check(content <= size);
    frame_limit = content + (length == 2 ? 256 : 0);
    Check(frame_limit <= size);
    if (single) window = frame_limit;
  }
  Sequences sequences;
  std::string out;
  bool last = false;
  const size_t block = std::min<uint64_t>(window, 131072);
  while (!last) {
    Check(!active || active());
    const auto header = Read(&data, 3);
    last = header & 1;
    unsigned type = (header >> 1) & 3;
    const size_t count = header >> 3;
    Check(type != 3 && count <= block);
    const auto limit = std::min(frame_limit, out.size() + block);
    if (type == 2)
      sequences.Decode(Take(&data, count), limit, window, &out);
    else {
      Check(count <= limit - out.size());
      if (type)
        out.append(count, static_cast<char>(Read(&data)));
      else
        out.append(Take(&data, count));
    }
  }
  Check(!length || out.size() == frame_limit);
  if (descriptor & 4) Check(Checksum(out) == Read(&data, 4));
  return out;
}
}  // namespace

ZipDecoded ReadZipZstd(View data, size_t size, const ZipActive& active,
                       std::string* output) {
  try {
    Check(output && !data.empty());
    std::string out;
    while (!data.empty()) {
      Check(!active || active());
      const auto magic = Read(&data, 4);
      if ((magic & 0xfffffff0u) == 0x184d2a50) {
        const auto skip = Read(&data, 4);
        Take(&data, skip);
        continue;
      }
      Check(magic == 0xfd2fb528);
      auto frame = Frame(data, size - out.size(), active);
      if (out.empty())
        out = std::move(frame);
      else
        out += frame;
    }
    Check(out.size() == size);
    *output = std::move(out);
    return ZipDecoded::kOk;
  } catch (const Invalid&) {
    return ZipDecoded::kInvalid;
  }
}
}  // namespace q4t::io
