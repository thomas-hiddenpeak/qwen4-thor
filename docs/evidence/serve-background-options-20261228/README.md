# Responses background windows on Thor

[Issue #1690](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1690) · L2 source qualification · 2026-12-28

The registered rev798 pair remains stopped and does not accept `background_options`.
The isolated binary was built from the files in `b57d9a05a532f064ec8b540f17648caab5755f2f`.
The build used Release, g++ 14, CUDA 13.3, SM110a and XGrammar.
[Source and artifact hashes](change-validation.json) bind the changed implementation, contracts and tests.
The [lease](lease.json) identifies the executable's environment, memory admission and final resource accounting.
The [HTTP record](http.json) contains the binary and protocol digests. All inputs are synthetic.

## Recheck the records

From the repository root, run `python3 -IB docs/evidence/serve-background-options-20261228/verify.py`.
It reads the [native and schema results](tests.json), [SDK requests](wire.json), lease and HTTP captures offline.
The records omit private paths, keys, unrelated logs and model data.

* Four new cases failed on `6b1e59703` and passed after the implementation.
  The same host binary passed 110 related cases. They include the four new cases, per-client rotation,
  a bounded preference, admission, queued cancellation, rate waits, partial state and restoration.
  The restored job used the original ID, input and shorter deadline. A 12-hour test budget exercised
  both window caps without waiting for either window to elapse.
* The original schema lacked the new field. The first combined run passed the native tests but
  failed one schema check. The earlier SDK inventory also omitted the local `q4t_replay_only`
  extension from its later-field list. All 44 original vectors remain. The 12 focused checks
  include the dedicated receipt restrictions and both HTTP request schemas.
* Four Python and two Node SDKs each produced six HTTP bodies via in-memory transports.
  Only Python 3.55.1 used a named argument. Earlier Python clients used `extra_body` and
  Node used JavaScript request bodies. This does not establish native TypeScript declarations.
* Initial configuration reported unused cache arguments. Removing them produced a clean configuration
  and build. The first device driver invocation lacked the inherited lease descriptor and exited
  before starting a model. Both failures remain identified in the test record.
* The successful lease had 39 completed NVML queries and one model start. Only three generations
  were admitted. The ordinary `2h` and beta `8h` submissions initially returned queued.
  The latter also selected the multi-agent view. A foreground beta `soonest` request completed
  synchronously. All three returned the expected numbers, a single original user item and
  the same result on receipt lookup. Eight malformed requests returned HTTP 400 with their
  field paths. Changing the window or hint on lookup returned HTTP 409 three times.
  The process exited normally and both ports were reusable.

## Repeat only when the implementation or its dependencies change

Run the named native cases from `tests.json` in the Thor host runner. Hold the project's
exclusive NVML lease for the entire device driver, including readiness, HTTP, shutdown and
port checks. Use `--inherit-lease` and pass the inherited descriptor to the owned server.
Use a fresh private object directory and loopback ports. The recorded configuration used
MTP, one sequence, length 8192, prefill 2048, 128 output tokens, eight inflight requests
and two queued requests. Keep the normal admission rules.

Use the eight original bodies and query strings in `summary.invalid`, then the three
`summary.cases` requests with Python 3.55.1 and retries disabled. Use a different
`Idempotency-Key` per create and preserve it for both lookups. For `multi=true` also set
`OpenAI-Beta: responses_multi_agent=v1` on every operation. Poll each ID and read
`input_items` with its original query. POST the original body with `q4t_replay_only=true`,
then repeat the lookup with only `background_options` replaced by `changed`. Cap the stage at
one start, three generations, eight invalid calls, six lookups, 90 polls, three item reads
and 600 seconds. Stop only that process and verify release.

## Delivery boundary

The options select local scheduling. They offer no cloud price, completion guarantee or
additional capacity. Queue hints are transient and restart with the worker. Durable requests
retain their original budget. This run did not exercise a host reboot, full performance,
a two-hour wait, an eight-hour wait or a 24-hour soak. Before enabling the field on a managed
device, qualify both roles together, including ordinary and beta receipts in both directions.
Stop new admissions and finish or explicitly cancel outstanding jobs before moving to a
version without this field. Retain the compatible executable and state snapshot for unresolved
receipts. Never replay an unconfirmed write as a new create.
