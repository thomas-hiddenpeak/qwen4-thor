#include "q4t/server/file_video.h"

#include <dlfcn.h>
#include <fcntl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cstring>
#include <functional>
#include <mutex>

#include "file_video_affine.h"
#include "file_video_container.h"
#include "file_video_geometry.h"
#include "file_video_layers.h"
#include "file_video_layer_record.h"
#include "file_video_orientation.h"
#include "file_video_projective.h"
#include "file_video_protocol.h"
#include "media_codec_runtime.h"
#include "object_protocol.h"
#include "q4t/server/lifetime.h"
#include "q4t/vision/media_plan.h"

#ifdef Q4T_HAVE_GSTREAMER_HEADERS
#include <gst/app/gstappsink.h>
#include <gst/app/gstappsrc.h>
#include <gst/gst.h>
#include <gst/video/video.h>
#endif

namespace q4t::server {
namespace {
using namespace object_detail;
using namespace video_detail;
#ifdef Q4T_HAVE_GSTREAMER_HEADERS
using media_detail::Runtime;
struct TransformedSize {
  uint32_t width = 0, height = 0;
};
Failure GetTransformedSize(const DisplayMatrices& matrices, uint32_t width,
                           uint32_t height, const FileVideoLimits& limits,
                           TransformedSize* result, const TrackSize& extent) {
  if (!FractionalTrack(extent) && IsAffine(matrices.movie) &&
      IsAffine(matrices.track)) {
    AffineGeometry geometry;
    const auto status =
        MakeAffineGeometry(matrices, width, height, limits, &geometry);
    *result = {geometry.width, geometry.height};
    return status;
  }
  ProjectiveGeometry geometry;
  const auto status =
      MakeProjectiveGeometry(matrices, width, height, limits, &geometry,
                             FractionalTrack(extent) ? extent : TrackSize{});
  *result = {geometry.width, geometry.height};
  return status;
}
// Reuse the already loaded PNG plugin. A single bounded pipeline serves all
// frames of this request; no per-frame process or thread-pool proliferation.
class PngEncoder {
 public:
  explicit PngEncoder(Runtime& api) : api_(api) {}
  ~PngEncoder() {
    if (pipeline_) {
      api_.gst_element_set_state_fn(pipeline_, GST_STATE_NULL);
      api_.gst_object_unref_fn(pipeline_);
    }
  }
  Failure Encode(uint32_t width, uint32_t height,
                 const std::vector<uint8_t>& rgb, uint64_t max_bytes,
                 std::string* png) {
    if (!pipeline_) {
      const auto status = Initialize(width, height);
      if (status != Failure::kNone) return status;
    }
    if (int(width) != info_.width || int(height) != info_.height ||
        rgb.size() != size_t(width) * height * 3)
      return Failure::kInvalid;
    auto* buffer =
        api_.gst_buffer_new_allocate_fn(nullptr, info_.size, nullptr);
    if (!buffer) return Failure::kCapacity;
    for (uint32_t row = 0; row < height; ++row) {
      if (api_.gst_buffer_fill_fn(
              buffer, info_.offset[0] + size_t(row) * info_.stride[0],
              rgb.data() + size_t(row) * width * 3, width * 3) != width * 3) {
        api_.Mini(buffer);
        return Failure::kInvalid;
      }
    }
    GST_BUFFER_PTS(buffer) = frames_++ * GST_SECOND;
    GST_BUFFER_DURATION(buffer) = GST_SECOND;
    if (api_.gst_app_src_push_buffer_fn(reinterpret_cast<GstAppSrc*>(input_),
                                        buffer) != GST_FLOW_OK)
      return Failure::kInvalid;
    auto* sample = api_.gst_app_sink_try_pull_sample_fn(
        reinterpret_cast<GstAppSink*>(output_), 5 * GST_SECOND);
    if (!sample) return Failure::kInvalid;
    ScopeExit release([&] { api_.Mini(sample); });
    auto* encoded = api_.gst_sample_get_buffer_fn(sample);
    if (!encoded) return Failure::kInvalid;
    const auto size = api_.gst_buffer_get_size_fn(encoded);
    if (!size || size > max_bytes) return Failure::kCapacity;
    png->resize(size);
    return api_.gst_buffer_extract_fn(encoded, 0, png->data(), size) == size
               ? Failure::kNone
               : Failure::kInvalid;
  }

