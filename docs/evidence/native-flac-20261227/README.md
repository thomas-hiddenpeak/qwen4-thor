# Native FLAC speech output on Thor

[Issue #1638](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1638)
replaces the speech encoder plugin in the complete and streaming codec
workers. The input contract is mono 24 kHz signed PCM16. Both workers
retain the sandbox, lifetime, byte and sample budgets. Other compressed
formats keep their existing paths. FLAC input decoding still uses the
audio worker's GStreamer pipeline.

The encoder implements a fixed-block subset of
[RFC 9639](https://www.rfc-editor.org/rfc/rfc9639.html#section-9).
The last frame holds exactly the remaining samples. The STREAMINFO
sample count and MD5 use the streaming unknown values. The terminal
receipt binds the exact sample count, PCM16 and output SHA-256 values
and the digest of the native implementation. Earlier streamed bytes are
provisional. The encoder keeps at most one incomplete block across calls.

## L2 on 2026-12-27

- [Host checks](host.json) passed 26 tests with media headers and five
  affected tests without them. The first build needed an explicit unsigned
  bit width. The initial thread-budget test expected the FLAC plugin to
  fail without threads. The new encoder succeeded. The negative case now
  exercises the threaded MP3 path. Both FLAC workers additionally run under
  a zero-thread budget with plugin access disabled. A duplicate Ninja path
  in the production build was canonicalized. All five strict direct link
  roles passed. No performance acceptance was attempted.
- [Sample checks](samples.json) compare 2,335,012 samples across 15 cases
  using FFmpeg and SoX as independent test decoders. The local FFmpeg build
  supports WAV output, so the checker reads the PCM payload from WAV.
  The two builds produced identical bytes for all 13 boundary cases. These
  include very short blocks, full-scale values, silence, noise, ramps, and
  frame number transitions at 128 and 2048.
- [Business](business.json) covers one model start and three requests on
  the leased device. Ordinary FLAC and SSE returned the same 66,354 bytes
  and decoded to identical 61,440 samples. The stream ended in
  `speech.audio.done` with consistent usage. A subsequent Chat returned 42.
  Readiness, exit, ports, installation fingerprints and lease release were
  checked. These observations do not qualify another model or assess voice
  quality. The device remains on rev796 with its original manager and rev794.

## Reproduce

Build `q4t_speech_encode_tests` from `cmake/NativeTtsTests.cmake` with
C++23 and Threads. Configure a second build with
`CMAKE_DISABLE_FIND_PACKAGE_PkgConfig=ON`. The `full.tests` and
`isolated.tests` arrays of `host.json` are newline-delimited input names
for `--required-list`. Use distinct `Q4T_TEST_OUTPUT_DIR` directories
beneath `.q4t-work`. Run `python3 -IB tests/speech_flac_oracle.py FULL ISOLATED`
and compare the records. Run `python3 -IB docs/evidence/native-flac-20261227/verify.py`
for the offline receipts.

For the device probe hold the project GPU lease around the full driver.
Use an isolated loopback server with the pinned CustomVoice model,
MTP, one sequence, 8192 context, 2048 prefill, 160 TTS frames, 2048 MiB
workspace and 16 MiB output. Use `speech(3)` from
`tools/native_tts/http_acceptance.py`, repeat with `stream_format=sse`,
decode both and compare. Check its greedy `core` prompt and readiness,
stop the owned process and confirm cleanup. Do not modify registered assets.
