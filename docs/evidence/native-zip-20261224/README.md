# Native ZIP processing in document and skill workers

[Issue #1535](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1535)
is part of the [production dependency migration](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
This source change leaves the registered rev796 pair and rollback data intact.

## Boundaries

The C++ reader processes the central directory, ZIP64 sizes and offsets,
local headers, descriptors, member identity, output budgets and CRCs.
It keeps the original uploaded bytes. Directory uploads use the project's
DEFLATE encoder with the established timestamps, permissions and ordering.
The reader supports stored entries, DEFLATE, BZip2, LZMA, Zstandard and
ordinary XZ with LZMA2. The Zstandard frame decoder and predefined distributions
follow [RFC 8878](https://www.rfc-editor.org/rfc/rfc8878.html).

An isolated worker can request one more pass for PPMd, randomized BZip2
blocks or additional XZ filters. Both passes share the original deadline
and cancellation. Only the second worker loads libarchive 13 before the
syscall sandbox. It receives the original bytes after entering the sandbox,
revalidates the package and passes each legacy stream to libarchive in a
new single-entry wrapper with a constant name. Missing codecs return 503
on that path. Invalid ordinary streams do not trigger a second decoder.
The uncommon methods remain a production dependency. The Office XML reader
retains its separate libxml2 requirement.

## Targeted L2 checks

* [Build and worker results](checks.json) cover the three direct ELF checks
  and 61 focused host tests. A second host executable targeted a nonexistent
  archive library and checked the same suite with the legacy success test
  replaced by the expected 503 and a successful native import afterwards.
  Both used real worker dispatch, including sandbox and cleanup checks.
* [Comparisons](comparison.json) use the reader and writer from 4034d9363
  on Thor. There were 930 archive reads with the compatibility codec present,
  including the repository's Office and package fixtures. Another pass used
  the native reader alone. An independent process map check confirmed the
  library was absent in that pass. The case counts include eight empty LZMA
  streams rejected by the reference. The new decoder accepted all eight
  complete streams, matching Python zipfile, and rejected damaged examples.
  Those eight are included in the LZMA total. Deflate64 remains rejected by
  both readers. All 130 newly generated skill archives were byte-identical
  to the previous writer and readable with independent ZIP software.
* Edge results list the reference, the new reader with the legacy codec,
  and the native reader alone in that order. Positive values count files.
  Negative values encode the error status. PPMd and five filtering cases
  used the compatibility path. Randomized BZip2 dispatch has no historical
  positive fixture. Independent streams came from development tools only.
  Direct checks included 6,300 DEFLATE, 410 BZip2, 410 LZMA, 740 Zstandard,
  96 single-block and 12 multiblock XZ cases with negative checks.
  These finite comparisons do not exhaust the underlying file formats.
* [Review findings](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1536#pullrequestreview-6495528325)
  prompted 214 frame and descriptor cases and 72 Unicode name cases.
  The reader now accepts consecutive and skippable Zstandard frames and
  reads empty ZIP64 descriptors at their declared width. It rejects 112
  inconsistent or short descriptors accepted by the older system reader.
  A Unicode name on only one side matches the older reader's choice of
  local header. Conflicting Unicode fields on both sides are rejected
  in 12 cases where the older reader accepted them.
* The [initial run](initial.json) and the [final Thor lease](lease.json)
  with [HTTP results](business.json) cover a
  directory upload byte-identical to the pre-change ZIP, refusal of a damaged
  version without mutation, reimport of the old bytes, six compression
  methods in a single package, a separate PPMd package, exact downloads,
  deletion, a subsequent 404, Chat 42 and cleanup. The native manager used
  temporary storage and a nonexistent executable search path. The final run
  included a local Unicode name, consecutive frames with a skippable frame
  and an empty ZIP64 entry in the same nine-entry package.

Run <code>python3 -IB docs/evidence/native-zip-20261224/verify.py</code>
to recheck saved observations without a GPU. Revert the matching worker,
codec and build changes together to restore the earlier implementation.
No installed program or data format was replaced. No soak or performance
acceptance is claimed.
