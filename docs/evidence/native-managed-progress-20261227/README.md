# Per-request progress in the managed scheduler · #1616

The controller already has a private sequenced socket for its single model
permit. After sending the permit, it disables further writes. The child
verifies the permit, closes its read direction and hands its remaining
observation direction to the existing model publisher. No additional
listener, helper or interpreter is required. The controller accepts only
the registered process identity, PID namespace, boot, service and two
generation numbers.

Each poll consumes at most eight frames, each with at most 1,024 rows.
Missing, invalid, incomplete, backlogged or stale data interrupts evidence
of a stall. The same work must remain overdue across fresh observations
spanning at least two seconds. The existing phase budgets and grace periods
apply. Admission closes before the fault transaction. The Guardian retains
the CUDA probe requirement across controller replacement. An execution
deadline alone cannot establish a physical device failure.

## L2 checks

* [CPU](cpu.json) includes the parser and detector checks, five prior startup
  cases, and a CPU model peer under a real Guardian. The peer stops sending
  observations. Chat stays available through degradation and recovery on
  the same model. A file wait stays healthy. A later execution stall
  records the expected fingerprint, seals usage, retires the model and
  blocks replacement without a probe. No actual GPU stall was induced.
* The input contract checks both approved capacity fingerprints against the
  v28 reference. The stability gate and journal use synthetic clocks. The
  first complete sample after readiness establishes a baseline. The initial
  self-check cannot count. The ledger rejected both an early report and a
  missing success, then closed the incident without refunding a restart.
  These checks use an injected clock.
* [Wall-clock integration](stability.json) exercised three isolated CPU
  services concurrently for the full ten-minute window. All three used
  the real Guardian, journal and ingress and a model peer. The peer
  signalled one success after an authenticated request. At 590 seconds
  the driver terminated one private writer and suspended a second. The
  healthy writer committed one stability receipt. The other two services
  retained the same model and control roles in `READY_DEGRADED`, with
  frozen recovery, no new journal revision and a second successful Chat.
  The suspended worker never resumed. The controller cannot infer the
  outcome of an arbitrary interrupted write and never retries this report.
  With the journal frozen, stop seals usage but cannot certify durable
  STOPPED. The fixture disposed of each residual Guardian only after all
  its children were gone. These deliberately isolated states are not a
  recovery procedure for a registered installation. An initial fixture
  attempt lacked the kernel's optional task children file. The driver now
  checks direct parentage from procfs and targets the writer via pidfd.
* [Thor](device.json) used production programs, a strict GPU lease, the
  approved rev796 engine and ingress, and a disposable private publication.
  One authenticated Chat completed. The controller still had fresh progress
  after the observation expiry interval. The service closed usage and
  released its locks. [After review](review.json) the corrected Guardian,
  CLI and entry program passed the scoped build, CPU cases and a separate
  one-Chat lease. No registered program or state was replaced. Neither
  lease induced a real GPU hang or exercised the long stability window.

## Reproduce

Build the default native production targets and the separate manual build
in `tests/managed_generation`. Run `managed_progress`, `inputs_contract.py`
with `managed_inputs`, and the existing native journal differential test
`test_stability_closes_incident_without_clearing_budget`. For the CPU peer
use `progress_contract.py`, `exit_contract.py` and `stability_contract.py` with the fixture Guardian,
native ingress, a private executable copy of `session_model` named `peer`,
and a fresh absolute work directory under `.q4t-work` for each run.

Run `owner_contract.py` in `progress` mode under
`gpu_exclusive.py --nvml-session --inherit-lease` with a matched production
CLI and Guardian, approved package, manifest digest and fresh directory.
See [the foreground owner procedure](../native-managed-owner-20261227/README.md).
For source rollback, stop and verify cleanup before reverting the merge on
its first parent. Retain the existing registered manager, state and packages.
