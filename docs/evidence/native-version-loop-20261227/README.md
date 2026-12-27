# Native version recovery and stopped transfers

[Issue #1630](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1630)
covers one verified switch per existing registered v28 cycle. See the
[operator guide](../../SERVE_ACCESS.md#源码版版本周期核验) for the commands.
The reference installation remains on the paired rev796 manager. No service
pointer, boot policy, device registration, model or repair cycle was changed.

## Thor L2 results

* [Initial runs](initial.json) retain both failures. The first fixture created
  a release file with the wrong permissions. Publication refused it before
  any model launch. With umask 077 both models served Chat and both version
  faults were recorded, but the second exit reused an expired quota handoff
  window. Its usage record remained active. The Guardian now resets that
  window only after all old tickets have retired and a replacement is prepared.
* [Gateway faults](gateway.json) exercise the fix with a new private service.
  SIGSEGV to the pinned gateway on the primary caused retirement, a successful
  CUDA probe, a durable debit, profile migration and a complete switch to the
  qualified fallback. The second verified gateway fault protected the cycle.
  Both exits sealed usage. The second generation inherited the first snapshot.
  The roles and inheritance fields come from the retained journals.
* [Model and controller faults](device.json) exercise the later build, which
  also forwards the model parent's wait result, checks it against the
  Guardian's pidfd and keeps a verified exit pending across writer loss.
  The primary model received SIGSEGV. After recovery the fallback controller
  received SIGSEGV. Both exits left an incomplete usage window, so the next
  generation did not inherit a snapshot. The version journal retained both
  faults and denied a further launch. An active usage record here means
  unsealed accounting. All core role slots were empty after stop.
* Both successful runs checked the actual engine executable, the native
  processes, a rejected revoked key and a current key returning HTTP 200,
  42 and 87 tokens on each payload. Killing only the version writer produced
  degraded readiness and the same serving model while the writer recovered.
  During takeover no sampled pending state admitted traffic. All three new
  generations reached 2 before confirmation. Each run used two real model
  starts and two CUDA probes. Probes and journals cannot issue role grants.
* [Publication and rollback](transfer.json) used the gateway build. Nine
  process interruptions, six invalid requests, three root changes and exact
  retries preserved a terminal record and a pending debit. The prior reader
  checked both registration files, transfer receipts, stored outcomes, selected
  profile and current journal. Six admission projections and 39 denials were
  checked independently. This group used no model starts. The subsequent
  runtime changes did not change the stopped transfer algorithm.
* [Host checks](cpu.json) cover the model and controller build. They compare version
  decisions and three staged writes to the prior contract, including torn
  stages, duplicate delivery, stale generations and missing proof. They also
  cover deployment and profile selection. Each build passed five direct ELF
  checks. The model and controller build read the original installation without changing the
  42 installation checks or 25 version paths. It found revision 327, 18
  registrations, the primary selected and STOPPED intent.

In runtime records each stage lists the state, model, controller and gateway
generations, business readiness, selected payload, pending switch, protection,
probe count and writer availability. Lease evidence includes cleanup and NVML
query counts. Polling cannot exclude interference between samples.

## Independent review follow-up

[Combined regression](review.json) uses another private installation with
two real registrations. An unknown target cycle occupied one generation
directory with the original operator and zero with the corrected operator.
The tested runtime from device.json repeated the model and controller faults.
The first operator refused the resulting stopped, unsealed state. The revised
operator published the retained root and rolled back with no change to client
usage, credentials, limits, core or outer history. Both operations replayed
exactly. The old terminal state still blocked a start. A separate fixture
refused running intent, missing fault history, a live usage owner and a
generation mismatch before allocating a generation. The changes after
device.json concern stopped transfer only. Both sets of executable digests
are recorded. The final operator rechecked the unchanged installed files.

Core quarantine takes precedence over version attribution. Two consecutive
model crashes can therefore block recovery in the core ledger without
writing a terminal version event. The real fault sequences here were gateway
then gateway and model then controller. No double-model case is claimed.

[Early gateway regression](early.json) uses synthetic retired grants under
the same stopped operator. The first model crashed with an unsealed window.
The next gateway failed before a second model grant. The previous operator
refused the valid transfer. The revised operator rejected a mismatched gateway
generation and then preserved both the original usage and terminal protection
through publication and rollback with matching generations. The final change
is confined to stopped accounting checks. No model was started in this case.

[Failures during model loading](loading.json) cover two synthetic histories
with a retired model or controller on the primary and a failed controller on
the fallback. All three replacement grants reached generation 2 before a new
usage window began. The previous operator rejected both valid histories.
The revised operator kept generation-1 usage unchanged across publication
and rollback. Each case rejected a mismatched terminal generation, an absent
terminal fault and a completed takeover paired with stale usage. Neither
fixture loaded a model. The first attempt used the ledger's logical deadline
as a system monotonic timestamp. The ledger correctly denied a grant during
cooldown. The failed fixture is retained and its synthetic ticket retired.
The rerun converted the deadline without changing the production cooldown.
The final operator also matched the original installation and version snapshots.

## Reproduction and rollback

Use an independent native build on Thor. Run the selection and deployment
contracts with their host adapters. Run `tests/native_service_host/version_contract.py`
with the same selection adapter. For a private device run, supply a JSON array
of the two independently qualified registration objects in primary and reverse
order. Retain their original package, decision and profile files. Run
`tests/managed_generation/version_loop.py` with the absolute q4t path, a new
private directory under `.q4t-work`, that input file and `business`, `model`
or `transfer`. For transfer, compile `tests/managed_generation/publication_cut.cpp`
as `cut.so` in the private parent directory. Only the disposable operator
process receives this test library. Run each group under
`tools/evalscope/gpu_exclusive.py --output DIR --nvml-session --inherit-lease --`
and disable core dumps for deliberate signal tests. To reproduce review
coverage, run `tests/managed_generation/version_handoff.py` with the pre-fix
binary, scratch directory, registration input, fixed binary and `handoff` or
`guards`. For `early` use the review and early builds. Run `loading` and
`controllers` with the early and loading builds. Use the same
exclusive driver and permissions. The fixture uses the old
writer for initial registrations and reference states. The live control
path invokes only the native executables. No private input is included here.
Verify the redacted evidence offline with `python3 -IB docs/evidence/native-version-loop-20261227/verify.py`.

Stop and confirm cleanup before changing managers. Complete any interrupted
publication with the original request and program. Retain the original paired
manager, both payloads, the matching installation and all journal files for
rollback. A source revert alone cannot refund a debit. This change does not
issue new repair cycles, qualify additional pairs, register a production
release or establish system-wide dependency removal. No maintenance window,
soak, performance comparison or new client coverage was involved.
