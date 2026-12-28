#include "q4t/vision/raster.h"

#include <algorithm>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <vector>

#include "q4t/io/inflate.h"
#include "q4t/test.h"
#include "q4t/trace/sha256.h"

namespace {
using namespace q4t::vision;
std::vector<uint8_t> Fixture(const char* name) {
  std::ifstream file(
      std::filesystem::path(__FILE__).parent_path() / "fixtures" / name,
      std::ios::binary);
  return {std::istreambuf_iterator<char>(file), {}};
}

Q4T_TEST(vision_raster_pixels_and_per_invocation_heap_limit) {
  struct Sample {
    const char* name;
    const char* rgb;
    const char* rgba;
  };
  // Pixel hashes from the previous CPU implementation. The small synthetic
  // images cover Adam7, sub-byte indices, 16-bit tRNS and progressive scans.
  const Sample samples[] = {
      {"vision_raster/indexed.png",
       "b1bfafe85381100d39694700417efff63be18b585d9befd5f5fe75ec33bb056c",
       "054a1ab562c0e5feaa81e4e91dc1d8ee2dfc2e594345d6db95319ec6124319fe"},
      {"vision_raster/wide.png",
       "2922a507415effd594ae962196f3b8300fa27379d8db00c0f026aac4f5f85a65",
       "1e1ace22af52bfa091e2546a9c97c96a1a0a5ffd50de61170bc155c9c4ae5976"},
      {"vision_raster/progressive.jpg",
       "b77a3760ca2f873336fb570ef4a552ca790d8d09cff22abf0eeee42586b9e29b",
       "7b0d8702af3866ff5812defbfd3a9eebc17fa224c4ec358121e9ae0bb3833350"},
      {"file_images/gif/transparent.gif",
       "da4f54595243ce0374b365c49c9ba9fb8283f129e91f211db233108a402c7835",
       "17b3f38dee77488e70bf89c292a021d07fd951fb34dd00e6940ccd7c8c30a415"},
      {"file_images/gif/offset.gif",
       "cdf091de73f2770f39277b4061757c0426a606156c0d4a248483ee5850a11163",
       "4d360572097345170ff483a5f6bb6b41f33cf88a727208f8369bd592ee09290b"},
      {"file_images/original.jpg",
       "d45d987fe259903e1c620f9e40a9d908082407f95f4c4af735a5e8db05316f6e",
       "5c20fa6f41113fba815ccdf2684c94b6437e87de74f92f84b7cf3537037d33d4"},
  };
  for (const auto& sample : samples) {
    const auto bytes = Fixture(sample.name);
    Q4T_CHECK(!bytes.empty() && !DecodeRaster(bytes, 2).pixels);
    for (int channels : {3, 4}) {
      ProcessorResult result;
      ProcessorOptions options;
      options.result = &result;
      const auto decoded = DecodeRaster(bytes, channels, options);
      Q4T_CHECK(decoded.pixels && !decoded.limited);
      const size_t n = size_t(decoded.width) * decoded.height * channels;
      const auto hash = q4t::trace::Sha256({decoded.pixels.get(), n});
      Q4T_CHECK(q4t::trace::HexDigest(hash) ==
                (channels == 3 ? sample.rgb : sample.rgba));
      Q4T_CHECK(result.decoder_peak_bytes >= n);
      options.decoder_owned_bytes = result.decoder_peak_bytes;
      Q4T_CHECK(DecodeRaster(bytes, channels, options).pixels);
      --options.decoder_owned_bytes;
      result = {};
      auto denied = DecodeRaster(bytes, channels, options);
      Q4T_CHECK(!denied.pixels && denied.limited &&
                result.decoder_peak_bytes <= options.decoder_owned_bytes);
    }
  }
  return true;
}

Q4T_TEST(vision_png_final_padding_and_sample_depth_transparency) {
  // The checksum spans two IDATs. The last byte is unused. Only the low
  // byte of the 0xab2a transparency sample counts in 8-bit grayscale.
  for (const auto* name : {"vision_raster/padded.png",
                           "vision_raster/empty-alpha.png"}) {
    auto image = DecodeRaster(Fixture(name), 4);
    Q4T_CHECK(image.pixels && image.width == 1 && image.height == 1);
    for (int i = 0; i < 3; ++i) Q4T_CHECK(image.pixels.get()[i] == 42);
    const bool indexed = std::string_view(name).ends_with("empty-alpha.png");
    Q4T_CHECK(image.pixels.get()[3] == (indexed ? 255 : 0));
  }
  // Bad Adler-32 with correct chunk CRC and trailing padding.
  Q4T_CHECK(!DecodeRaster(Fixture("vision_raster/bad-adler.png"), 3).pixels);
  // A raw ZIP member still has to consume every compressed byte.
  std::string bytes("\x01\x01\x00\xfe\xffZ", 6), content;
  Q4T_CHECK(q4t::io::InflateRaw(bytes, 1, {}, &content) && content == "Z");
  bytes.push_back(0);
  Q4T_CHECK(!q4t::io::InflateRaw(bytes, 1, {}, &content));
  return true;
}

Q4T_TEST(vision_raster_rejects_truncated_or_invalid_data_without_pixels) {
  for (auto name : {"vision_raster/progressive.jpg", "vision_raster/wide.png",
                    "vision_raster/indexed.png", "file_images/gif/local.gif"}) {
    auto bytes = Fixture(name);
    Q4T_CHECK(DecodeRaster(bytes, 3).pixels);
    bytes.pop_back();
    auto decoded = DecodeRaster(bytes, 4);
    Q4T_CHECK(!decoded.pixels && !decoded.limited);
  }
  auto png = Fixture("vision_raster/indexed.png");
  Q4T_CHECK(png.size() > 16);
  png[png.size() - 13] ^= 1;
  Q4T_CHECK(!DecodeRaster(png, 3).pixels);
  const auto gif = Fixture("file_images/gif/animated.gif");
  Q4T_CHECK(!gif.empty() && !DecodeRaster(gif, 3).pixels);
  auto jpeg = Fixture("vision_raster/progressive.jpg");
  for (size_t size = 1; size < jpeg.size(); ++size)
    Q4T_CHECK(!DecodeRaster({jpeg.data(), size}, 3).pixels);
  return true;
}
}  // namespace
