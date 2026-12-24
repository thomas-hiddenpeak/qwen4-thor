# WebP preview regressions

These four files were generated from integer patterns with a fixed seed of
793 using the Thor reference encoder (libwebp 1.3.2). No external images
were used. Y10 covers a two-pixel input with one chroma column. Y170 and
Y576 detect differences in the last bit of the original ARM fixed-point
scaling calculations. L43 exercises a lossless thumbnail.

The regression compares the SHA-256 of packed RGBA with the old Thor
decoder. Each image uses the original aspect ratio with the longest edge
set to 96 and the shorter edge rounded to the nearest positive integer.
Only the C++ decoder and the stored checksums are needed to run this test.
