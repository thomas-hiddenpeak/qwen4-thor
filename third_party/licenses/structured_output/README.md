# Structured output dependency notices

These notices accompany the optional XGrammar-enabled runner distribution.
The current build uses XGrammar and its C++ dependencies. Keep the older
parser notices for previously distributed programs and for the origin of
the Unicode data used by the native implementation.

| Component | Source identity | Notice |
|---|---|---|
| XGrammar | ca1acf28bf35b9ba9092800b69aebc7d4ce1f7a7 | [Apache 2.0](XGrammar-LICENSE), [copyright](XGrammar-NOTICE) |
| DLPack | bbd2f4d32427e548797929af08cfe2a9cbb3cf12 | [Apache 2.0](DLPack-LICENSE) |
| picojson copy included in XGrammar | same XGrammar source identity | [BSD terms and copyright](picojson-LICENSE) |
| regex-syntax | 0.8.8, archive SHA256 `7a2d987857b319362043e95f5353c0535c1f58eec5336fdfcf626430af7def58` | [MIT](regex-syntax-LICENSE-MIT), [Apache 2.0](regex-syntax-LICENSE-APACHE) |

The project C++ parser consumes checked-in Unicode 16.0.0 data converted
from the Unicode tables in regex-syntax 0.8.8. The source distribution and
binary redistribution must retain the [Unicode data license](../unicode/regex/LICENSE-UNICODE)
and [upstream notices](../unicode/regex/LICENSE-MIT). The current build does not compile
or link the Rust parser or Rust standard library.

Historical Rust 1.90 standard library notices are retained in
[rust-standard-library](rust-standard-library/COPYRIGHT-library.html).

Keep this directory and `unicode/regex` with exported XGrammar-enabled binaries. The local
2026-11-02 distribution also retains copies under `build/licenses/structured_output/`.
