# Managed model admission after a private launch

[Issue #1594](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1594)
connects the native controller library to the original generation check,
policy installation and usage recovery. The controller must have a grant
and a healthy, privately started child. It verifies the direct child,
admin peer, listeners, executable, protocol, capacity and launch policy
before the first write. It never retries the Chat after a partial write,
timeout, lost reply or retirement of that generation.

An eligible ordinary client supplies the bootstrap quota. One request
uses exactly the original schema and a 30-second deadline. A typed
refusal has its own result. An incomplete response does not authorize
admission. After a valid check, quota publication and usage recovery may
retry independently without a second model generation or Chat. Only a
confirmed exact restore carries a receipt to shorten the quota wait.
The caller still needs a durable Guardian bind and ready transaction.
The [original contract](../../SERVE_ACCESS_CONTROL_2026-11-09.md)
replaces bootstrap counters with business usage before admission.

## Thor L2 results

* [CPU contracts](device.json) exercised 29 isolated child processes and
  25 single POSTs. The seven valid paths cover ordinary and alternate
  clients, refusal, policy outage, lost restore reply, exact restore and
  the conservative window. The first duplicate-key fixture also affected
  a GET. A distinct fault selector now tests the intended Chat body.
  Four original controller tests passed. The shared HTTP reader also
  passed 73 requests from #1592 and five more under the compatibility
  Guardian with a CPU peer.
* [Business check](business.json) used one source-built engine, the new
  C++ activation code in a test controller, the production gateway role
  and ingress. A test peer supplied Guardian decisions and a synthetic
  profile registry. The 8192-token, single-slot profile used MTP k=3.
  Before admission, during restore and after closure, the gateway returned
  503. A wrong key returned 401. The self-check used 209 input and six
  output tokens. Two different clients each received 42 for 19 + 23
  with a stop finish and 87 tokens. Both counters matched the sealed
  journal. Process mappings sampled on this path contained no libpython.
* [Exclusive GPU lease](lease.json) completed with all 40 NVML queries
  successful. Polling cannot exclude interference between samples.
  [Shutdown](cleanup.json) drained all requests, freed 1606 reservations
  and reported no live, pending or unknown CUDA allocation charges.
  The stopped rev796 installation retained its 42 inspected files and links.

## Reproduce on Thor

Build the production set with the strict link target. Use an independent
development directory for the manual driver. Keep its private test
directory local. The model directory must already exist and stay read-only.
The last command requires exclusive GPU use.

~~~sh
ulimit -c 0
umask 077
work=.q4t-work/generation-check
mkdir -p "$work"
cmake -S tests/managed_generation -B "$work/build" \
  -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_BUILD_TYPE=Release
cmake --build "$work/build" --target generation_contracts --parallel 8
driver="$work/build/generation_contracts"
python3 -IBu tests/managed_generation/contract.py "$driver" "$binaries" "$work"
python3 -IB tools/evalscope/gpu_exclusive.py --output "$work/lease" \
  --nvml-session --inherit-lease -- \
  python3 -IBu tests/managed_generation/business.py "$driver" "$binaries" \
  "$work/business" "$production_build/generated/q4t/server/chat_protocol_identity.h" \
  "$model_directory"
~~~

Use the matching production output directory for the binaries and the
generated header. Verify the recorded receipts independently with
[verify.py](verify.py). No operator secrets, client credentials or
model files are part of these receipts.

## Delivery boundary

The native library is exercised by a manual test controller. The
registered manager still runs its original control path. Model grants,
production supervision, remaining external libraries and the qualified
release and rollback pair are tracked in
[#1491](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1491).
Revert the source change to roll back this step. No deployed files change.
