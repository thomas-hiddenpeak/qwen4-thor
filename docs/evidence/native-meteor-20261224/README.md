# English METEOR scoring on Thor

[Engine #1503](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1503) uses
`f2d2870bc` as its baseline. The [independent Python reference](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/eaadcfcaefd69d7865601cc7be98024394408cd6)
contains the previous scorer, NLTK Porter source and offline WordNet converter.
It needs no engine checkout. The server build and scorer need none of those tools.
The converter reproduced the compressed lexicon byte for byte from the original
archive. A second conversion refused the existing output.

## Replay

After configuring a host build, compile the optional C++ comparison driver.
Set `TOOLS` to the tools checkout above. Use Python 3.12 for the independent
reference. The default evidence check needs neither the tools nor a running model.

```sh
E=docs/evidence/native-meteor-20261224
python3 -IB "$E/verify.py"
B=.q4t-work/meteor-host
cmake -S tests/host -B "$B" -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_BUILD_TYPE=Release
cmake --build "$B" --parallel --target q4t_host_tests
"$B/q4t_host_tests" --list | grep -E '^(evals_meteor_|evals_python_compares_the_returned_decimal_and_defaults_to_half|evals_similarity_compares_the_decimal_score|hosted_python_|program_worker_executes_javascript|evals_text_similarity_matches_independent)' > "$B/meteor.tests"
"$B/q4t_host_tests" --required-list "$B/meteor.tests"
g++-14 -O3 -Wall -Wextra -Werror -std=c++23 -ffp-contract=off \
  -Iinclude -Isrc/server -I"$B/generated" tests/meteor_parity.cpp \
  src/server/eval_meteor.cpp src/server/meteor_porter.cpp src/server/meteor_wordnet.cpp \
  src/text/unicode.cpp src/trace/sha256.cpp src/io/json.cpp -o "$B/replay"
python3 -IB "$E/verify.py" --replay "$TOOLS" "$B/replay"
```

The [differential records](parity.json) cover three lowercase contexts per
Unicode scalar, 153,225 dictionary names plus edge cases and generated words,
and 11,832 inputs including repeats, order, stemming, synonyms, rejected words
and work limits. The comparison includes each binary64 score, budget decision
and work count. The [table generator](../../../third_party/licenses/unicode/README.md)
keeps the original tokenizer data unchanged. The worker checks the raw
[WordNet](../../../third_party/licenses/wordnet/README.md) identity before lookup.
The pinned compressed bytes are the sole input to the decoder.

## First failures and focused fixes

The initial build identified a shrinking-string warning and a const buffer
mismatch. Fixed both without changing compiler flags. The first lowercase table
generation rejected the blank final condition column. Checked the corrected
table against Python. The first [host run](initial.json) caught a shadowed UTF-8
function pointer in the explicit Python workspace after the split. Renaming
the mode flag restored the workspace. The final [13-test run](checks.json)
also covers file isolation, a Unicode filename and the JavaScript worker.
Six [direct worker cases](worker.json) check scoring, budget exhaustion, bad
types, an extra field, a negative budget and duplicate keys. Sampling the
worker mappings showed no libpython. Sampling cannot rule out short mappings.

The first model start sent client headers to the local management route
`/readyz`. It correctly returned 403. The harness stopped its model and retained
the [failure and shutdown record](initial.json). Only the probe headers and its
timeout changed. The [second run](pre-review.json) used the same binary and completed the
four-criterion check. Both starts used separate exclusive leases and isolated
state, with a maximum of one model per run. No access policy was relaxed.

Independent review found that Porter stage 1b also accepts `*d` as a literal
suffix after a vowel. The first implementation normalized double consonants
only. Three of [eight extra comparisons](literal.json) reproduced a score of
zero instead of 0.5. The corrected native worker matches the reference on all
eight, including the no-vowel and normal consonant controls. Replayed the
initial differential set and included the Evals Python decimal test. The
corrected binary ran once in a third exclusive lease with two extra criteria.
The first four business scores did not change.

## Business and deployment

The [successful lease](lease.json) covers the [HTTP exchange](business.json)
and shutdown. The [wire bodies and synthetic requests](synthetic.json) preserve
the customer isolation check. The historical scope record identifies 157
methods at that date. One model invocation extracted that count. The project
synonym, plural and both literal-suffix criteria passed. The two additional
phrases compare their stem and the generated count against `ad 157`, scoring
0.9375 each. The unrelated text and reordered response
intentionally missed their thresholds. The expected aggregate is one failed
evaluation row with zero errors. A different client received 404 for the
owner's run and independently got 42 from Chat. Both listeners closed. The
1,606 reservations were released, with no outstanding CUDA quota charges.

L2 source delivery. The installed pair and its STOPPED state remained intact.
The default Guardian passed the strict link check. The engine still needs ICU
for dictionary word breaks. Explicit hosted Python execution still needs its
interpreter. Other [production dependencies](../../ARCHITECTURE.md#生产依赖边界)
remain open. No performance, soak, dual-package or deployment claim. Revert
the scorer, CMake sources, audit snapshot and embedded Python inputs together
to restore the previous implementation.
