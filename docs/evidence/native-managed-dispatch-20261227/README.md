# Retain the supervisor through interrupted dispatch · #1622

A failed fork or a failure to pin a new Guardian can occur after charging
the outer ticket. Previously the owner exited and lost its ability to
account for the child. The original owner now reaps any child, checks that
no new role generation appeared, verifies the original locks and deployment
and retires the spent attempt. A missed bootstrap cannot be resent. Another
start needs a fresh ticket under the existing cooldown and protection policy.

The owner keeps control available while an identified journal lock is
contended. A malformed journal, changed identity or failed write cannot
authorize another start. Operators must confirm durable stop separately
from a request to stop.

## Scoped L2 on Thor

* [CPU](cpu.json) covers 26 custody fixtures. A test-only linked wrapper
  returns EAGAIN from fork or denies the read needed to pin a new child.
  Both variants encounter each writer lock. The same owner finishes
  retirement after release. The next immediate attempt hits cooldown.
  A stop during the no-child path persists after writer recovery. An
  unexplained new generation blocks retirement even after that generation
  has retired. Twelve offline histories, five interrupted writes and
  fourteen bound histories retain the previous outcomes.
* [Device](device.json) uses the production programs and an isolated
  publication of the approved package. The fixture temporarily holds the
  backend port so the first Guardian cannot launch a model. After verifying
  its identity, the fixture kills only that test Guardian while holding
  the outer writer lock. The original owner reports PROTECTED twice while
  the first ticket stays intact. After release, the next charged attempt
  starts the second controller and gateway and the first model. The test
  checks the interval between charges, one authenticated Chat, usage sealing,
  durable stop, four released locks and the unchanged registered deployment.
  No production fork failure was injected on the GPU path.

Recheck the receipts offline with
`python3 -IB docs/evidence/native-managed-dispatch-20261227/verify.py`.
The CPU driver is `tests/native_service_host/custody_contract.py` with the
associated linked custody fixture. The live driver is
`tests/managed_generation/owner_contract.py` in `retire-writer` mode with a
fresh private directory and an inherited exclusive GPU lease. No deployment
or performance qualification is implied. After confirmed stop, revert the
merge against its first parent to restore the previous source behavior.
