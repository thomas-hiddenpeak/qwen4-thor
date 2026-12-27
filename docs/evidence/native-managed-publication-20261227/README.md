# Stopped managed service publication

[Issue #1626](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1626)
covers the C++ writer for an independent process-mode v28 installation.
All changes were made to private test directories on Thor. The source
manager only reads the sealed packages. Tests bind copies of their release
metadata to new service IDs and state paths and use the original business
decision bytes. The installed rev796 service stayed stopped. All 42
observed paths matched the [previous check](../native-managed-daemon-20261227/review.json).

## Results

* [Business](business.json) records one launch after selecting the paired
  fallback. The previous key received HTTP 401. The new key got HTTP 200,
  the expected answer of 42, finish reason `stop` and 87 accounted tokens.
  Stop sealed usage. Returning to the original generation preserved six
  protected files byte for byte, including the single charged outer attempt.
* [Device](device.json) records a subsequent build. The additional checks
  concern release decisions before root binding, journal markers, original
  reader inventory and version-cycle exclusions. These were verified on the
  stopped path. The model and gateway execution path was unchanged.
  The injector interrupted 17 writes before or after a rename, including the
  default pointer. Three staged files were shortened. An unrelated prefix
  stayed untouched. Exact retries completed the original transaction. The
  24 rejection cases include lock contention, running intent, a missing
  authoritative journal, stale requests and a failed decision.
* The two default changes followed initial publication. Publication revisions
  progressed from 0 to 2 to 4 to 6. The original journal readers opened the
  results and `deployment.ready` independently verified the final rollback
  and all default files. A separate retained rev794 installation advanced to
  rev796 with its pending capacity history intact and refused the reverse
  direction, retaining revision 4.
* [CPU](cpu.json) records the legacy migration verifier results for six directed
  pairs between the [three qualified registries](../native-profiles-20261224/bindings.json).
  The v1 permits allow both directions inside rev796. The v7 permits allow
  only the reviewed extension from rev794. Selection and installed-view
  regressions ran on CPU with isolated state. Their process starts used
  test peers.

## Reproduction and limits

Run `python3 -IB docs/evidence/native-managed-publication-20261227/verify.py`
for offline checks. Use the [operator guide](../../SERVE_ACCESS.md#原生初始化与停机发布)
for CLI inputs. On a qualified Thor host, build the native CLI, Guardian and
probe and run the strict direct link target. Compile
[the injector](../../../tests/managed_generation/publication_cut.cpp)
with `g++-14 -std=c++23 -Wall -Wextra -Werror -shared -fPIC` as `cut.so` in
a private work parent. Only the faulting test child loads it. Run
[the driver](../../../tests/managed_generation/publication_contract.py)
under one inherited `gpu_exclusive.py --nvml-session --inherit-lease` lease
per stage with a new private work child, the absolute CLI path first, then
the child path, the primary package and approved SHA, the fallback package
and approved SHA, and `interrupt` or `business`. For `retained` pass the
retained and primary pairs in that order. Run the original
`tools.serve_recovery.deployment.ready` against the stopped interrupt
fixture and its actual descriptor. The test environment supplies the
original paired decision and release alongside each private package.

A compiler pass during development stopped at an incomplete link before
the publication definitions were present. Both measured builds passed
the five direct link checks with the interpreter and Rust tools excluded.
No throughput or soak qualification was run. The version cycle, checkpoint
transfer, device association and qualification of new binary pairs remain
on [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
Keep the current installed manager and its matching rollback set. For a
source rollback finish any interrupted operation with the same operator
before reverting the change. Never transplant fixture directories.

## Independent review follow-up

[Review regressions](review.json) compare the first PR build with the
corrected build on the same device. The first build left a partial switch
when an unrelated link blocked final selection, rebuilt lost history under
a fresh default root, accepted a changed legacy entry and rejected an exact
completed retry after a later profile resume. All four cases were reproduced
before the fix. The test changes only disposable copies.

The corrected operator checks for a foreign pending link before preparing
either journal. A first publication requires the original completed
initialization and matching initial deployment. The v28 package has an
additional derived control entry outside its file table. The operator checks
the exact legacy header, manifest position, normalized body digest and both
interpreter records as data. It never executes that entry. An already
completed retry permits a later selection receipt only after both stable
journals agree and the current selection matches the target.

Run [the comparison driver](../../../tests/managed_generation/publication_review.py)
with the same arguments and lease as the interrupt test. Use `before` with
the first PR build and `review` with the corrected build. The corrected
build also repeated the interruption and retained-history tests. The
service runtime did not change. No model was loaded for the review fixes.
