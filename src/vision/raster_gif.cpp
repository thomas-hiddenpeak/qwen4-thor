#include "raster_internal.h"

#include <algorithm>
#include <array>
#include <cstring>

namespace q4t::vision::raster {
namespace {
// Codes are packed least significant bit first across the sub-blocks.
// ReadGifFrame has validated the entire container and block lengths.
class Codes {
 public:
  explicit Codes(Bytes blocks) : blocks_(blocks) {}
  int Next(unsigned bits) {
    while (available_ < bits) {
      if (!in_block_) {
        in_block_ = blocks_.front();
        if (!in_block_) return -1;
        blocks_ = blocks_.subspan(1);
      }
      word_ |= unsigned(blocks_.front()) << available_;
      --in_block_;
      blocks_ = blocks_.subspan(1);
      available_ += 8;
    }
    unsigned code = word_ & ((1u << bits) - 1);
    word_ >>= bits;
    available_ -= bits;
    return int(code);
  }

 private:
  Bytes blocks_;
  unsigned in_block_ = 0, available_ = 0, word_ = 0;
};

struct Entry {
  uint16_t prefix;
  uint8_t last;
};

template <typename Emit>
void Unpack(Bytes input, Emit emit) {
  const int clear = 1 << input.front();
  Codes codes(input.subspan(1));
  unsigned width = input.front() + 1;
  int next = clear + 2, previous = -1;
  std::array<Entry, 4096> dictionary;
  std::array<uint8_t, 4096> stack;
  for (;;) {
    int code = codes.Next(width);
    if (code == clear) {
      previous = -1;
      next = clear + 2;
      width = input.front() + 1;
      continue;
    }
    if (code == clear + 1) return;
    Require(code >= 0 && code <= next && (previous >= 0 || code < clear));
    // The first occurrence of previous + first(previous) can refer to
    // the slot that this very code is about to define.
    int cursor = code == next ? previous : code;
    size_t size = 0;
    while (cursor >= clear) {
      Require(cursor > clear + 1 && cursor < next && size < stack.size());
      const auto entry = dictionary[cursor];
      stack[size++] = entry.last;
      cursor = entry.prefix;
    }
    emit(cursor);
    while (size) emit(stack[--size]);
    if (code == next) emit(cursor);
    if (previous >= 0 && next < 4096) {
      dictionary[next++] = {uint16_t(previous), uint8_t(cursor)};
      if (next == (1 << width) && width < 12) ++width;
    }
    previous = code;
  }
}
}  // namespace

void Decoder::Gif(Bytes source) {
  GifFrame frame;
  Require(bool(ReadGifFrame(source, &frame)));
  uint8_t background[4]{};
  if (channels == 3) {
    std::copy_n(frame.palette_zero.data(), 3, background);
  } else if ((source[10] & 128) && source[11] != 0) {
    // Retain the preview's historical blue-first global background for
    // uncovered pixels. Visible indices and the model use RGB throughout.
    const auto* color = source.data() + 13 + 3 * source[11];
    std::reverse_copy(color, color + 3, background);
    background[3] = 255;
  }
  if (frame.width != header.width || frame.height != header.height)
    for (size_t i = 0; i < size_t{header.width} * header.height; ++i)
      std::memcpy(pixels.get() + i * channels, background, channels);

  constexpr unsigned starts[] = {0, 4, 2, 1};
  constexpr unsigned steps[] = {8, 8, 4, 2};
  unsigned x = 0, y = 0, pass = 0;
  const auto* palette = source.data() + frame.palette_offset;
  Unpack(source.subspan(frame.data_offset), [&](unsigned index) {
    Require(y < frame.height && index < frame.palette_colors);
    size_t pos = size_t{frame.top + y} * header.width + frame.left + x;
    auto* p = pixels.get() + pos * channels;
    if (channels == 4 && int(index) == frame.transparent_index) {
      std::memset(p, 0, 4);
    } else {
      std::memcpy(p, palette + index * 3, 3);
      if (channels == 4) p[3] = 255;
    }
    if (++x == frame.width) {
      x = 0;
      y += frame.interlaced ? steps[pass] : 1;
      if (frame.interlaced)
        while (y >= frame.height && pass < 3) y = starts[++pass];
    }
  });
  Require(!x && y >= frame.height);
}
}  // namespace q4t::vision::raster