 private:
  Failure Initialize(uint32_t width, uint32_t height) {
    if (!api_.gst_video_info_set_format_fn(&info_, GST_VIDEO_FORMAT_RGB, width,
                                           height))
      return Failure::kInvalid;
    pipeline_ = api_.gst_pipeline_new_fn(nullptr);
    if (!pipeline_) return Failure::kCapacity;
    std::vector<GstElement*> nodes;
    for (const char* name : {"appsrc", "pngenc", "appsink"}) {
      auto* node = api_.gst_element_factory_make_fn(name, nullptr);
      if (!node) return Failure::kDependency;
      if (!api_.gst_bin_add_fn(reinterpret_cast<GstBin*>(pipeline_), node)) {
        api_.gst_object_unref_fn(node);
        return Failure::kInvalid;
      }
      nodes.push_back(node);
    }
    input_ = nodes[0];
    output_ = nodes[2];
    const auto description =
        "video/x-raw,format=RGB,pixel-aspect-ratio=1/1,"
        "framerate=1/1,width=" +
        std::to_string(width) + ",height=" + std::to_string(height);
    auto* caps = api_.gst_caps_from_string_fn(description.c_str());
    if (!caps) return Failure::kCapacity;
    api_.g_object_set_fn(input_, "caps", caps, "format", GST_FORMAT_TIME,
                         "block", TRUE, "max-bytes", guint64(info_.size),
                         nullptr);
    api_.Mini(caps);
    api_.g_object_set_fn(output_, "sync", FALSE, "async", FALSE, "max-buffers",
                         guint{1}, "drop", FALSE, "wait-on-eos", FALSE,
                         nullptr);
    if (!api_.gst_element_link_fn(nodes[0], nodes[1]) ||
        !api_.gst_element_link_fn(nodes[1], nodes[2]) ||
        api_.gst_element_set_state_fn(pipeline_, GST_STATE_PLAYING) ==
            GST_STATE_CHANGE_FAILURE)
      return Failure::kInvalid;
    return Failure::kNone;
  }
  Runtime& api_;
  GstElement *pipeline_ = nullptr, *input_ = nullptr, *output_ = nullptr;
  GstVideoInfo info_{};
  uint64_t frames_ = 0;
};

template <class Consume>
Failure WithPixelSample(Runtime& api, GstSample* sample, uint32_t width,
                        uint32_t height, bool alpha, Consume consume) {
  GstVideoInfo info{};
  auto* caps = api.gst_sample_get_caps_fn(sample);
  auto* buffer = api.gst_sample_get_buffer_fn(sample);
  if (!caps || !buffer || !api.gst_video_info_from_caps_fn(&info, caps) ||
      GST_VIDEO_INFO_FORMAT(&info) !=
          (alpha ? GST_VIDEO_FORMAT_RGBA : GST_VIDEO_FORMAT_RGB) ||
      info.width != int(width) || info.height != int(height))
    return Failure::kInvalid;
  GstVideoFrame frame{};
  if (!api.gst_video_frame_map_fn(&frame, &info, buffer, GST_MAP_READ))
    return Failure::kInvalid;
  ScopeExit unmap([&] { api.gst_video_frame_unmap_fn(&frame); });
  const auto stride = GST_VIDEO_FRAME_PLANE_STRIDE(&frame, 0);
  const auto start = reinterpret_cast<uintptr_t>(frame.data[0]);
  const auto base = reinterpret_cast<uintptr_t>(frame.map[0].data);
  if (stride <= 0 || start < base || start - base > frame.map[0].size)
    return Failure::kInvalid;
  std::span<const uint8_t> view(static_cast<const uint8_t*>(frame.data[0]),
                                frame.map[0].size - (start - base));
  return consume(view, size_t(stride));
}

Failure TransformSample(Runtime& api, GstSample* sample,
                        const DisplayMatrices& matrices,
                        const DisplayClips& clips, const DisplayGeometry& shape,
                        const FileVideoLimits& limits, PngEncoder* encoder,
                        std::string* png) {
  return WithPixelSample(
      api, sample, shape.square_width, shape.square_height, false,
      [&](auto view, size_t stride) {
        TransformedSize dimensions;
        std::vector<uint8_t> rgb;
        Failure status;
        if (!FractionalTrack(clips.track_size) && IsAffine(matrices.movie) &&
            IsAffine(matrices.track)) {
          AffineGeometry geometry;
          status =
              RenderAffineRgb(matrices, shape.square_width, shape.square_height,
                              view, stride, limits, &geometry, &rgb, clips);
          dimensions = {geometry.width, geometry.height};
        } else {
          ProjectiveGeometry geometry;
          status = RenderProjectiveRgb(matrices, shape.square_width,
                                       shape.square_height, view, stride,
                                       limits, &geometry, &rgb, clips);
          dimensions = {geometry.width, geometry.height};
        }
        if (status != Failure::kNone) return status;
        return encoder->Encode(dimensions.width, dimensions.height, rgb,
                               limits.max_output_bytes, png);
      });
}

struct Pipeline {
  Runtime& api;
  const Request& request;
  std::string_view source;
  Pipeline(Runtime& runtime, const Request& options, std::string_view bytes)
      : api(runtime), request(options), source(bytes) {}
  GstElement *pipeline = nullptr, *convert = nullptr, *square_caps = nullptr;
  std::mutex source_mutex;
  std::mutex geometry_mutex;
  DisplayGeometry geometry;
  const DisplayMatrices* transform = nullptr;
  const DisplayClips* clips = nullptr;
  bool track_resized = false;
  bool keep_alpha = false;
  size_t offset = 0;
  std::atomic<Failure> failure{Failure::kNone};
  bool video = false;
  bool has_alternates = false;
  EbmlVideo ebml_video;
  bool packets_only = false;
  DisplayGeometry Geometry() {
    std::lock_guard lock(geometry_mutex);
    return geometry;
  }
  static GstPadProbeReturn RawCaps(GstPad*, GstPadProbeInfo* info,
                                   gpointer opaque) noexcept {
    auto& self = *static_cast<Pipeline*>(opaque);
    auto* event = GST_PAD_PROBE_INFO_EVENT(info);
    if (!event || GST_EVENT_TYPE(event) != GST_EVENT_CAPS)
      return GST_PAD_PROBE_OK;
    try {
      GstCaps* caps = nullptr;
      self.api.gst_event_parse_caps_fn(event, &caps);
      return self.ConfigureGeometry(caps) ? GST_PAD_PROBE_OK
                                          : GST_PAD_PROBE_DROP;
    } catch (...) {
      self.failure = Failure::kCapacity;
      return GST_PAD_PROBE_DROP;
    }
  }
  bool ConfigureGeometry(GstCaps* caps) {
    if (!caps) {
      failure = Failure::kInvalid;
      return false;
    }
    const auto* shape = api.gst_caps_get_structure_fn(caps, 0);
    int width = 0, height = 0, numerator = 1, denominator = 1;
    if (!api.gst_structure_get_int_fn(shape, "width", &width) ||
        !api.gst_structure_get_int_fn(shape, "height", &height) ||
        (api.gst_structure_has_field_fn(shape, "pixel-aspect-ratio") &&
         !api.gst_structure_get_fraction_fn(shape, "pixel-aspect-ratio",
                                            &numerator, &denominator))) {
      failure = Failure::kInvalid;
      return false;
    }
    DisplayGeometry selected;
    const auto result = SquarePixelGeometry(
        width, height, numerator, denominator, request.limits, &selected);
    if (result != Failure::kNone) {
      failure = result;
      return false;
    }
    const auto natural = selected;
    if (clips && clips->track_size[0]) {
      const auto status =
          UseTrackGrid(clips->track_size, request.limits, &selected);
      if (status != Failure::kNone) {
        failure = status;
        return false;
      }
    }
    if (transform) {
      TransformedSize output;
      const auto status = GetTransformedSize(
          *transform, selected.square_width, selected.square_height,
          request.limits, &output, clips->track_size);
      if (status != Failure::kNone) {
        failure = status;
        return false;
      }
    }
    std::lock_guard lock(geometry_mutex);
    if (geometry.coded_width) {
      if (geometry != selected) failure = Failure::kInvalid;
      return geometry == selected;
    }
    // Keep alpha at coded resolution. The final renderer interpolates in
    // premultiplied space and applies the display extent and aspect ratio.
    const std::string format = keep_alpha ? "RGBA" : "RGB";
    const auto description =
        "video/x-raw,format=" + format + ",pixel-aspect-ratio=1/1,width=" +
        std::to_string(keep_alpha ? selected.coded_width
                                  : selected.square_width) +
        ",height=" +
        std::to_string(keep_alpha ? selected.coded_height
                                  : selected.square_height);
    auto* target = api.gst_caps_from_string_fn(description.c_str());
    if (!target) {
      failure = Failure::kCapacity;
      return false;
    }
    api.g_object_set_fn(square_caps, "caps", target, nullptr);
    api.Mini(target);
    track_resized = selected != natural;
    geometry = selected;
    return true;
  }
  static void Need(GstAppSrc* src, guint requested, gpointer opaque) noexcept {
    auto& self = *static_cast<Pipeline*>(opaque);
    try {
      std::lock_guard lock(self.source_mutex);
      const auto size = std::min<size_t>({self.source.size() - self.offset,
                                          requested == static_cast<guint>(-1)
                                              ? size_t{65536}
                                              : size_t{requested},
                                          size_t{65536}});
      if (!size) {
        self.api.gst_app_src_end_of_stream_fn(src);
        return;
      }
      auto* buffer =
          self.api.gst_buffer_new_allocate_fn(nullptr, size, nullptr);
      if (!buffer) {
        self.failure = Failure::kCapacity;
        return;
      }
      if (self.api.gst_buffer_fill_fn(
              buffer, 0, self.source.data() + self.offset, size) != size) {
        self.api.Mini(buffer);
        self.failure = Failure::kInvalid;
        return;
      }
      GST_BUFFER_OFFSET(buffer) = self.offset;
      self.offset += size;
      GST_BUFFER_OFFSET_END(buffer) = self.offset;
      const auto pushed = self.api.gst_app_src_push_buffer_fn(src, buffer);
      if (pushed != GST_FLOW_OK && pushed != GST_FLOW_FLUSHING)
        self.failure = Failure::kInvalid;
    } catch (...) {
      self.failure = Failure::kCapacity;
    }
  }
  static gboolean Seek(GstAppSrc*, guint64 offset, gpointer opaque) noexcept {
    auto& self = *static_cast<Pipeline*>(opaque);
    std::lock_guard lock(self.source_mutex);
    if (offset > self.source.size()) return false;
    self.offset = offset;
    return true;
  }
  static void Pad(GstElement*, GstPad* pad, gpointer opaque) noexcept {
    auto& self = *static_cast<Pipeline*>(opaque);
    try {
      self.Link(pad);
    } catch (...) {
      self.failure = Failure::kCapacity;
    }
  }
  static void PadsReady(GstElement*, gpointer opaque) noexcept {
    auto& self = *static_cast<Pipeline*>(opaque);
    if (!self.video && self.failure == Failure::kNone)
      self.failure = Failure::kInvalid;
  }
  void Link(GstPad* pad) {
    auto* caps = api.gst_pad_get_current_caps_fn(pad);
    if (!caps) {
      failure = Failure::kInvalid;
      return;
    }
    ScopeExit release([&] { api.Mini(caps); });
    const auto* shape = api.gst_caps_get_structure_fn(caps, 0);
    const char* mime = api.gst_structure_get_name_fn(shape);
    if (!mime || !std::string_view(mime).starts_with("video/")) return;
    if (ebml_video.number) {
      // matroskademux emits .../TrackNumber:TrackUID on stream-start.
      // Neither pad order nor a SELECT flag identifies the chosen track
      // when several entries carry the default flag.
      auto* start =
          api.gst_pad_get_sticky_event_fn(pad, GST_EVENT_STREAM_START, 0);
      if (!start) return;
      ScopeExit release_start([&] { api.Mini(start); });
      const char* stream = nullptr;
      api.gst_event_parse_stream_start_fn(start, &stream);
      const std::string_view name = stream ? stream : "";
      const auto slash = name.rfind('/');
      if (slash == name.npos ||
          EbmlVideo::Parse(name.substr(slash + 1)) != ebml_video)
        return;
    }
    if (has_alternates) {
      // qtdemux marks disabled tracks in the stream-start sticky event
      // before exposing the pad. Pad order need not match the default track.
      auto* start =
          api.gst_pad_get_sticky_event_fn(pad, GST_EVENT_STREAM_START, 0);
      if (!start) {
        failure = Failure::kInvalid;
        return;
      }
      GstStreamFlags flags = GST_STREAM_FLAG_NONE;
      api.gst_event_parse_stream_flags_fn(start, &flags);
      api.Mini(start);
      if (flags & GST_STREAM_FLAG_UNSELECT) return;
    }
    if (video) {
      failure = Failure::kInvalid;
      return;
    }
    video = true;
    int w = 0, h = 0;
    if (!api.gst_structure_get_int_fn(shape, "width", &w) ||
        !api.gst_structure_get_int_fn(shape, "height", &h) || w <= 0 ||
        h <= 0) {
      failure = Failure::kInvalid;
      return;
    }
    if (static_cast<uint32_t>(w) > request.limits.max_edge ||
        static_cast<uint32_t>(h) > request.limits.max_edge ||
        uint64_t(w) * h > request.limits.max_frame_pixels) {
      failure = Failure::kCapacity;
      return;
    }
    if (packets_only) {
      auto* sink = api.gst_element_get_static_pad_fn(convert, "sink");
      if (!sink || api.gst_pad_link_fn(pad, sink) != GST_PAD_LINK_OK)
        failure = Failure::kInvalid;
      if (sink) api.gst_object_unref_fn(sink);
      return;
    }
    const std::string_view type(mime);
    GstVideoInfo raw_info{};
    const bool raw_argb =
        type == "video/x-raw" &&
        api.gst_video_info_from_caps_fn(&raw_info, caps) &&
        GST_VIDEO_INFO_FORMAT(&raw_info) == GST_VIDEO_FORMAT_ARGB;
    struct Codec {
      std::string_view media_type;
      const char* decoder;
      const char* parser;
    };
    static constexpr Codec codecs[] = {
        {"video/x-h264", "openh264dec", "h264parse"},
        {"video/x-h265", "libde265dec", "h265parse"},
        {"video/x-vp8", "vp8dec", nullptr},
        {"video/x-vp9", "vp9dec", nullptr},
        {"video/x-av1", "av1dec", "av1parse"},
        {"video/x-raw", "identity", nullptr},
    };
    const auto* codec = std::ranges::find(codecs, type, &Codec::media_type);
    if (codec == std::end(codecs) || (type == "video/x-raw" && !raw_argb)) {
      failure = Failure::kDependency;
      return;
    }
    auto* decode = api.gst_element_factory_make_fn(codec->decoder, nullptr);
    auto* parser = codec->parser
                       ? api.gst_element_factory_make_fn(codec->parser, nullptr)
                       : nullptr;
    if (!decode || (codec->parser && !parser)) {
      if (decode) api.gst_object_unref_fn(decode);
      if (parser) api.gst_object_unref_fn(parser);
      failure = Failure::kDependency;
      return;
    }
    if (type == "video/x-vp8" || type == "video/x-vp9")
      api.g_object_set_fn(decode, "threads", guint{1}, nullptr);
    if (type == "video/x-h265")
      api.g_object_set_fn(decode, "max-threads", gint{1}, nullptr);
    auto* raw = api.gst_element_get_static_pad_fn(decode, "src");
    const auto probe =
        raw ? api.gst_pad_add_probe_fn(raw, GST_PAD_PROBE_TYPE_EVENT_DOWNSTREAM,
                                       RawCaps, this, nullptr)
            : 0;
    if (raw) api.gst_object_unref_fn(raw);
    if (!probe) {
      api.gst_object_unref_fn(decode);
      if (parser) api.gst_object_unref_fn(parser);
      failure = Failure::kInvalid;
      return;
    }
    if (!api.gst_bin_add_fn(reinterpret_cast<GstBin*>(pipeline), decode) ||
        (parser &&
         !api.gst_bin_add_fn(reinterpret_cast<GstBin*>(pipeline), parser)) ||
        !api.gst_element_link_fn(decode, convert) ||
        (parser && !api.gst_element_link_fn(parser, decode))) {
      failure = Failure::kInvalid;
      return;
    }
    auto* sink =
        api.gst_element_get_static_pad_fn(parser ? parser : decode, "sink");
    if (!sink) {
      failure = Failure::kInvalid;
      return;
    }
    const auto linked = api.gst_pad_link_fn(pad, sink);
    api.gst_object_unref_fn(sink);
    if (linked == GST_PAD_LINK_NOFORMAT) {
      failure = Failure::kDependency;
      return;
    }
    if (linked != GST_PAD_LINK_OK ||
        !api.gst_element_sync_state_with_parent_fn(decode) ||
        (parser && !api.gst_element_sync_state_with_parent_fn(parser)))
      failure = Failure::kInvalid;
  }
};
using LayerObserver = std::function<Failure(GstSample*, const DisplayGeometry&,
                                            LayerFrameTime, uint64_t)>;
// A duration query can return only the prefix demuxed so far. For a finished
// WebM without Info.Duration, scan the compressed video timestamps through
// EOS first. Keep only the last presentation interval, even for reordered
// packets. Never infer a missing final interval from a frame rate.
struct PacketTimeline {
  uint64_t last_pts = 0, end = 0, max_end = 0;
  Failure Add(uint64_t pts, uint64_t duration, uint64_t limit) {
    if (pts >= limit || duration > limit - pts) return Failure::kCapacity;
    if (pts >= last_pts) {
      last_pts = pts;
      end = pts + duration;
    }
    max_end = std::max(max_end, pts + duration);
    return Failure::kNone;
  }
};
Failure DecodeTrack(Runtime& api, const Request& request,
                    const std::string& source,
                    const MovieDisplay::SelectedTrack* track,
                    FileVideoPixels* output, const LayerObserver& observe = {},
                    bool keep_alpha = false,
                    PacketTimeline* timeline = nullptr,
                    EbmlVideo ebml_video = {}) {
  const bool packets_only = timeline && !timeline->end;
  const auto* matrices = track ? &track->matrices : nullptr;
  const auto direction = matrices ? matrices->Direction() : std::nullopt;
  const bool clipped = track && track->clips.Any();
  const bool complex = clipped && track->clips.Complex();
  const bool fractional = track && FractionalTrack(track->clips.track_size);
  const bool transformed = matrices && (!direction || clipped || fractional);
  const bool projective =
      matrices && (!IsAffine(matrices->movie) || !IsAffine(matrices->track));
  auto* pipeline = api.gst_pipeline_new_fn(nullptr);
  if (!pipeline) return Failure::kCapacity;
  ScopeExit destroy([&] {
    api.gst_element_set_state_fn(pipeline, GST_STATE_NULL);
    api.gst_object_unref_fn(pipeline);
  });
  std::vector<const char*> names{"appsrc", track ? "qtdemux" : "matroskademux"};
  if (!packets_only)
    names.insert(names.end(),
                 {"videoconvert", "videoscale", "capsfilter", "videoflip",
                  (observe || transformed) ? "identity" : "pngenc"});
  names.push_back("appsink");
  std::vector<GstElement*> elements;
  for (const char* name : names) {
    auto* node = api.gst_element_factory_make_fn(name, nullptr);
    if (!node) return Failure::kDependency;
    if (!api.gst_bin_add_fn(reinterpret_cast<GstBin*>(pipeline), node)) {
      api.gst_object_unref_fn(node);
      return Failure::kInvalid;
    }
    elements.push_back(node);
  }
  Pipeline state{api, request, source};
  state.packets_only = packets_only;
  state.keep_alpha = keep_alpha;
  state.has_alternates = track && track->has_alternates;
  state.ebml_video = ebml_video;
  state.clips = track ? &track->clips : nullptr;
  if (track && track->clips.track_size[0])
    api.g_object_set_fn(elements[3], "add-borders", FALSE, nullptr);
  state.pipeline = pipeline;
  state.convert = elements[2];
  if (!packets_only) state.square_caps = elements[4];
  state.transform = transformed ? &*matrices : nullptr;
  PngEncoder encoder(api);
  GstAppSrcCallbacks callbacks{};
  callbacks.need_data = Pipeline::Need;
  callbacks.seek_data = Pipeline::Seek;
  api.gst_app_src_set_callbacks_fn(reinterpret_cast<GstAppSrc*>(elements[0]),
                                   &callbacks, &state, nullptr);
  api.g_object_set_fn(
      elements[0], "stream-type", GST_APP_STREAM_TYPE_RANDOM_ACCESS, "format",
      GST_FORMAT_BYTES, "size", static_cast<gint64>(source.size()), "block",
      TRUE, "max-bytes", static_cast<guint64>(131072), nullptr);
  auto* sink = reinterpret_cast<GstAppSink*>(elements.back());
  api.g_object_set_fn(elements.back(), "sync", FALSE, "max-buffers", guint{1},
                      "drop", FALSE, "wait-on-eos", FALSE, nullptr);
  if (!packets_only) {
    constexpr std::array<GstVideoOrientationMethod, 8> directions = {
        GST_VIDEO_ORIENTATION_IDENTITY, GST_VIDEO_ORIENTATION_90R,
        GST_VIDEO_ORIENTATION_180,      GST_VIDEO_ORIENTATION_90L,
        GST_VIDEO_ORIENTATION_HORIZ,    GST_VIDEO_ORIENTATION_VERT,
        GST_VIDEO_ORIENTATION_UL_LR,    GST_VIDEO_ORIENTATION_UR_LL};
    api.g_object_set_fn(
        elements[5], "video-direction",
        (observe || transformed) ? GST_VIDEO_ORIENTATION_IDENTITY
        : direction              ? directions[static_cast<size_t>(*direction)]
                                 : GST_VIDEO_ORIENTATION_AUTO,
        nullptr);
    auto* caps = api.gst_caps_from_string_fn(
        keep_alpha ? "video/x-raw,format=RGBA" : "video/x-raw,format=RGB");
    if (!caps) return Failure::kCapacity;
    api.g_object_set_fn(elements[4], "caps", caps, nullptr);
    api.Mini(caps);
  }
  api.g_signal_connect_data_fn(elements[1], "pad-added",
                               reinterpret_cast<GCallback>(Pipeline::Pad),
                               &state, nullptr, GConnectFlags(0));
  if (ebml_video.number)
    api.g_signal_connect_data_fn(
        elements[1], "no-more-pads",
        reinterpret_cast<GCallback>(Pipeline::PadsReady), &state, nullptr,
        GConnectFlags(0));
  if (!api.gst_element_link_fn(elements[0], elements[1]))
    return Failure::kInvalid;
  for (size_t i = 2; i + 1 < elements.size(); ++i)
    if (!api.gst_element_link_fn(elements[i], elements[i + 1]))
      return Failure::kInvalid;
  auto* bus = api.gst_element_get_bus_fn(pipeline);
  if (!bus) return Failure::kInvalid;
  ScopeExit release_bus([&] { api.gst_object_unref_fn(bus); });
  // Teardown must happen while callback state is alive.
  ScopeExit stop(
      [&] { api.gst_element_set_state_fn(pipeline, GST_STATE_NULL); });
  if (api.gst_element_set_state_fn(pipeline, GST_STATE_PLAYING) ==
      GST_STATE_CHANGE_FAILURE)
    return state.failure == Failure::kNone ? Failure::kInvalid
                                           : state.failure.load();
  uint64_t previous = 0, count = 0, output_bytes = 0;
  FileVideoFrame last;
  for (;;) {
    if (state.failure != Failure::kNone) return state.failure.load();
    auto* sample = api.gst_app_sink_try_pull_sample_fn(sink, 100000000);
    if (!sample) {
      auto* message =
          api.gst_bus_timed_pop_filtered_fn(bus, 0, GST_MESSAGE_ERROR);
      if (message) {
        api.Mini(message);
        return state.failure == Failure::kNone ? Failure::kInvalid
                                               : state.failure.load();
      }
      if (api.gst_app_sink_is_eos_fn(sink)) break;
      continue;
    }
    ScopeExit release_sample([&] { api.Mini(sample); });
    auto* buffer = api.gst_sample_get_buffer_fn(sample);
    if (!buffer) return Failure::kInvalid;
    const auto* segment = api.gst_sample_get_segment_fn(sample);
    const auto timestamp =
        segment ? api.gst_segment_to_stream_time_fn(segment, GST_FORMAT_TIME,
                                                    GST_BUFFER_PTS(buffer))
                : GST_CLOCK_TIME_NONE;
    if (timestamp == GST_CLOCK_TIME_NONE ||
        (!packets_only && count && timestamp <= previous))
      return Failure::kInvalid;
    previous = timestamp;
    if (!packets_only && !count) {
      if (timeline) {
        output->duration_ns = timeline->end;
      } else if (track && track->duration_ns) {
        output->duration_ns = *track->duration_ns;
      } else {
        gint64 duration = 0;
        if (!api.gst_element_query_duration_fn(pipeline, GST_FORMAT_TIME,
                                               &duration) ||
            duration <= 0)
          return Failure::kInvalid;
        output->duration_ns = duration;
      }
      if (output->duration_ns > request.limits.max_duration_ns)
        return Failure::kCapacity;
    }
    if (!packets_only && timestamp >= output->duration_ns)
      return Failure::kInvalid;
    uint64_t frame_duration = 0;
    const auto reported_duration = GST_BUFFER_DURATION(buffer);
    if (reported_duration != GST_CLOCK_TIME_NONE && reported_duration) {
      const auto pts = GST_BUFFER_PTS(buffer);
      if (reported_duration >= GST_CLOCK_TIME_NONE - pts)
        return Failure::kInvalid;
      const auto end = api.gst_segment_to_stream_time_fn(
          segment, GST_FORMAT_TIME, pts + reported_duration);
      if (end != GST_CLOCK_TIME_NONE) {
        if (end <= timestamp || (!packets_only && end > output->duration_ns))
          return Failure::kInvalid;
        frame_duration = end - timestamp;
      }
    }
    if (packets_only) {
      if (++count > request.limits.max_scanned_frames)
        return Failure::kCapacity;
      const auto status = timeline->Add(timestamp, frame_duration,
                                        request.limits.max_duration_ns);
      if (status != Failure::kNone) return status;
      continue;
    }
    const auto geometry = state.Geometry();
    if (!geometry.coded_width) return Failure::kInvalid;
    if (observe) {
      if (++count > request.limits.max_scanned_frames)
        return Failure::kCapacity;
      const auto status = observe(sample, geometry, {timestamp, frame_duration},
                                  output->duration_ns);
      if (status != Failure::kNone) return status;
      continue;
    }
    TransformedSize display_size;
    if (transformed) {
      const auto status = GetTransformedSize(
          *matrices, geometry.square_width, geometry.square_height,
          request.limits, &display_size, track->clips.track_size);
      if (status != Failure::kNone) return status;
    }
    const uint64_t work_pixels =
        std::max({uint64_t(geometry.coded_width) * geometry.coded_height,
                  uint64_t(geometry.square_width) * geometry.square_height,
                  uint64_t(display_size.width) * display_size.height});
    if (++count > request.limits.max_scanned_frames ||
        work_pixels > request.limits.max_decoded_pixels / count)
      return Failure::kCapacity;
    last = {{}, timestamp, count - 1, frame_duration};
    if (transformed) {
      const auto status =
          TransformSample(api, sample, *matrices, track->clips, geometry,
                          request.limits, &encoder, &last.png);
      if (status != Failure::kNone) return status;
    } else {
      const auto size = api.gst_buffer_get_size_fn(buffer);
      if (!size || size > request.limits.max_output_bytes)
        return Failure::kCapacity;
      last.png.resize(size);
      if (api.gst_buffer_extract_fn(buffer, 0, last.png.data(), size) != size)
        return Failure::kInvalid;
    }
    const auto size = last.png.size();
    vision::MediaHeader header;
    if (!vision::ReadMediaHeader(
            {reinterpret_cast<const uint8_t*>(last.png.data()), size},
            &header) ||
        header.format != vision::MediaFormat::kPng ||
        (transformed ? (header.width != display_size.width ||
                        header.height != display_size.height)
                     : !((header.width == geometry.square_width &&
                          header.height == geometry.square_height) ||
                         (header.width == geometry.square_height &&
                          header.height == geometry.square_width))))
      return Failure::kInvalid;
    if (count == 1) {
      output->width = header.width;
      output->height = header.height;
    } else if (output->width != header.width ||
               output->height != header.height) {
      return Failure::kInvalid;
    }
    const auto selected = output->frames.size();
    if (!selected || (selected + 1 < request.limits.sample_frames &&
                      timestamp >= output->duration_ns * selected /
                                       (request.limits.sample_frames - 1))) {
      if (size > request.limits.max_output_bytes - output_bytes)
        return Failure::kCapacity;
      output_bytes += size;
      output->frames.push_back(last);
    }
  }
  if (state.failure != Failure::kNone) return state.failure.load();
  if (packets_only)
    return count >= 2 && timeline->end > timeline->last_pts &&
                   timeline->end == timeline->max_end
               ? Failure::kNone
               : Failure::kInvalid;
  if (observe) return count ? Failure::kNone : Failure::kInvalid;
  if (count < 2 || last.png.empty()) return Failure::kInvalid;
  if (timeline && (last.timestamp_ns != timeline->last_pts ||
                   last.duration_ns != timeline->end - timeline->last_pts))
    return Failure::kInvalid;
  if (output->frames.back().source_index != last.source_index) {
    if (last.png.size() > request.limits.max_output_bytes - output_bytes)
      return Failure::kCapacity;
    output->frames.push_back(std::move(last));
  }
  output->scanned_frames = count;
  auto frames = Array();
  for (const auto& frame : output->frames)
    frames.array.push_back(
        Object({{"sha256", String(Digest(frame.png))},
                {"timestamp_ns", Number(frame.timestamp_ns)},
                {"duration_ns", Number(frame.duration_ns)},
                {"source_index", Number(frame.source_index)}}));
  const auto geometry = state.Geometry();
  output->conversion = Object(
      {{"format", String("q4t.cpu_video_png.v3")},
       {"source_sha256", String(Digest(source))},
       {"source_bytes", Number(source.size())},
       {"sampling", String("uniform-presentation-time-with-endpoints")},
       {"width", Number(output->width)},
       {"height", Number(output->height)},
       {"duration_ns", Number(output->duration_ns)},
       {"scanned_frames", Number(output->scanned_frames)},
       {"display_geometry",
        Object({{"policy", String("source-orientation-square-pixels")},
                {"coded_width", Number(geometry.coded_width)},
                {"coded_height", Number(geometry.coded_height)},
                {"pixel_aspect_num", Number(geometry.pixel_aspect_num)},
                {"pixel_aspect_den", Number(geometry.pixel_aspect_den)}})},
       {"modules", api.modules},
       {"frames", std::move(frames)}});
  if (timeline)
    Set(&output->conversion, "duration_source", String("video_packet_end"));
  if (ebml_video.number)
    Set(&output->conversion, "matroska_video", String(ebml_video.Identity()));
  const bool grid = fractional || (!clipped && state.track_resized);
  if (transformed || grid) {
    Set(&output->conversion, "format",
        String(grid         ? "q4t.cpu_video_png.v8"
               : complex    ? "q4t.cpu_video_png.v7"
               : clipped    ? "q4t.cpu_video_png.v6"
               : projective ? "q4t.cpu_video_png.v5"
                            : "q4t.cpu_video_png.v4"));
    auto& display = Field(output->conversion, "display_geometry");
    Set(&display, "policy",
        String(grid      ? "quicktime-fixed-track-grid-bilinear16"
               : complex ? "quicktime-region-clips-black-bilinear16"
               : clipped ? "quicktime-rect-clips-black-bilinear16"
               : projective
                   ? "projective-square-pixels-tight-integer512-bilinear16"
                   : "affine-square-pixels-tight-bilinear16"));
    if (clipped || grid) {
      if (complex || grid) {
        for (const auto& [key, region] :
             {std::pair{"movie_region_sha256", &track->clips.movie_region},
              std::pair{"track_region_sha256", &track->clips.track_region}})
          Set(&display, key, String(*region ? Digest((*region)->Bytes()) : ""));
      }
      auto size = Array();
      for (auto extent : track->clips.track_size)
        size.array.push_back(Number(grid ? extent : extent >> 16));
      Set(&display, grid ? "track_size_fixed16" : "track_size",
          std::move(size));
      for (const auto& [name, clip] :
           {std::pair{"movie_clip", &track->clips.movie},
            std::pair{"track_clip", &track->clips.track}}) {
        auto raw = Array();
        if (*clip)
          for (auto v :
               {(*clip)->top, (*clip)->left, (*clip)->bottom, (*clip)->right})
            raw.array.push_back(Number(v));
        Set(&display, name, std::move(raw));
      }
    }
    for (const auto& [name, matrix] :
         {std::pair{"movie_matrix", &matrices->movie},
          std::pair{"track_matrix", &matrices->track}}) {
      auto raw = Array();
      for (int32_t value : *matrix) raw.array.push_back(Number(value));
      Set(&display, name, std::move(raw));
    }
  }
  return Failure::kNone;
}
Failure DecodeMovie(Runtime& api, const Request& request,
                    const std::string& source, MovieDisplay& reader,
                    const MovieDisplay::Presentation& presentation,
                    FileVideoPixels* output) {
  const auto& limits = request.limits;
  const auto layers = reader.PlaybackLayers(presentation);
  if (layers.size() > limits.max_scanned_frames / 2) return Failure::kCapacity;
  std::vector<GraphicsTransfer> transfers;
  bool graphics = false;
  for (const auto& layer : layers) {
    const auto transfer = reader.Transfer(layer);
    if (!transfer.Supported()) return Failure::kInvalid;
    transfers.push_back(transfer);
    graphics = graphics || transfer.mode != GraphicsTransfer::kCopy;
  }
  std::string bytes = source;
  for (const auto& layer : presentation.enabled)
    bytes[size_t(layer.header.data() - source.data()) + 3] &= ~1;
  std::vector<LayerTimeline> timelines(layers.size());
  std::vector<DisplayGeometry> shapes(layers.size());
  std::vector<MovieDisplay::SelectedTrack> tracks;
  MovieCanvas canvas;
  auto records = Array();
  uint64_t pixels_left = limits.max_decoded_pixels;
  size_t frames_left = limits.max_scanned_frames;
  const auto scan = [&](size_t i, const LayerObserver& observe) {
    const auto flags = size_t(layers[i].header.data() - source.data()) + 3;
    bytes[flags] |= 1;
    FileVideoPixels scanned;
    const auto result = DecodeTrack(api, request, bytes, &tracks[i], &scanned,
                                    observe, transfers[i].UsesAlpha());
    bytes[flags] &= ~1;
    return result;
  };
  const auto charge = [&](const DisplayGeometry& geometry) {
    const auto count =
        std::max(uint64_t(geometry.coded_width) * geometry.coded_height,
                 uint64_t(geometry.square_width) * geometry.square_height);
    if (!frames_left || count > pixels_left) return false;
    --frames_left;
    pixels_left -= count;
    return true;
  };
  for (size_t i = 0; i < layers.size(); ++i) {
    tracks.push_back(reader.DescribeLayer(presentation, layers[i]));
    auto& timeline = timelines[i];
    auto status = scan(i, [&](GstSample*, const DisplayGeometry& geometry,
                              LayerFrameTime time, uint64_t duration) {
      if (!charge(geometry)) return Failure::kCapacity;
      if (timeline.frames.empty()) {
        timeline.duration = duration;
        shapes[i] = geometry;
      } else if (shapes[i] != geometry || timeline.duration != duration) {
        return Failure::kInvalid;
      }
      timeline.frames.push_back(time);
      return Failure::kNone;
    });
    if (status != Failure::kNone) return status;
    const auto& shape = shapes[i];
    const auto& track = tracks[i];
    ProjectiveGeometry projected;
    status = MakeProjectiveGeometry(track.matrices, shape.square_width,
                                    shape.square_height, limits, &projected,
                                    track.clips.track_size);
    if (status != Failure::kNone) return status;
    status = canvas.Include(projected, limits);
    if (status != Failure::kNone) return status;
    records.array.push_back(Object({
        {"source",
         LayerSource(layers[i], track, graphics ? &transfers[i] : nullptr)},
        {"coded_width", Number(shape.coded_width)},
        {"coded_height", Number(shape.coded_height)},
        {"pixel_aspect_num", Number(shape.pixel_aspect_num)},
        {"pixel_aspect_den", Number(shape.pixel_aspect_den)},
        {"duration_ns", Number(timeline.duration)},
        {"scanned_frames", Number(timeline.frames.size())},
    }));
  }
  MovieSchedule schedule;
  auto status = ScheduleMovie(timelines, limits, &schedule);
  if (status != Failure::kNone) return status;
  for (size_t i = 0; i < layers.size(); ++i) {
    auto sampled = Array();
    for (const auto& frame : schedule.samples) {
      const auto active = frame.layer_frames[i];
      if (active) {
        const auto& track = timelines[i];
        sampled.array.push_back(
            Array({Number(*active), Number(track.frames[*active].start),
                   Number(track.End(*active))}));
      } else {
        sampled.array.emplace_back();
      }
    }
    Set(&records.array[i], "samples", std::move(sampled));
  }
  const uint64_t area = uint64_t(canvas.width) * canvas.height;
  // Charge each allocated canvas and every actual layer paint. Holding only
  // the selected canvases keeps storage independent of the movie's length.
  if (area > pixels_left / schedule.samples.size()) return Failure::kCapacity;
  pixels_left -= area * schedule.samples.size();
  std::vector<std::vector<uint8_t>> images;
  for (size_t j = 0; j < schedule.samples.size(); ++j)
    images.emplace_back(size_t(area) * 3, 0);
  for (size_t i = 0; i < layers.size(); ++i) {
    const bool alpha = transfers[i].UsesAlpha();
    const auto width = alpha ? shapes[i].coded_width : shapes[i].square_width;
    const auto height =
        alpha ? shapes[i].coded_height : shapes[i].square_height;
    // LayerSource was bound above. A missing tkhd size uses the natural
    // display grid, including its pixel aspect ratio, for alpha sampling.
    auto paint_clips = tracks[i].clips;
    if (alpha && !paint_clips.track_size[0])
      paint_clips.track_size = {shapes[i].square_width << 16,
                                shapes[i].square_height << 16};
    size_t index = 0;
    status = scan(i, [&](GstSample* sample, const DisplayGeometry& shape,
                         LayerFrameTime time, uint64_t duration) {
      if (!charge(shape)) return Failure::kCapacity;
      const auto& timeline = timelines[i];
      if (shape != shapes[i] || index >= timeline.frames.size() ||
          duration != timeline.duration ||
          time.start != timeline.frames[index].start ||
          time.duration != timeline.frames[index].duration)
        return Failure::kInvalid;
      for (size_t j = 0; j < schedule.samples.size(); ++j) {
        if (schedule.samples[j].layer_frames[i] != index) continue;
        if (area > pixels_left) return Failure::kCapacity;
        pixels_left -= area;
        const auto paint = WithPixelSample(
            api, sample, width, height, alpha, [&](auto view, size_t stride) {
              ProjectiveGeometry geometry;
              return RenderProjectiveRgb(
                  tracks[i].matrices, width, height, view, stride, limits,
                  &geometry, &images[j], paint_clips, &canvas, transfers[i]);
            });
        if (paint != Failure::kNone) return paint;
      }
      ++index;
      return Failure::kNone;
    });
    if (status != Failure::kNone) return status;
    if (index != timelines[i].frames.size()) return Failure::kInvalid;
  }
  PngEncoder encoder(api);
  uint64_t remaining = limits.max_output_bytes;
  auto frames = Array();
  for (size_t j = 0; j < images.size(); ++j) {
    const auto& sample = schedule.samples[j];
    FileVideoFrame frame{{}, sample.start, sample.index, sample.duration};
    status = encoder.Encode(canvas.width, canvas.height, images[j], remaining,
                            &frame.png);
    if (status != Failure::kNone) return status;
    remaining -= frame.png.size();
    frames.array.push_back(Object({
        {"sha256", String(Digest(frame.png))},
        {"timestamp_ns", Number(frame.timestamp_ns)},
        {"duration_ns", Number(frame.duration_ns)},
        {"source_index", Number(frame.source_index)},
    }));
    output->frames.push_back(std::move(frame));
  }
  output->width = canvas.width;
  output->height = canvas.height;
  output->duration_ns = schedule.duration;
  output->scanned_frames = schedule.presentation_frames;
  output->conversion = Object({
      {"format",
       String(graphics ? kVideoGraphicsFormat : "q4t.cpu_video_png.v9")},
      {"source_sha256", String(Digest(source))},
      {"source_bytes", Number(source.size())},
      {"sampling", String("uniform-presentation-time-with-endpoints")},
      {"width", Number(canvas.width)},
      {"height", Number(canvas.height)},
      {"duration_ns", Number(schedule.duration)},
      {"scanned_frames", Number(schedule.presentation_frames)},
      {"display_geometry",
       Object({
           {"policy",
            String(graphics ? "quicktime-active-layers-transfer-bilinear16"
                            : "quicktime-active-layers-copy-bilinear16")},
           {"layers", std::move(records)},
           {"decoded_pixels", Number(limits.max_decoded_pixels - pixels_left)},
           {"decoded_frames", Number(limits.max_scanned_frames - frames_left)},
       })},
      {"modules", api.modules},
      {"frames", std::move(frames)},
  });
  return Failure::kNone;
}

Failure Decode(Runtime& api, const Request& request, const std::string& source,
               FileVideoPixels* output) {
  MovieDisplay reader;
  const auto presentation = reader.ReadPresentation(source);
  if (presentation &&
      (presentation->enabled.size() > 1 ||
       !reader.Transfer(presentation->enabled.front()).CopiesRgb()))
    return DecodeMovie(api, request, source, reader, *presentation, output);
  if (!presentation) {
    EbmlVideo ebml_video;
    const auto timing = InspectEbml(source, &ebml_video);
    if (timing == EbmlTiming::kInvalid) return Failure::kInvalid;
    if (timing == EbmlTiming::kDeclared)
      return DecodeTrack(api, request, source, nullptr, output);
    PacketTimeline timeline;
    const auto status = DecodeTrack(api, request, source, nullptr, output, {},
                                    false, &timeline, ebml_video);
    if (status != Failure::kNone) return status;
    return DecodeTrack(api, request, source, nullptr, output, {}, false,
                       &timeline, ebml_video);
  }
  auto track =
      reader.DescribeLayer(*presentation, presentation->enabled.front());
  return DecodeTrack(api, request, source, &track, output);
}

#endif
int Run(int argc, char** argv, bool missing) {
  if (!detail::EnterGrammarWorker(argc, argv)) return 2;
  if (!detail::TightenWorkerLimit(RLIMIT_CPU, 30)) return 2;
  Request request;
  if (!detail::WorkerTransfer(&request, sizeof(request), false) ||
      request.magic != kMagic || !ValidFileVideoLimits(request.limits) ||
      !request.bytes || request.bytes > request.limits.max_source_bytes)
    return 2;
  std::string source(request.bytes, '\0');
  if (!detail::WorkerTransfer(source.data(), source.size(), false)) return 2;
  Ready ready = Ready::kDependency;
  Result result;
  FileVideoPixels pixels;
  int listener = -1;
#ifdef Q4T_HAVE_GSTREAMER_HEADERS
  Runtime api;
  if (!missing && api.Load()) {
    listener = EnterVideoSandbox();
    ready = listener >= 0 ? Ready::kReady : Ready::kSandbox;
  }
#else
  (void)missing;
#endif
  if (!detail::WorkerTransfer(&ready, sizeof(ready), true)) return 3;
  if (ready != Ready::kReady) return 0;
  if (!detail::SendWorkerIoListener(listener)) return 3;
  close(listener);
#ifdef Q4T_HAVE_GSTREAMER_HEADERS
  try {
    result.failure = Decode(api, request, source, &pixels);
  } catch (const std::bad_alloc&) {
    result.failure = Failure::kCapacity;
  } catch (...) {
    result.failure = Failure::kInvalid;
  }
#endif
  const auto metadata = result.failure == Failure::kNone
                            ? OutputJson(pixels.conversion)
                            : std::string{};
  if (metadata.size() > kMaxMetadataBytes) result.failure = Failure::kCapacity;
  if (result.failure == Failure::kNone) {
    result.metadata_bytes = metadata.size();
    result.frames = pixels.frames.size();
    result.width = pixels.width;
    result.height = pixels.height;
    result.duration_ns = pixels.duration_ns;
    result.scanned_frames = pixels.scanned_frames;
  }
  if (!detail::WorkerTransfer(&result, sizeof(result), true)) return 3;
  if (result.failure != Failure::kNone) return 0;
  if (!detail::WorkerTransfer(const_cast<char*>(metadata.data()),
                              metadata.size(), true))
    return 3;
  for (auto& frame : pixels.frames) {
    video_detail::Frame wire{frame.png.size(), frame.timestamp_ns,
                             frame.source_index, frame.duration_ns};
    if (!detail::WorkerTransfer(&wire, sizeof(wire), true) ||
        !detail::WorkerTransfer(frame.png.data(), frame.png.size(), true))
      return 3;
  }
  return 0;
}
}  // namespace
int MaybeRunFileVideoWorker(int argc, char** argv) {
  if (argc < 2) return -1;
  bool missing = false;
#ifdef Q4T_GRAMMAR_PROCESS_TESTS
  missing = !std::strcmp(argv[1], "--file-video-missing-worker");
#endif
  if (std::strcmp(argv[1], "--file-video-worker") && !missing) return -1;
  try {
    return Run(argc, argv, missing);
  } catch (...) {
    return 3;
  }
}
}  // namespace q4t::server
