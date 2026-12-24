# Native constrained output on Thor

[Issue #1540](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1540)
replaces the XGrammar and DLPack build and both parser consumers.
The existing Q4T_ENABLE_XGRAMMAR cache key selects the native implementation.
The service reports q4t_native and q4t-grammar-v1. Installed rev796 retains
its original backend, registered engine, STOPPED intent and rollback.

## Behavior

The compiler reads generated EBNF and the custom tool Lark dialect.
It represents a string escape as one input character before encoding.
A byte program preserves scalar ranges at UTF-8 boundaries. Rule calls
share return edges at the same input position. The matcher explores token
bytes without committing candidate states. It admits stop tokens only
at an accepting state and clears padded logits. Structured generation
and tool result validation use the same compiler. The original isolated
worker, semantic filters, receipts, cancellation, 10 s compilation,
2 s per step and 64 MiB compiled program limit remain in force.

## Scoped L2 checks

* [Build and CPU results](checks.json) include strict direct links for
  all three programs and 201 distinct host tests, six with the actual
  tokenizer. Both the fresh configuration and incremental Thor build
  have 1,463 commands with no external grammar sources or archive.
  The incremental cache still has inert directory entries from the old
  build. The clean cache has only the retained option. The engine symbol
  scan found project grammar code and no external matcher symbols.
* The first host harness omitted its fixture output directory. All
  eleven affected checks passed after creating it. A capability test
  also used a different GStreamer compile flag from the server. Rebuilt
  the fixture with the production flag and verified all 18 capability
  cases. The first matcher implementation exhausted its transient state
  budget on five real vocabulary checks. Sharing equivalent return
  edges fixed these failures without increasing limits.
* [Mask comparisons](comparison.json) use separate old and new executables.
  The original compiler archive and server objects came from the recorded
  base. The first 30 plans ran with the new parser and old matcher as
  an intermediate control. A further 60 plans exercise ordered and
  optional fields, nested arrays and objects, typed XML arguments,
  tool selection, thinking, Lark imports and recursion. Across the two
  sets all 95,169 masks agree on the 282 vocabulary entries and all
  3,231 terminal outcomes agree. In the first set 969 raw masks differed
  only in the final two padding bits of the hexadecimal comparison.
* The 248,077-entry model vocabulary comparison covers 17 plans, 31
  inputs and 311 masks. All final acceptance decisions agree. The single
  bit difference is token 2072 after token 7 in a recursive parenthesis
  grammar. Token 7 is the opening parenthesis and token 2072 completes
  the nested pair. The prior bitmask rejects it even though its matcher
  accepts both tokens followed by EOS. The native mask allows the exact
  derivation. A separate predicate, negative examples and a committed
  split-token test check the language independently.
* [First Thor HTTP observations and lease](first.json)
  cover a native isolated service with an empty program search path.
  The client received a regex tool request and streamed a Lark request
  through a single terminal event. It read the first 16 lines of
  docs/MODEL.md for the requested operation and submitted them using
  the original custom call ID. The constrained reply extracted qwen4_exp.
  A named function returned the path and count. Two Chinese schemas,
  invalid patterns, a capacity failure, ordinary Chat and cleanup ran
  within the same generation. All 49 monitoring samples completed.

* Independent review found grouped common imports, rule prefixes and
  whitespace after lowercase aliases that changed acceptance. The
  [extended comparison](dialect.json) covers 143 distinct Lark grammars.
  Both builds compile the same 110, reject the other 33 and agree on
  36 texts for every compiled grammar. The first candidate differed on
  71 grammars. Tests also exercise terminal attributes, initial skip,
  bounded repeats and a tagged worker response for invalid Lark syntax.
* The [first follow-up](failed.json) streamed the expected result, then
  returned 502 for a bad import. The worker now distinguishes client
  syntax from invalid generated EBNF and resource exhaustion. A fresh
  launch was [refused before any controller or model ran](startup.json)
  during a simultaneous status query. The service stayed stopped at
  revision zero. [Issue #1542](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1542)
  tracks the startup race. Waiting for the initial ledger update before
  polling allowed a scoped rerun with the unchanged final executable.
  [HTTP](business.json) and [lease](lease.json) record the same Lark
  SSE and invalid import request bytes, a redacted 400, Chat 42 and
  confirmed cleanup. All 40 monitoring samples completed. The earlier
  suite covers unchanged behaviors with its own recorded binary.

The comparison covers the runner's generated formats and the cases
listed here. It does not certify every upstream grammar extension or
the entire model. To check the records offline, run
<code>python3 -IB docs/evidence/native-grammar-20261224/verify.py</code>.
Revert the build, implementation and capability changes together to
restore the previous matcher. No persistent format changed. Integrated
release qualification remains under
[issue #1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
