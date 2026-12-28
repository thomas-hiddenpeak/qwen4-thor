# Responses reasoning input receipts on Thor

[Issue #1694](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1694) covers the source change
at `16ffc5634`. The installed rev798 packages predate this behavior. No production state was changed.

From the repository root run `python3 -IB docs/evidence/serve-input-transformations-20261228/verify.py`.
The verifier reads the captured synthetic responses locally and requires no GPU, SDK or network.
The [validation record](change-validation.json) binds the source and artifacts.

## Checks

* [Host and schema results](tests.json) retain the original missing receipt, the private prefix
  counterexample and a changed creation event before a resume cursor. The final build passed 40
  focused native cases, including the original failures, legacy queues, changed receipts, owner
  isolation and current-turn prompts. The schema rejected the new field before the fix.
  All 13 selected contract checks passed afterwards. The request allowlist did not change.
* [First lease](first.json) records a failed assertion after three successful generations.
  The driver expected a single input for a follow-up. The returned page had eight items. The
  [second lease](lease.json) used the same executable and a copy of the stopped fixture store.
  The original ID, response and all eight inputs matched. The verifier compares the new question,
  previous answer and six original inputs individually against the source records. The second
  process admitted only the remaining `all_turns` control. Both processes exited cleanly.
* [HTTP captures](http.json) include the four creates, keyed lookups, stored responses, SSE
  replays, input pages and an HTTP 400 for submitting the output field. The normal JSON case
  returned 42, the beta multi-agent SSE case 18, the normal SSE follow-up 29 and the beta
  multi-agent JSON control 34. All 88 observed resources and event frames in the create,
  stored response, replay and lookup paths matched their schemas. Input pages are counted
  separately. The two explicit old reasoning items retain input order. Empty reasoning and
  the new turn have no removal entry. Only the authenticated input page retains the old text.
* [SDK observations](wire.json) use four versions of Python and two of Node with local
  transports replaying the four real stored resources and streams. All 24 reads and 24 streams
  retained the projected IDs or the expected omission. Python 3.55.1 decoded typed objects.
  Earlier Python clients returned dictionaries. Node returned JavaScript objects. These checks
  do not establish static TypeScript declarations.

The original exclusive leases used NVML throughout. Both server runs used one slot, MTP,
8192 context tokens, 2048 prefill and at most 128 generated tokens per request. The additional
hop is a process restart over copied fixture state. Host tests cover pre-generation queue
recovery. Cross-version rollout and failback remain a future combined release condition.
No physical restart, live device upgrade, performance comparison or 24-hour run was attempted.
