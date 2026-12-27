# C++ hosted shell candidate on Thor

[Issue #1651](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1651) is part of
the [C/C++ release](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
Configure a separate build with `-DQ4T_EXPERIMENTAL_NATIVE_SHELL=ON` in addition
to the documented engine flags. The candidate links the C++ implementation in
place of the two JavaScript assets. It uses no host shell, subprocess commands
or script fallback. The default build still expects the verified just-bash
asset. Reconfigure with the option off in a separate build to return to the
previous implementation. The installed rev796 pair is unchanged.

## Contract

The disposable exec worker installs the document sandbox before parsing the
snapshot. It resolves all paths in memory. Each command string starts in
`/mnt/data` with fresh variables. Strings in one action share the virtual
files. Skills are read-only and `/tmp` is transient. The worker only requests
text from the parent through the existing resource protocol. The parent
checks tenant, allowlist, opaque handle, deadline and response size.

The parser builds a command tree before expansion. Redirects and pipeline
intermediates stay inside the worker. It sends bounded output after a completed
outer statement and waits for each acknowledgement. A rejected frame,
malformed input or exhausted hard limit discards the action. A command timeout
reports a timeout outcome, continues with the next command and suppresses
writeback for the action. The parent remains responsible for final validation
and commit. The child keeps the existing address-space ceiling and additionally
caps growth at 224 MiB. This is a process bound. It does not reproduce the
old interpreter's internal allocation accounting.

## What ran

[Native](host-native.txt) and [legacy](host-legacy.txt) host binaries each passed
49 selected cases without a sidecar, including the opposite expectations for
tool availability. [Worker observations](host.json) compare the assembled
candidate to the previous engine beside the pinned runtime. The first prototype
omitted the parent acknowledgement. The first comparison then exposed differences
in creating parent directories and reporting read-only paths. Among 59 grouped
scenarios ten initially differed. Another 25 combinations caught seven more
differences, including read position in a loop, local variables and exit after
partial output. The fixes were rerun with the complete bounded set.

Review found that early exit could skip a redirect or escape command
substitution, that some options were ignored and that stderr could consume
the final stdout budget. Regression cases exercise both streaming and final
output, including in-place edits, word matching and UTF-8 at the limit.
The next review found lost output across loop transfers and ignored earlier
expressions in sed and grep. A further 26 comparisons check both modes.
The pinned virtual sed accepts `-i.bak` but creates no backup. The candidate
matches this behavior. Do not rely on a suffix to preserve the input.
The next scope check caught a transfer from a command substitution into its
caller. Each interpreter now tracks its own loops. A transfer outside a loop
is a no-op, including in a child of an active parent loop. Repeated transfers
in a loop condition still consume the iteration budget.

The revised set has 153 matching full results across all 23 offline commands,
shell constructs, file changes, timeouts and resource reads. Eleven differences
are checked explicitly. The help heading identifies q4t. In both output modes
the candidate keeps redirected function output in the file on exit. It also
keeps captured text and pipeline input private on break or continue, even
when the caller is in a loop. The reference exposes that text on stdout in
these ten checks. Another 22 inputs verify rejection and cancellation.
This sample does not establish
equivalence for all builtin commands, option combinations, regular expressions
or resource accounting. In particular, the current candidate has a smaller
builtins list and uses libc regular expressions. These gaps keep the default
switch and release qualification open. Never run untrusted input outside the
worker to compensate for a missing command.

Packaging initially rejected a group-writable staging parent. A fresh export
under an owner-only directory passed with the same guard. The first GPU run
[stopped on a lease conflict](interrupted.json) with the concurrently scheduled
CPU host test. No GPU context was reported for that test. The [isolated rerun](first-business.json)
on the same engine, the [first](second-business.json) and
[second revisions](third-business.json) and the
[final candidate](business.json) each used one model start and completed
19 shell-related HTTP exchanges and Chat. The final run kept a child break
inside a command substitution. A redirected loop with its own early break
and two successive in-place substitutions produced the single byte `X`.
A leaked value or duplicate append would leave extra bytes.
Direct execution, programmatic dispatch, retrieval and
resume, forged result denial, tenant isolation, cancellation and exactly one
write were checked. A test-only gateway token authenticated loopback requests.
The native gateway, client SDKs, provider services, performance and upgrade
were outside this L2 check. All five runs exited and released their leases.

## Reproduction

Use the recorded revision. `PREVIOUS` names the trusted comparison executable
with its pinned runtime. `ENGINE` names the candidate without the sidecar.
The device driver expects a previously registered machine, reads its model
location, and creates a private test store. Never publish that store, the test
credentials, or raw traffic. Run the host checks outside the GPU lease window.

```bash
python3 -IB docs/evidence/native-shell-20261227/verify.py
python3 -IB tests/managed_generation/shell_contract.py "$PREVIOUS" "$ENGINE" .q4t-work/shell-comparison.json
python3 -IB tools/evalscope/gpu_exclusive.py --output .q4t-work/shell-lease --inherit-lease --nvml-session -- \
  python3 -IB docs/evidence/native-shell-20261227/device.py "$ENGINE" .q4t-work/shell-comparison.json .q4t-work/shell-run
```
