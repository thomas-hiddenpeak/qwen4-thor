# Managed core health and admission on Thor

Issue #1602, L2 on 2026-12-26. After the Guardian commits a generation, the
C++ session checks the owned operations listener. It reads /healthz and then
/readyz with a shared 1.5 second deadline every two seconds. The existing
startup checks establish initial readiness. Both probes must complete, meet
their HTTP and JSON contracts and match the process and listener. The reader
uses nonblocking sockets, checks EOF, bounds the body at 8 KiB and advances
with the controller heartbeat. Only the health reader opts into parsing 503.

## Results

* The CPU peer, real Guardian loop, v28 journal and native gateway returned
  HTTP 503 for memory pressure, a contradictory health status, duplicate
  keys, trailing data, truncated JSON and a stalled socket. In each case
  the same model, controller and gateway resumed admission after a healthy
  pair of observations. The public Chat after all six returned 42.
* Two further CPU runs injected explicit unhealthy 503 responses. The
  controller distinguished PLE from CUDA using the original gpu_healthy
  contract. Each remained closed after the peer switched back to healthy.
  Both sealed usage on stop. A fourth case stopped during a stalled request.
  No real device or model failure was induced.
* The seven prior session cases passed, including three signal timings.
  The 29 existing activation scenarios passed. A separate 503 with a
  valid Chat body failed the paid self-check after one POST. The gateway
  suite passed 73 HTTP requests. All five production ELF checks passed.
* The isolated real run used one new model generation under a strict
  inherited GPU lease. The private check used 209 prompt and 6 completion
  tokens. The real operations endpoints returned a valid pair. The public
  request returned 42 with 87 tokens settled. All 1,606 startup reservations
  were freed. No CUDA allocations, in-flight requests or lease remained.
  All 39 NVML queries completed.

The manual Guardian uses the existing test launcher with independent private
state. Production model and ingress binaries match the build receipt. The
fixture Guardian has a separate digest. The installed rev796 registration
remained STOPPED. No deployed program was replaced. The owning controller
must still consume explicit faults and enforce recovery policy and device
checks. This test exercises no restart or production launcher integration.

## Review correction

Review found an invalid readiness response could reopen admission. The
initial build bd9f2f0dd reproduced open, closed, open with a contradictory
extra field. The corrected observer requires exactly status, live and ready,
and rejects unknown states. The same sequence now produces open, closed,
unknown, open. Only a subsequent valid observation reopens the same
generation. A 503 with an unknown state also remains unknown.

The [post-review receipt](review.json) separates the final build and its
seven session regressions and four observer cases from the initial build.
The final observer handled eight temporary inputs, including two consecutive
failures before recovery. Direct links and the installed status were checked
again. The GPU result above belongs to bd9f2f0dd. The correction narrows
malformed readiness handling. The original gateway already required the
exact healthy triple on the same model. No second model was launched.

## Reproduction

Build tests/managed_generation separately under .q4t-work with GCC 14,
CMake Release and the test targets q4t_guardian, session_model and
generation_contracts. Install the test CPU model as peer in that scratch
directory. Use the production q4t-ingress from the matching build. Use a
fresh output directory for each run.

```bash
python3 -IBu tests/managed_generation/session_contract.py --observe-health \
  "$fixture/q4t-guardian" "$bin/q4t-ingress" "$scratch/peer" "$scratch/watch"
```

Omit the option and choose another output for the seven baseline cases.
Use contract.py with generation_contracts, the production binary directory
and a private working directory for the activation tests. Use the existing
[session setup](../native-managed-session-20261226/README.md) and
[gateway checks](../native-managed-input-20261226/README.md) for their
prerequisites. The real form requires the development GPU lease around the
whole driver, private state and a read-only model.

```bash
python3 -IB tools/evalscope/gpu_exclusive.py --output "$scratch/lease" \
  --nvml-session --inherit-lease -- python3 -IBu \
  tests/managed_generation/session_contract.py --observe-health \
  "$fixture/q4t-guardian" "$bin/q4t-ingress" "$bin/q4t" "$scratch/real" \
  "$build/generated/q4t/server/chat_protocol_identity.h" "$model"
```

Run verify.py in this directory to check the redacted records offline.
Revert the source change to roll back. No deployment transaction is needed.
