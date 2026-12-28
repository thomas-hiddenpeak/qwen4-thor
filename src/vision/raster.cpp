#include "raster_internal.h"

#include <algorithm>
#include <cstdlib>
#include <new>

namespace q4t::vision {
namespace {
struct Limit {};
}  // namespace

void FreeRaster::operator()(uint8_t* ptr) const noexcept { std::free(ptr); }

Pixels raster::Decoder::Allocate(size_t count, size_t size) {
  const size_t left = options.decoder_owned_bytes - owned;
  if (!count || !size || count > left / size) throw Limit{};
  const size_t bytes = count * size;
  Pixels p(static_cast<uint8_t*>(std::malloc(bytes)));
  if (!p) throw std::bad_alloc();
  owned += bytes;
  if (auto* result = options.result)
    result->decoder_peak_bytes = std::max(result->decoder_peak_bytes, owned);
  return p;
}

Raster DecodeRaster(std::span<const uint8_t> source, int channels,
                    const ProcessorOptions& options) {
  raster::Decoder decoder{options, channels};
  auto& h = decoder.header;
  if ((channels != 3 && channels != 4) || !ReadMediaHeader(source, &h))
    return {};
  try {
    decoder.pixels = decoder.Allocate(size_t{h.width} * h.height, channels);
    switch (h.format) {
      case MediaFormat::kPng:
        decoder.Png(source);
        break;
      case MediaFormat::kGif:
        decoder.Gif(source);
        break;
      case MediaFormat::kJpeg:
        decoder.Jpeg(source);
        break;
      default:
        return {};
    }
    return {std::move(decoder.pixels), int(h.width), int(h.height)};
  } catch (const raster::Invalid&) {
    return {};
  } catch (const Limit&) {
    return {nullptr, 0, 0, true};
  }
}
}  // namespace q4t::vision
