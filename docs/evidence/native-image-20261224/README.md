# Native still image decoding for #1543

The source engine now decodes PNG, sequential and progressive JPEG and
single-frame GIF in project C++. The same decoder supplies RGB to inference
and RGBA to previews. It uses one heap allowance per frame for output and
workspaces, with fixed tables on the stack. The normal limit is 256 MiB.
Quota refusal, invalid input and real allocation failure remain distinct.
PNG shares raw DEFLATE with ZIP and CRC with the image header parser. The old vendored
decoder has been removed. Format references include
[PNG](https://www.w3.org/TR/png-3/),
[GIF89a](https://www.w3.org/Graphics/GIF/spec-gif89a.txt) and
[JPEG T.81](https://www.w3.org/Graphics/JPEG/itu-t81.pdf).

## L2 results

* [Build and CPU checks](checks.json) identify the old decoder from
  `897d0b88a`, the final programs and the comparison. The production archive
  and a separate pre-change executable decoded 169 PNG, 253 JPEG and 88 GIF
  inputs. All 1,020 RGB and RGBA byte hashes agree. Each format digest covers
  the sorted JSON object mapping case names to SHA-256 values. The set used
  the repository image fixtures and synthetic cases including small and odd
  sizes, PNG filters, legal depths, palette transparency and Adam7, GIF local
  palettes, offsets and interlace, grayscale, RGB, chroma subsampling, CMYK,
  progressive scans and JPEG restart markers. The original preview's blue-first
  background outside an offset GIF frame is preserved. Model pixels use RGB.
  [Permanent regressions](../../../tests/vision_raster_test.cpp) include
  pinned pixels, exact and one-byte-short budgets and malformed inputs.
* 95 host cases and three separate progress tests passed. Both sanitizer
  rounds covered 134 calls, 30 quota failures and 80 cancellation points
  each. All 36 processor geometry cases passed. Allocation injection covered
  22 persistent response cases, 41 failed C++ allocations, 15 failed C
  allocations and eight successes. The clean CMake host memory target links
  only platform runtimes. Four image and paired-frame tensor comparisons with
  the pinned reference were exact. A separate document JPEG differed from
  Pillow by one in 1,059 of 1,179,648 channels. Processing the decoded RGB via
  lossless PNG reproduced the JPEG tensors exactly.
* [The initial isolated Thor run](initial-business.json) used a single media slot, an empty
  executable search path and the [exclusive GPU lease](initial-lease.json).
  Document counts, streamed chart and ordered motion, GIF and progressive
  JPEG colors matched. A bad PNG CRC returned HTTP 400. Chat returned 42
  on the same generation. Media uses ordinary startup admission with all
  three checkpoints, as the allocation reservation plan excludes media.
  The service drained, CUDA charges reached zero, the port closed and
  all roles exited. Run `python3 -IB docs/evidence/native-image-20261224/verify.py`
  to check the saved observations offline.

## Review findings and final engine

The first revision failed 49 of 64 additional PNG checks. The final code
locates Adler-32 at the end of DEFLATE even across chunks with
[unused trailing bytes](https://www.w3.org/TR/png-3/#11IDAT). It masks the
[transparent color](https://www.w3.org/TR/png-3/#11tRNS) to sample depth and
accepts an empty indexed alpha table. All 56 valid outputs now match the
old decoder. All eight bad checksums are rejected, including the cases
accepted by the old decoder. A ZIP raw stream with an extra byte still
fails. Rechecked the original matrix with the final production archive,
the host suite, the memory target and both sanitizer runs.

The [final engine](business.json) under its own [lease](lease.json)
streamed B for the padded chart, rejected both a wrong Adler with correct
CRC and a wrong CRC, returned 42 and drained in one generation. The
unchanged JPEG, GIF and motion answers above belong to the first engine.

## Corrections and release boundary

The development harness first omitted the skill worker entry, failing the
PPMd test. Dispatching the actual worker restored it. The optimized memory
test initially failed compilation on deallocation instrumentation, then
linking on missing HTTP helpers. The final target uses the instrumented
deallocator and its host sources directly. An initial sanitizer run was
stopped after exceeding three minutes and the next hit the 180 s timeout.
The JPEG inner loop now reuses channel storage and avoids transient references.
Both runs passed with the original instrumentation and timeout. The fixture
generator also needed a larger JPEG encoder buffer. No performance claim.

Rollback restores the complete source change including the old header,
build lists and input identities together. The installed rev796 pair,
STOPPED intent and disabled automatic start were verified unchanged.
[Other production dependencies](../../ARCHITECTURE.md#生产依赖边界) include
the separate WebP and video backends, TLS, document and execution runtimes.
Formal registration remains pending under #1491.
