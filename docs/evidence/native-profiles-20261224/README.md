# Native verification of recovery inputs for #1550

This is a read-only import check for previously accepted v28 packages.
Use an independently trusted manifest digest. The [signed pair receipt](../serve-tool-summary-continuity-20261223/packages.json)
provides the two rev796 pins. The previous registration rev794 is a
separate retained generation. See [the command and limits](../../SERVE_ACCESS.md#源码版恢复资格核验).

| Installed package | Business format | Primary startup bytes | Light startup bytes |
|---|---|---:|---:|
| rev796 primary | v231 | 120783008684 | 114234016052 |
| rev796 fallback | v230 | 120783008684 | 114234016052 |
| rev794 retained | v227 | 120783008684 | 114234016052 |

[Bindings](bindings.json) distinguish the exact manifest, engine, gateway,
registry, policy, capacity qualification decision, two business receipts
and two startup observations. Each pair shares its model and normalized
capabilities. The C++ registry digest matched the original Python contract.
The original profile verifier separately accepted all six records, including
their historical business checks. The new command checks file integrity and
cross-record consistency. It does not reevaluate the original model answers
or authorize another binary. The old mapping of v226 is recognized alongside
v227, v230 and v231. No installed v226 result is claimed.

[Thor](device.json) ran the release build with no service tools in the
candidate directory and an absent PATH. The checked program identities
differ from the registered ones. The CLI did not start a model or change
registration. The existing engine, Guardian and gateway direct ELF checks
passed. [Targeted tests](cases.json) covered 11 host groups including a
committed fixture, real and Unicode inventory parity, 70 rejections, and
success before and after restoring the private copy. Checks included wrong
digests, mismatched executables, permission errors, missing or reused
records and inconsistent capacity, feature, startup, lease and decision
fields. Selected corruptions used recomputed outer file hashes to reach
the inner checks. Five inotify-triggered replacements after the light
record opened were rejected, including replacement of the package root.
All changes were confined to temporary copies. The first copy inherited
group write permission and was correctly rejected before being recreated
with mode 0700.

The first reader rejected all three packages. Both primary package records
exceeded JSON depth 128 inside historical sources and parsed at 192.
Archived subtrees now have a 256-container limit. Retained metadata stays
bounded to 64 levels. Duplicate keys in discarded history still fail.

Run `python3 -IB docs/evidence/native-profiles-20261224/verify.py` to cross-check
the sanitized results. A fresh device check requires the installed package
and original model directory. Keep both immutable. The interactive command
does not persist verification across a later replacement. Preserve the
registered manager and previous service state for rollback. Switching,
migration of pending intentions, budgets and deployment qualification
remain separate work under [#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
