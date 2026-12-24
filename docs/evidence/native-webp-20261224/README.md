# Native still WebP on Jetson Thor

The source build decodes VP8 key frames, VP8L and alpha in the isolated
file worker. It also generates straight RGBA thumbnails. The caller still
checks the container, dimensions and resource budget. Animation is rejected
under the original still-image contract. No changes were made to video.

The source build and the worker no longer need WebP headers or a shared
decoder. The strict ELF checks passed for all three programs. The cache and
build rules contain no prior WebP dependency settings. The executable
contains the native version and seven-file source digest. It has none of the
former decoder loader symbols. Main-process map snapshots are additional
observations and do not establish what short-lived workers loaded.

## Scoped checks

* A standalone test generated 720 synthetic images with seed 793 and the
  device reference encoder. Five existing originals also ran. Full RGB and
  RGBA each matched for all 725 inputs. Another 500 resized previews matched
  the prior Thor output. Filtered and unfiltered YUV each matched 363 inputs.
* The first comparison showed 132 different lossy previews. Matching the
  prior decoder's filter threshold and single-column chroma arithmetic
  left five channel bytes across two images. Matching Q31 complete lanes
  and Q32 tails fixed those differences. The original counts and both
  failing image IDs remain in [comparisons.json](comparisons.json).
  The first compiler diagnostic on an assignment used as a boolean was
  resolved by separating context updates.
* The GCC sanitizer run was stopped due to elapsed time. Clang 18 ASan
  and UBSan ran the complete pixel comparison and 4,320 mutations without
  a diagnostic. Of these, 2,268 were rejected. The remaining 2,052 were
  checked for output shape only. These tests do not establish general
  decoder correctness for every possible stream.
* Seven host tests covered malformed data, ownership and cancellation,
  failure isolation, capacity, frozen records and the new
  [thumbnail cases](../../../tests/fixtures/file_images/webp/scaling/README.md).
  The isolated reader accepts earlier codec versions and hashes. The
  original v1 reader requires the literal name `libwebp`. For rollback
  compatibility new records keep that name and identify their producer
  with `q4t-native-webp-1` and its source digest.
* One model startup under an exclusive lease covered streaming lossless
  input and stored retrieval, lossy alpha, a corrupt image and a subsequent
  Chat on the same generation. The two visual answers were multicolor,
  the invalid request returned HTTP 400, and Chat answered 42. The process
  drained, released its allocations and closed the port. Performance
  and long-duration stability were outside this change.

Run the scoped host tests in `tests/server_file_webp_test.cpp` with the
normal grammar worker test entrypoints. Run
`python3 -IB docs/evidence/native-webp-20261224/verify.py` to check the
recorded results. [Format and reference notes](../../REFERENCE.md#webp)
describe the numerical tables and reference implementation.

The installed rev796 pair and retained rev794 were untouched. Restore
the prior matching programs together for rollback. The installed services
still require the original dependencies. Other barriers to the native
release remain under [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
