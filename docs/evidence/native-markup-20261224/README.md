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

The HTML worker extracts the title, visible text, base, links and images.
It keeps the observed URL and input digest. Its name table covers the
[HTML 4 character references](https://www.w3.org/TR/html401/sgml/entities.html)
and the apostrophe, checked individually against the previous reader.
This is a text extractor. It does not render, execute scripts or fetch
resources. Error recovery for arbitrary malformed pages can differ.

UTF-8, XML wide-character input, Latin-1 and Windows-1252 use project
code. Other legacy encodings can use libc iconv, including operating
system conversion modules. Only the explicit HTTP charset can be prepared
before sandbox entry. Markup cannot request a less restrictive sandbox.
Availability of every historical charset is outside this comparison.

## Targeted L2 observations

* [Build and host checks](checks.json) cover all three direct link checks,
  the production command scan, parser symbol absence and 89 tests. These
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
* [One Thor lease](lease.json) and [HTTP observations](business.json)
  cover a Files upload of the slide fixture with a numeric character reference
  inside its inventory number. The value was absent from the question.
  An inline PPTX with an added DTD was rejected. The stored bytes survived
  intact. Responses read the uploaded file ID and returned 7319 through a
  strict integer schema. Deletion, subsequent 404, ordinary Chat 42, slot
  settlement and lease release passed. The registered engine, state and
  publication snapshot matched before and after with rev796 stopped.

Run <code>python3 -IB docs/evidence/native-markup-20261224/verify.py</code>
to recheck the observations offline. Revert the build and both worker
changes together to restore the prior readers. No on-disk format changed.
The [remaining production dependencies](../../ARCHITECTURE.md#生产依赖边界)
and installation qualification are still open.
