# Native skill front matter

[Issue #1533](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1533)
covers the reader in the isolated skill worker. The accepted data model is
a single mapping of string fields with one optional string-to-string metadata
mapping. Scalars may refer to previously defined strings. The reader never
constructs objects from tags or expands a graph of collections.
The archive layer still loads libarchive.

## Targeted L2 checks

* [Comparison](comparison.json) records a fixed corpus of 32,342 Markdown
  documents including tags, anchors, escapes, Unicode, input limits,
  block scalar indentation and chomping, duplicate fields and malformed edits.
  The reference was the reader from commit 4871fd7d5 with LibYAML 0.2.5.
  Both adapters required an exact folder name on success and unchanged output
  on failure. We compared the returned description bytes or the error status.
  A seeded single-character edit set supplements the hand-selected inputs.
  The digest includes inputs, folder names and both results in order.
  The first pass found 173 differences including comments, implicit keys and
  anchor delimiters. After correction the same corpus matched in every case.
  This is finite differential evidence. It does not establish general YAML
  conformance. See the [worker tests](../../../tests/server_skill_worker_test.cpp).
* [Build and host checks](checks.json) identify the three programs and the 13
  targeted host cases. The focused test entry dispatched real skill and object
  workers. Production build commands contained no LibYAML setting. The old
  library name and parser entry points were absent from the binaries. The
  historical [license](../../../third_party/licenses/libyaml/COPYRIGHT)
  remains available for prior packages.
* The [first lease](interrupted.json) ended before upload due to an HTTP
  client error in the test driver. After confirming cleanup we changed only
  the driver. The [second lease and HTTP results](pre_review.json)
  cover directory upload, folded text, anchors, retrieval, exact Markdown in
  the returned ZIP, rejected duplicate metadata, unchanged record and archive,
  ZIP reimport, deletion, 404 and normal Chat in one model generation.
  Both runs used temporary native service state and a nonexistent program
  search path. No installation, performance qualification or soak was done.

## Review follow-up

[Independent review](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1534#pullrequestreview-6495086800)
identified an ambiguity between mapping properties and the first key, missing
explicit scalar keys and inconsistent tab handling. The additional 1,229
key and alias cases exposed 301 differences. After the correction those cases,
270 tab and indentation cases and the original corpus all match the reference.
The [final lease](lease.json) and [HTTP records](business.json) exercise an
explicit block key and an anchored first metadata key. Both an integer-tagged
key and a duplicate key must return 400 without modifying version 1.

The HTTP run identifies commit b416cfd2b. A
[second review](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1534#pullrequestreview-6495138280)
found a separate case involving an empty value with a property followed by
another tagged or anchored key. It does not occur in the HTTP examples.
The last change only limits scalar property scanning at that indentation.
It was verified with the isolated worker, an additional 1,152 comparisons
(292 differences before the fix, zero after it), the previous comparison
sets and direct link checks. The final and HTTP binaries have separate hashes.

Run the local receipt checks with
<code>python3 -IB docs/evidence/native-skill-20261224/verify.py</code>.
They check saved results without launching a model. Revert the reader and
matching build changes together to restore the previous implementation.
No persistent format changed.
