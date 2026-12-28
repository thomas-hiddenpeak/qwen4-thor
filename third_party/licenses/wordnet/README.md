# WordNet 3.0 lexical data

The METEOR evaluation metric uses the bundled English lexical data from Princeton WordNet 3.0. The table contains single-token synonym targets and the four parts of speech's inflection exceptions. The database license is reproduced in LICENSE and in the uncompressed table. The table is used for Evals text grading. [Princeton WordNet license](https://wordnet.princeton.edu/license-and-commercial-use)

To reproduce the table, run the following from the repository root using the WordNet 3.0 corpus distributed by NLTK. The generator verifies the SHA-256 of the original archive before reading it. [NLTK WordNet corpus](https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/corpora/wordnet.zip)

```sh
python3 -IB "$TOOLS/tools/prepare_meteor_lexicon.py" wordnet.zip .q4t-work/meteor-3.0.zlib
cmp .q4t-work/meteor-3.0.zlib third_party/wordnet/meteor-3.0.zlib
```

Set `TOOLS` to the [independent tools checkout](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/eaadcfcaefd69d7865601cc7be98024394408cd6)
and create the scratch directory first. The converter refuses to overwrite an
existing file. The C++ worker accepts the pinned data only. CMake checks the
compressed identity and the reader verifies the 8,132,581 decoded bytes
before the first lookup. Its bounded [DEFLATE reader](../../../src/server/meteor_wordnet.cpp)
implements the dynamic blocks in this table using [RFC 1951](https://www.rfc-editor.org/rfc/rfc1951.html).
