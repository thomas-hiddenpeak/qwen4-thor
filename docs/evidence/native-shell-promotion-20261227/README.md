# Native hosted shell by default

[Issue #1651](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1651)
covers source builds. The installed rev796 pair retains its original worker.
The [earlier candidate](../native-shell-20261227/README.md) explains the file,
resource and acknowledgement protocols.

## Runtime boundary

The disposable C++ process installs the document sandbox before evaluating
an action. Its virtual commands never run a host shell. Completion and help
names convey no execution authority. Commands share virtual files and a
budget within an action. Read-only skills, the trusted resource callback,
parent acknowledgement, cancellation and final writeback checks still apply.

The interpreter uses a scoped C++ polymorphic allocator. It charges live
allocation requests, including spare capacity, tree and map nodes, files,
arrays, substitutions, regular expression instructions and matching state.
Only this single-threaded, disposable process changes the default allocator.
The allocator rejects a request above 33,554,432 bytes before allocation.
Freeing memory restores capacity. An overrun invalidates the entire action
even after unwinding. No file result reaches the parent on rejection.

This limit measures interpreter allocations. The immutable wire snapshot,
JSON and base64 transport buffers, stack and allocator overhead fall under
the separate process limits. The existing process address-space ceiling
and 224 MiB growth bound remain in force. Virtual files retain their 24 MiB
aggregate limit, 8 MiB per returned file and 16 MiB combined writeback limit.
The ordered pattern matcher uses the project's Unicode tables and bounded
work queues. Matching and allocation limits fail closed. No host regex
engine or script fallback is used. Static help text from just-bash 3.6.4
retains the [license and attribution](../../../src/server/contracts/shell_help.inc).
Run `help --license` in the virtual shell for its notice.

## Thor checks

- The first host build exposed missing return values in two new tests and
  missing Unicode linkage with constrained decoding off. Both were fixed.
  [79 selected cases](host-native.txt) passed with the explicit candidate
  and again with the default. They include exactly 32 MiB, one byte over,
  release, sticky failure, size overflow and allocator restoration.
- The [worker comparisons](host.json) cover 153 identical original cases,
  11 checked differences and 22 denials. The differences retain the q4t
  title and protect private output during control transfers. The extended
  suite compares all frames and file changes for 321 scripts. One help title
  is checked separately. It also compares 59 help topics and all 23 program
  help invocations. The 30 composition scripts exposed ten differences in variable
  checking, array operations, child function scope, brace ranges and
  conditional captures. After repair all 30 matched. These are bounded
  comparisons against the pinned virtual shell. They cannot establish
  equivalence for arbitrary Bash scripts or all patterns.
- [Independent review](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1654#pullrequestreview-6522280422)
  identified incorrect diagnostic routing, input position and local variable
  restoration. The first 17 checks reproduced 14 differences. The fixes
  route early failures through the active descriptors, scope input position
  to each open and restore scalar, indexed and declaration state together.
  Both streaming and final output matched the reference in 28 cases.
  Six additional cases assert corrected results. Substitution diagnostics
  go to the requested file even when the reference leaks or drops them.
  A sourced script reads the first line on each new input redirect, where
  the reference read nothing. Earlier successful help comparisons had missed
  actual utility behavior. The added 27 utility examples cover sed hold
  space, numeric and stepped addressing, labels, control flow, mixed scripts,
  transliteration, multi-key sort and human-readable sizes. Mixed sed options
  retain the pinned order of inline expressions followed by scripts from
  files. A label cycle hit the work limit and returned no staged file.
- Five worker probes exercise one and two 8 MiB inputs, eight cycles of
  reading and releasing a 6 MiB array, failure while retaining arrays after a
  staged write, and a fresh worker. The rejected worker returned no files.
- The [initial leased run](pre-review.json) preceded the default switch.
  The default build produced the same program bytes and protocol source
  hashes. After review, the revised default engine completed a
  [second leased run](business.json). Each started the model once.
  Nineteen HTTP observations include streamed Responses, file contents
  after two edits, exact private-token recovery, replay without re-execution,
  cross-client isolation, forged output rejection and cancellation. Chat
  returned 42. Cleanup released the lease and ports each time.
- The rollback configuration was checked separately with the same document
  development headers after an initial missing-header error. Its selected
  source paths match the preceding legacy build. The previous pinned binary
  supplied the comparisons. A new rollback binary was not issued.

The assembled images have no deployment approval. Read-only checks of
42 installed files and five locks retained rev796 and STOPPED. The
[C/C++ release](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491)
still needs a qualified primary and fallback, both recovery directions and
actual registration. No performance or long-duration conclusion is claimed.

## Reproduction

Use the recorded source revision and the standard engine configuration in
the [build guide](../../../README.md). Omit the shell option. For a legacy
comparison build only, use a separate directory with
`-DQ4T_ENABLE_LEGACY_SHELL=ON` and the
[pinned asset](../../../tools/serve_responses/shell_runtime/README.md).
Keep the live installation and test stores separate. Run the host checks
before acquiring the GPU lease. Use a fresh private directory for each run.

```bash
python3 -IB docs/evidence/native-shell-promotion-20261227/verify.py
python3 -IB tests/managed_generation/shell_contract.py "$PREVIOUS" "$ENGINE" "$OUT/contract.json"
python3 -IB tests/managed_generation/shell_parity.py "$PREVIOUS" "$ENGINE" "$OUT/parity.json"
python3 -IB tools/evalscope/gpu_exclusive.py --output "$OUT/lease" --inherit-lease --nvml-session -- \
  python3 -IB docs/evidence/native-shell-20261227/device.py "$ENGINE" "$OUT/contract.json" "$OUT/device"
```
