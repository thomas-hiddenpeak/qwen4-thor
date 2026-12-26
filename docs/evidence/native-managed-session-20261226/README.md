# Native Guardian grants and managed model replacement

[Issue #1596](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1596)
covers a C++ controller session, the existing Guardian event loop and
its native v28 writer. The private test launcher supplies two qualified-shape
profiles, private state, rotating policies and a preflight callback. The
profiles are test inputs. No release qualification or deployment was inferred
from them. Python prepares and observes the test from outside the service.

## Result on Thor

* [CPU cases](cpu.json) exercised a planned replacement and three failures
  after durable child registration. Operator stop, a recovery marker on
  the disposable lease and a changed policy all produced zero model execs.
  Both generations rejected conflicting host, port, context length, profile
  and policy before spawning. The CPU peer implements synthetic Chat with
  real policy administration and usage accounting.
* [Business](business.json) used two sequential launches of the source-built
  engine in one [exclusive lease](lease.json). Each generation performed one
  schema self-check with 209 input and six output tokens and served one
  customer request. Both returned 42 with 87 tokens. An invalid key returned
  HTTP 401. Customer totals survived replacement, with one settled request
  for each customer. Restoring usage replaces the temporary bootstrap totals.
  The controller, gateway and ingress stayed in place. The second generation
  was bound 37.006 seconds after the replacement request, within the original
  60-second conservative quota window. This is an observed interval for
  this private run. No service-level latency guarantee follows from it.
* [Cleanup](cleanup.json) shows two graceful shutdowns, zero requests in
  flight, 1,606 startup reservations freed per generation and zero remaining
  charged, live, pending or unknown bytes. All 76 NVML queries completed.
  Durable intent ended at STOPPED with no active roles.
* [Device](device.json) records the separate production executables, five
  direct ELF checks, 29 activation contracts and read-only checks of the
  installed rev796 pair. The 42 files and links checked were unchanged.
  The manual Guardian differs from the production Guardian. Only the manual
  target accepts the test launch configuration and runs the test controller.
  Production rejected both test dispatches and an incomplete exec request.
  All three Python drivers reject optimized mode before starting any work.
  Two early fixture build failures required an include path and the correct
  policy publisher return type.

## Stop during a serving tick

[Independent review](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1597#pullrequestreview-6512533322)
identified a race after the initial two-generation run. With the original
session, a durable stop interrupted a serving tick, admission withdrawal
or a drain heartbeat and skipped the seal in all three CPU reproductions.
The fix lets an already committed controller finish sealing when signaled.
Only advisory messages can be omitted. New grants and all lifecycle
transactions still require a live authority.

[The follow-up](stop.json) keeps the initial failures and uses the corrected
manual Guardian. All three CPU timings now seal exactly one customer request.
One further GPU start, one schema check and one customer Chat exercised a
stop inside the serving tick. The 87-token settlement survived. All 38 NVML
queries completed and the second lease was released. The engine, ingress
and three other production binaries were byte-identical across these builds.
The first two-generation run identifies the earlier manual Guardian, while
the CPU cases and stop follow-up identify the revised one.

## Reproduce

Run the offline verifier with
PYTHONDONTWRITEBYTECODE=1 python3 -IB docs/evidence/native-managed-session-20261226/verify.py
from the repository root. For the manual cases, use a fresh private directory
and an ordinary non-root account. Build the production tree with the project
settings and run the strict link target first. Point BIN at that build.
The model path is the approved read-only Flash-Next directory. The CPU fixture
uses the peer built below. Never pass a production model as the CPU peer.

~~~sh
umask 077
work=$(mktemp -d .q4t-work/managed-session-XXXXXXXX)
cmake -S tests/managed_generation -B "$work/test" \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=g++-14
cmake --build "$work/test" --target q4t_guardian session_model generation_contracts --parallel 8
install -m755 "$work/test/session_model" "$work/peer"
install -m755 "$BIN/q4t" "$work/q4t"
install -m755 "$BIN/q4t-ingress" "$work/q4t-ingress"
python3 -IB tests/managed_generation/contract.py \
  "$work/test/generation_contracts" "$BIN" "$work"
python3 -IB tests/managed_generation/session_contract.py \
  "$work/test/q4t-guardian" "$work/q4t-ingress" "$work/peer" "$work/cpu"
timeout -k 50 668 python3 -IB tools/evalscope/gpu_exclusive.py \
  --output "$work/lease" --nvml-session --inherit-lease -- \
  python3 -IBu tests/managed_generation/session_contract.py \
  "$work/test/q4t-guardian" "$work/q4t-ingress" "$work/q4t" "$work/real" \
  "$BIN/generated/q4t/server/chat_protocol_identity.h" "$MODEL"
~~~

For the separate stop case use another empty lease directory, pass
\`--stop-tick\` as the first argument of \`session_contract.py\` and use a
fresh result directory. This mode performs one launch. Keep the raw state, logs and client credentials private. A no-libpython
sample covers only the observed processes at the two ready checkpoints.
The deployment owner still has to validate the selected package, device
and resource admission, ongoing health decisions, failover and rollback.
Reverting this source change leaves the installed service untouched.
