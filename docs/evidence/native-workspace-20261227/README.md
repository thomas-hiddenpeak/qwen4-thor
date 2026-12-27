# Hosted Python and programmatic tools on Thor

[Issue #1649](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1649) changes the source build.
The Python worker uses CPython 3.12 for submitted programs, including grading
functions. It imports a fixed set of standard library modules before the kernel
filter. C++ parses the request after isolation and owns paths, access modes,
quotas, transcripts, grade conversion and file changes. The program worker
uses the QuickJS C API for its environment, tool queue and replay. Only the
submitted program goes to JS_Eval in that worker. Hosted shell is separate
and still executes JavaScript. The C/C++ release remains pending.

## Evidence

- [Host checks](host.json) bind the protocol inputs, four engine programs and
  seven management programs to the assembly. The engine has no direct libpython
  dependency. Building the engine with Python and rustc command traps, exporting
  the four programs, assembling and verifying them left the traps untouched.
  Neither manifest grants permission to deploy. [73 selected tests](host-tests.txt)
  and 42 inventory mutations passed.
- [Worker comparisons](../../../tests/managed_generation/workspace_contract.py)
  use the earlier [engine](../native-sip-audio-20261227/host.json) and the assembled
  engine. The two workers matched in 50 cases. The candidate rejected five
  malformed snapshots. A first fixture expected Path.touch to create a file.
  Both workers denied this operation. We retained the denial and used exclusive
  open for the deletion case. The first UTF-8 test found a real difference
  with a Latin-1 coding comment. Compiling the decoded Unicode source fixed it.
- Independent review caught a possible write to the wrong virtual path. The
  first candidate truncated an existing file for a double-slash root. The
  fixed candidate preserves the distinct root and denies the write. It also
  preserves the builtins dictionary, path and mode errors and inferred
  function names, including a replay with those names as arguments.
- [One GPU lease on the final candidate](business.json) covered a direct loopback engine, an empty
  executable search path and two test tenants. The model used JavaScript to
  invoke Python and returned a random uploaded value. The workflow checks the
  stored response and parsed SSE event sequence, foreign access denial, private
  policy fields, and a single committed byte after continuation. The raw SSE
  encodings differ. Chat returned 42. The process exited cleanly and both ports
  were free. The installed pair remained rev796 with STOPPED intent. The first
  candidate passed the same workflow before review. Its [lease](first-business.json)
  remains separate and does not qualify the fixed binary.

Run `python3 -IB docs/evidence/native-workspace-20261227/verify.py` to check
the receipts at the recorded revision. To reproduce on a prepared Thor, use
absolute paths to trusted engines. The [device driver](device.py) accepts the
engine, comparison report and a fresh private directory. It reads the registered
model path. Keep credentials, raw responses and logs private.

```bash
python3 -IB tests/managed_generation/workspace_contract.py "$PREVIOUS" "$ENGINE" .q4t-work/worker-cases.json
python3 -IB tools/evalscope/gpu_exclusive.py --output .q4t-work/workspace-lease --inherit-lease --nvml-session -- \
  python3 -IB docs/evidence/native-workspace-20261227/device.py "$ENGINE" .q4t-work/worker-cases.json .q4t-work/workspace-run
```

This L2 result covers the changed worker paths. It makes no performance, full
quality, managed failover or dual-package qualification claim. Revert the
source change as a unit to restore the original workers. No data migration.
