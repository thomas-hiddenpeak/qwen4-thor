# NLTK Porter stemmer

The isolated English METEOR grader uses a [C++ adaptation](../../../src/server/meteor_porter.cpp)
of the [NLTK 3.9.2 Porter stemmer](https://github.com/nltk/nltk/blob/3.9.2/nltk/stem/porter.py).
The implementation retains the default NLTK extensions and uses Unicode scalars,
an iterative consonant scan and ordered replacement tables. The other modes,
abstract base class and demonstration are omitted.

[Apache 2.0 license](LICENSE.txt) · [Original Python reference](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/eaadcfcaefd69d7865601cc7be98024394408cd6/tools/meteor_porter.py)
