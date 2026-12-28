#include "webp_internal.h"

namespace q4t::vision::webp {
const char* SourceSha256() { return Q4T_WEBP_SOURCE_SHA256; }

namespace {
void Alpha(Bytes data, int w, int h, Plane& alpha) {
  Require(data.size() > 1);
  const int header = data.front();
  const int filter = (header >> 2) & 3;
  Require(header < 32 && (header & 3) <= 1);
  data = data.subspan(1);
  alpha.Allocate(w, h);
  if (header & 1) {
    const auto pixels = Lossless(data, w, h);
    for (size_t i = 0; i < pixels.size(); ++i) alpha.bytes[i] = pixels[i] >> 8;
  } else {
    Require(data.size() >= alpha.bytes.size());
    std::copy_n(data.data(), alpha.bytes.size(), alpha.bytes.data());
  }
  if (!filter) return;
  for (int y = 0; y < h; ++y) {
    for (int x = 0; x < w; ++x) {
      const int left = x ? alpha.Get(x - 1, y) : 0;
      const int above = y ? alpha.Get(x, y - 1) : 0;
      int pred = 0;
      if (!y)
        pred = left;
      else if (!x)
        pred = above;
      else if (filter == 1)
        pred = left;
      else if (filter == 2)
        pred = above;
      else
        pred = Clip(left + above - alpha.Get(x - 1, y - 1));
      *alpha.At(x, y) += pred;
    }
  }
}
}  // namespace

bool Decode(std::string_view source, int w, int h, int dw, int dh, bool preview,
            std::vector<uint8_t>* output) {
  if (!output) return false;
  output->clear();
  try {
    Require(w > 0 && h > 0 && w <= 16384 && h <= 16384 && dw > 0 && dh > 0 &&
            dw <= w && dh <= h);
    Require(source.size() >= 12 && source.substr(0, 4) == "RIFF" &&
            source.substr(8, 4) == "WEBP");
    Bytes bytes(reinterpret_cast<const uint8_t*>(source.data()), source.size());
    Require(Little(bytes.subspan(4), 4) == bytes.size() - 8);
    Bytes alpha, data;
    bool lossless = false;
    for (size_t i = 12; i < bytes.size();) {
      Require(bytes.size() - i >= 8);
      const auto kind = source.substr(i, 4);
      const size_t n = Little(bytes.subspan(i + 4), 4);
      i += 8;
      Require(n + (n & 1) <= bytes.size() - i);
      if (kind == "ALPH") {
        Require(alpha.empty() && data.empty() && n > 0);
        alpha = bytes.subspan(i, n);
      } else if (kind == "VP8 " || kind == "VP8L") {
        Require(data.empty() && n >= 5);
        data = bytes.subspan(i, n);
        lossless = kind == "VP8L";
      } else if (kind == "ANIM" || kind == "ANMF")
        return false;
      i += n + (n & 1);
    }
    Require(!data.empty());
    const size_t length = size_t(dw) * dh * (preview ? 4 : 3);
    if (lossless) {
      const unsigned info = Little(data.subspan(1), 4);
      Require(alpha.empty() && data.front() == 47 && !(info >> 29) &&
              int(info & 16383) + 1 == w && int((info >> 14) & 16383) + 1 == h);
      auto pixels = Lossless(data.subspan(5), w, h);
      output->resize(length);
      Pack(pixels, w, h, dw, dh, preview, output->data());
    } else {
      // Preserve the previous decoder's preview contract. When both
      // dimensions fall below three quarters it omits the loop filter.
      const bool filter = dw >= 3 * w / 4 || dh >= 3 * h / 4;
      auto frame = KeyFrame(data, w, h, filter);
      if (!alpha.empty()) Alpha(alpha, w, h, frame.alpha);
      output->resize(length);
      Pack(frame, w, h, dw, dh, preview, output->data());
    }
    return true;
  } catch (const Invalid&) {
    output->clear();
    return false;
  }
}
}  // namespace q4t::vision::webp
