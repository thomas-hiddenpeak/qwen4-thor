# Native alignment word boundaries on Thor

[Issue #1505](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1505)
compares a source build based on a0bd6bbf5 with the engine using native
word boundaries. The registered rev796 pair and STOPPED intent were
identical before and after. Roll back the source change as a unit to use
the old iterator and link configuration. No device upgrade took place.

## Reproduction and coverage

[Inputs, compiler command and notices](../../../third_party/licenses/unicode/word-break/README.md)
cover the data in the engine. Both prior Unicode tables also rebuilt
byte for byte. Only the optional comparison uses the old ICU development
library and pkg-config. Set INPUT as in the data instructions.

~~~sh
cmake -S tests/host -B .q4t-work/word-cpu -DCMAKE_BUILD_TYPE=Release -DQ4T_TEST_ICU_REGEX=OFF -DCMAKE_DISABLE_FIND_PACKAGE_PkgConfig=ON
cmake --build .q4t-work/word-cpu --target q4t_aligner_postprocess_tests
.q4t-work/word-cpu/q4t_aligner_postprocess_tests
cmake -S tests/host -B .q4t-work/word-reference -DCMAKE_BUILD_TYPE=Release -DQ4T_TEST_ICU_REGEX=ON
cmake --build .q4t-work/word-reference --target q4t_alignment_reference
.q4t-work/word-reference/q4t_alignment_reference "$INPUT" "$INPUT/auxiliary/WordBreakTest.txt"
.q4t-work/word-reference/q4t_alignment_reference --first-use ー
.q4t-work/word-reference/q4t_alignment_reference --first-use ｰ
python3 -IB docs/evidence/native-wordbreak-20261224/verify.py
~~~

The [comparison](../../../tests/alignment_reference_test.cpp) uses the
retired device iterator for both locale names and compares each retained
word and its original UTF-8 byte offsets. It covers 495,045 dictionary
rows, 50,000 joins, 1,826 Unicode test inputs, 4,112 compatibility probes
and 150,000 mixed, mark and punctuation sequences. The review added 42,444
adjacent and interrupted pictograph probes. The final 743,427 inputs
and 2,108,535 retained words had zero differences. The Unicode
samples check the aligner's cleaned output against the former policy.
This does not establish a general Unicode segmentation implementation,
parity with Nagisa or SoyNLP, or agreement with other ICU versions.

The [host receipt](checks.json) retains the failures. An early Thai and
Myanmar classifier produced different cuts. The reference device lacked
the classifier resources and used the dictionaries. No classifiers ship.
Two Thai joins then exposed a prefix count that included the first
mismatch. The first mark stress run found 1,353 inputs where an isolated
halfwidth mark could start a dictionary run. Both behaviors were fixed
before the final comparison. Eleven aligner contracts also passed under
ASan and UBSan. Four Unicode tests passed. The first tokenizer invocation
lacked the two asset environment variables. With Q4T_ASR_ASSETS and
Q4T_ALIGNER_ASSETS pointing to the matching immutable assets, all 19
tests passed. The device build used native CMake, a nonexistent service
interpreter and failing Python sentinels on PATH.

## Independent review corrections

[The first review](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1506#pullrequestreview-6490863649)
found four differences when a retained letter follows a zero-width joiner
or a discarded pictograph connects another letter. The final implementation
applies WB3c only if the joiner and Extended_Pictographic are adjacent.

[Separate first-use probes](review.json) found a history-dependent exception
in the old device library. An initial long vowel mark followed by 東京大学
yielded two words in a cold process and three once the dictionary was loaded.
The new splitter always applies the loaded dictionary, producing three
words for both widths. This intentionally corrects the first-request
difference. It avoids dependence on prior client requests. The differential
counts above compare the regular dictionary behavior. They exclude these
two explicit cold/warm probes.

## Bounded HTTP comparison

The [first lease](lease.json) covered baseline and first candidate.
After WB3c changed the binary, the [second lease](lease-final.json) ran
only the corrected candidate. All three starts used the same direct server
on loopback with MTP, sequence limit 1, context 8192, prefill 2048,
output 64 and ASR output 128. All child environments used an empty
search path. [Input and output digests](business.json) bind the baseline and final executable,
ASR and alignment weights, audio, word order, start/end times and usage.
POST multipart requests to /v1/audio/transcriptions used qwen3-asr-0.6b,
verbose_json and word timestamps. Japanese and Korean used only a language
code. Chinese used detection. There were no transcript prompts. Each
server then answered 19 + 23 through greedy Chat, remained ready and
exited cleanly. All 1,606 startup reservations were freed on each exit.

Japanese and Korean are test recordings from [Google FLEURS](https://huggingface.co/datasets/google/fleurs/tree/70bb2e84b976b7e960aa89f1c648e09c59f894dd/data)
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Use the file names in the receipt from ja_jp and ko_kr test archives.
The local preparation converted mono 16 kHz float audio to PCM16 by
rounding samples multiplied by 32,768 and clipping to the signed range.
Chinese used the retained Qwen3-ASR asr_zh.wav. No recordings ship.

The three HTTP response bodies matched byte for byte with 10, 11 and
13 words respectively. All 26 Chinese timestamps matched the retained
native and official classification outputs. Both versions confused the
first Japanese noun, transcribing an archipelago as an army. Korean
spacing differed from the reference. Removing spaces and punctuation
preserved Korean content. Neither result establishes human timing accuracy.

The strict direct ELF target passed for Guardian and engine. The same
audit rejected the old engine for libicuuc.so.74. No ICU or Python mapping
appeared at the sampled points in the new server. Transient loads and
other routes remain outside that observation. Static, dynamic and service
migration work stays open in [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
