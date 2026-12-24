# Native Office XML and web page extraction

[Issue #1538](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1538)
removes the production libxml2 headers, library discovery, runtime bindings
and host CI prerequisite. The Office and web workers enter their original
sandboxes before reading document bytes. The registered rev796 pair and
the older rollout path are unchanged.

## Reader behavior

The Office reader delivers start, text and end events with scoped names.
It accounts for decoded text, attributes, XML depth and node count, honors
cancellation and rejects DTDs and custom entity references. The implementation
uses the [XML character and name rules](https://www.w3.org/TR/xml/) and
[XML namespaces](https://www.w3.org/TR/xml-names/). The previous reader's
empty element event pair and namespace attribute ordering are preserved.
XML line-end normalization applies to CDATA too. CRLF there now produces
a single LF, unlike the previous worker.

The HTML worker extracts the title, visible text, base, links and images.
It keeps the observed URL and input digest. Its name table covers the
[HTML 4 character references](https://www.w3.org/TR/html401/sgml/entities.html)
and the apostrophe, checked individually against the previous reader.
This is a text extractor. It does not render, execute scripts or fetch
resources. Error recovery for arbitrary malformed pages can differ.

UTF-8, XML wide-character input, Latin-1 and Windows-1252 use project
code. Other legacy encodings can use libc iconv, including operating
system conversion modules. The worker prepares an explicit HTTP charset or a bounded set
of converters before sandbox entry. An unavailable declared encoding
fails decoding. Markup cannot open additional converters.
Availability of every historical charset is outside this comparison.

## Targeted L2 observations

* [Build and host checks](checks.json) cover all three direct link checks,
  the production command scan, parser symbol absence and 92 tests. These
  include real document and web workers, cancellation and cleanup,
  source provenance over loopback HTTP, a sandbox check and budget failures.
* [Comparisons](comparison.json) use the previous main binary's parser
  objects in a separate host executable. Both readers were sandboxed.
  The XML check compared full event streams on success and status on
  failure. Its 4,241 cases include 93 XML and relationship entries from
  the Office fixtures, 1,300 namespace cases, 748 encoding cases and
  2,100 invalid documents. All matched. The 2,534 page results matched
  on status and the full serialized page, including the 253 named
  references, 1,800 mixed documents, 410 implicit element cases, eight
  declared charsets and missing charset examples. The new reader processes
  had no libxml2 mapping.
* [Review regressions](review.json) preserve all 98 mismatches on the
  first revision and zero after repair across 112 comparisons. These
  include twelve legacy labels, page declarations after script, style
  and comments, and hidden list or table elements. The additional 20
  wide XML checks record the previous, initial and revised statuses.
  The revised parser accepts matching UTF-16 and UTF-32 declarations
  and rejects conflicting or unknown names. The previous parser rejected
  UTF-32 and accepted some conflicting UTF-8 declarations. One new host
  assertion initially expected 400 for an undecodable page. The existing
  page contract uses 422 and the test now also checks the error code.
* [First revision](initial.json) used a UTF-8 slide and rejected a DTD.
  [Revised Thor lease](lease.json) and [HTTP observations](business.json)
  cover a Files upload of the slide fixture with a numeric character reference
  inside its inventory number. The value was absent from the question.
  The revised slide contains a GBK label.
  An inline PPTX declaring the opposite UTF-16 byte order was rejected. The stored bytes survived
  intact. Responses read the uploaded file ID and returned 7319 through a
  strict integer schema. Deletion, subsequent 404, ordinary Chat 42, slot
  settlement and lease release passed. The registered engine, state and
  publication snapshot matched before and after with rev796 stopped.

The [final build and host run](final-host.json) include two additional
assertions in the same 92 tests. A Content-Type meta with no charset now
allows a later declaration. Wide aliases such as UTF16LE are recognized
with the same byte-order check. Independent probes matched the previous
worker on the GBK page and four UTF-16 aliases. Repeated the comparisons
and link checks on this build. The two earlier leases identify their own
binaries. The GBK Office and conflicting UTF-16BE cases used neither
alias spelling nor HTML and their results are reused.

Run <code>python3 -IB docs/evidence/native-markup-20261224/verify.py</code>
to recheck the observations offline. Revert the build and both worker
changes together to restore the prior readers. No on-disk format changed.
The [remaining production dependencies](../../ARCHITECTURE.md#生产依赖边界)
and installation qualification are still open.
