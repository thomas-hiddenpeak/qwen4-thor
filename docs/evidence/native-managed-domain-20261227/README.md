# A separate resource group for the managed owner · #1618

The administrator enters the installation's outer leaf and drops privileges.
The native entry program executes a pinned engine. The foreground owner
records the exact public resource binding in its dispatch. The Guardian
identifies the owner and its own receipt, checks the digest, and enters
the service leaf before launching children. Only the current process can
move itself. The controller uses the same binding for admission, live
capacity decisions and health reporting.

This mode applies per launch to an independent v2 resource installation
with an existing process-mode v28 publication. It does not enroll a device,
move an arbitrary PID, cap all physical memory or prove cleanup after loss
of the original owner. Revoking admission must still allow an operator to
drain the existing model. Original-owner cleanup validates an empty service
leaf and the original kernel objects even after admission is revoked.

## Scoped L2 evidence on Thor

* [Foreground](run.json) contains the production programs, seven original
  entry tests and 20 custody fixtures. A real approved engine and ingress
  ran under a private service identity. The driver checked the six process
  identities, dropped credentials, group membership and journal binding.
  Wrong digest, missing binding, resume of a stopped service, a direct
  request outside the outer leaf and a revoked installation were refused.
  Two authenticated Chat requests completed on the same model, before
  and after revocation. The driver also exercised the unbound process-mode
  owner with an occupied backend and stopped it before any model start.
* [First resume](early.json) reached the Guardian's first ready observation.
  The immediate outer readiness assertion failed. The supervisor samples
  every half second. The test now waits up to three seconds, pins the
  outer PID and checks readiness on both sockets and all six PIDs again.
  The first failure is retained. The foreground driver predates this
  stronger two-socket assertion and the added resume selector.
* [Resume](resume.json) used the same production programs, a synthetic
  retired prior-boot dispatch and real current resources. The durable
  clock shows over 30 seconds between charges. The second charge launched
  one model and served one authenticated Chat. No reboot or orphan
  retirement was attempted. Each run used a strict inherited GPU lease.
  All temporary groups were empty before removal. Installation history
  was retained. The 42 registered paths on the device were unchanged.

## Review correction

A sample can remain fresh for two seconds after withdrawal. An entry
refusal by itself could also be due to instance contention. The controller
now pins the approved public file when preparing a launch. Admission and
the final pre-exec check verify the original path, inode and metadata and
require the sample to remain current. Existing traffic has no synchronous
file checks on its serving loop.

[Final build](review.json) includes 30 launch guard cases and two real
CPU cgroup checks. With a still-fresh sample, both replacement by identical
bytes and withdrawal of admission rejected the held pin. These checks
exercise the pin independently of the existing simulated pre-exec barrier.
The final build also repeated the foreground Thor case, including both
Chat replies, revoked admission, two control sockets and empty-leaf cleanup.
The prior resume evidence covers the original resource wiring.

## Reproduction and rollback

Use the [operator instructions](../../SERVE_ACCESS.md#托管服务的独立资源组)
and a separately built, matched native program directory. The manual test
requires trusted administrator access for a new empty group. Run
`tests/native_service_host/resource_entry_device.py` on the program
directory as administrator. Use the existing custody and launch guard fixtures.
Build `resource_permit_contracts` in `tests/native_service_host` and pass
its absolute path to `resource_permit_device.py` as administrator. Under
`gpu_exclusive.py --nvml-session --inherit-lease`, invoke
`tests/managed_generation/domain_contract.py` with the native CLI path,
approved package, manifest SHA-256, new work directory and `run` or `resume`.
The test bridge transfers the lease across sudo. The service itself
executes only its native binaries for these roles. Verification with
`python3 -IB verify.py` reads sanitized evidence only.

Stop first and verify both groups are empty. Retain the original installation
and journals. Revert the merge against its first parent for source rollback.
The registered service still uses its approved manager and packages.
