# Original CPU video fixtures

## Alternative video tracks

`blue-red.webm` contains six blue and six red frames, 96 by 64 at 2 fps.
`default-second.mkv` pairs the existing red to blue H.264 clip with this VP9
stream. `default-second.webm` uses the existing VP8 clip first and has no
declared duration. Both designate the second video as default.
`default-short.mkv` selects the three-second H.264 clip ahead of a
six-second VP9 alternative. These project-owned patterns test video
selection independently of the model. See the [generator](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/docs/evidence/serve-matroska-selection-20261215/inputs.py)
and [variants](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/docs/evidence/serve-matroska-selection-20261215/variants.py).

## Matroska inputs

The five MP4 clips below supply the existing video streams. FFmpeg copies
the compressed packets without encoding new frames. Run from this directory,
with `out` pointing to a fresh directory under the repository's `build/`.

```sh
for stem in h264 hevc-hvc1 av1 transition wide-pixels; do
  ffmpeg -nostdin -v error -i "$stem.mp4" -map 0:v:0 -c:v copy \
    -fflags +bitexact -map_metadata -1 "$out/$stem.mkv"
done
gst-launch-1.0 -q audiotestsrc num-buffers=8 ! audioconvert ! audioresample \
  ! opusenc ! matroskamux ! filesink location="$out/audio-only.mkv"
```

The audio control has generated IDs. Use the committed bytes for exact
replay. The two `streamable-vp*.mkv` files match the VP8 and VP9 originals
in [the packet timing evidence](../../../docs/evidence/serve-webm-timeline-20261214/README.md).
The [MKV replay](../../../docs/evidence/serve-matroska-input-20261214/README.md)
also checks the hash of each clip and constructs the malformed controls.

## Six-colour sources

Six 96 × 64 solid RGB frames, at 2 fps: red, green, blue, yellow, cyan,
magenta. `generate.py --output .q4t-work/<new-directory>` creates the clips
using fixed software GStreamer OpenH264/VP8/VP9 encoders. No GPU is used.
These tiny checked-in files are test inputs, not generated build outputs.
The creation commands, original colors and SHA256 values are in identity.json.

The two additional streamable WebM files reuse the original VP8 and VP9
packets. To reproduce their timelines in a scratch directory, run
`gst-launch-1.0 -q filesrc location=vp9.webm ! matroskademux ! webmmux
streamable=true ! filesink location=streamable-vp9.webm` and repeat for VP8.
The muxer writes variable identifiers and dates. Compare packet hashes and
timestamps when regenerating. Neither fixture declares the Segment duration.

With `--modern`, the same generator encodes the six RGB frames as H.265 in
MP4 (`hvc1`) and QuickTime (`hev1`), and as AV1 in WebM and MP4. The files
exercise the software parsers, decoded colors and presentation timestamps.
`software-codecs-identity.json` records the RGB source hash, encoder commands
and hashes of the checked-in containers. The HEVC Main Intra clip exercises
profile negotiation on installations where the decoder accepts only Main.

OpenH264 prints `cmInitParaError` during encoder flushing on this host while
returning success. This original diagnostic is preserved. Actual native decode
checks all six source frames, four selected frames, color values, and PTS;
the encoder's exit status alone is not accepted as valid video evidence.

These are q4t-created synthetic assets with no third-party image content.
They exercise software decode and do not qualify Jetson hardware video decode.

`generate_nested.py` wraps the existing VP8 bytes in deterministic synthetic
Office alternate-content packages, including a two-level path and two videos.
These are parser boundary fixtures, not claims that a Word editor will render
an arbitrary video altChunk. `nested-identity.json` records exact input bytes.

`generate_business.py` creates the original 12-frame red-to-blue transition
clips at 2 fps for model business checks. The first six source frames are red
and the last six blue. `business-identity.json` records creation commands and
exact bytes; no color labels or expected answers are placed in the clip.

## 显示方向与非方形像素

`generate_geometry.py`生成原创128×64四象限RGB图案（左上红、右上绿、
左下蓝、右下黄），4帧/2fps。软件编码后，测试生成器仅修改MP4轨道
显示矩阵，覆盖90/180/270度及四种反射；`wide-pixels`/`tall-pixels`
覆盖2:1和1:2像素比例，`wide-rotate-90`覆盖比例与旋转组合。
实际媒体身份和生成命令见`geometry-identity.json`。没有GPU/模型访问，
未使用第三方图片或视频；生成器及产物均属项目测试资料。

`tall-pixels.mp4` 的 `tkhd` 声明 64×64，编码栅格为 128×64，像素比为 1:2。
按轨道宽高解码得到 64×64。旧版本曾输出 128×128；随附的
`tall-pixels-v3.json` 和 `tall-pixels-v3.png` 取自 rev550 的原生解码器，
其三帧 PNG 字节相同，用于验证历史快照仍可回读。

## MP4 alternate tracks

`alternate-tracks.mp4` contains the original three-second colour sequence and
the two-second rotated quadrants from this directory. The test toggles only
the enabled flags and compares decoded frames and timing to each original.
Reproduce it with FFmpeg stream copy from the fixture directory.

```sh
ffmpeg -nostdin -v error -i h264.mp4 -i rotate-90.mp4 -map 0:v:0 -map 1:v:0 \
  -c copy -disposition:v:0 default -disposition:v:1 0 -fflags +bitexact alternate-tracks.mp4
```

## QuickTime 矩形裁剪

`rect-clips.mov` 使用 `geometry.mp4` 的原始 H.264 码流。在轨道和影片各放入一个短 QuickDraw 矩形，测试可以独立改变两组坐标。运行 `python3 generate_rect_clips.py --output /tmp/rect-clips.mov` 可用 FFmpeg 流复制重建此夹具。

`alpha-layers.mov` contains two lossless raw ARGB QuickTime tracks. The upper
track uses straight alpha with separate channel weights and a doubled display
width. `verify_alpha.py` generates this fixture and checks four alpha modes
on single, layered and magnified timelines against the original pixel arrays.
FFmpeg is used only to mux the test tracks.
