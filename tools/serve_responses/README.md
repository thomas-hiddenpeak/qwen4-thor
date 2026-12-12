# Native Responses acceptance and declarations

These development tools do not add runtime dependencies. The native engine
handles Responses and Conversations directly. The pinned OpenAI Node SDK 7.47.0
and TypeScript 5.9.3 inspect and validate the public wire contract.

Regenerate the application type graph in a private workspace, then publish its
reviewed schema and OpenAPI (the source SDK and compiler remain read-only):

```sh
node tools/serve_responses/generate_item_types.mjs \
  .q4t-work/serve-protocol-20261103/sdk \
  .q4t-work/serve-responses-20261108/schema-tool \
  .q4t-work/serve-responses-20261108/application-types.json --api
python3 -B tools/serve_responses/build_contract.py \
  --types docs/evidence/serve-input-tokens-cpu-20261110/application-types.json
python3 -B tools/serve_protocol/build_contract.py
```

The published graph above includes compact and input-token types. The initial
2026-11-08 graph lacks them and cannot regenerate the current schema. New SDK
extractions require review before replacing this source-bound graph.


## Spoken Responses

A client can request a spoken copy of the final assistant message when
`GET /v1/capabilities` reports `responses.audio_output.enabled`. Pass the
q4t extension through the ordinary OpenAI SDK request options.

```python
events = client.responses.create(
    model="qwen3.8-flash-next",
    input="Say hello.",
    stream=True,
    max_output_tokens=1600,
    extra_body={"q4t_audio": {"voice": "Ryan", "format": "pcm16"}},
)
```

Consume `response.audio.delta` as base64-encoded 24 kHz mono signed PCM16
little-endian audio. The deltas concatenate to the same base64 as
`response.q4t_audio.data`. The corresponding `response.audio.transcript.delta`
carries the spoken text. Each stream ends with its own `.done` event after the
native encoder confirms the waveform. A completed response includes its
transcript and SHA-256 in `q4t_audio`. A stored streaming response supports
authenticated replay with `starting_after`.

Text generation and speech codes share `max_output_tokens` and the original
client's rate lease. Tool-only, filtered and budget-incomplete turns carry
their ordinary Responses terminal state. An authorized custom voice uses
`{"id": "…"}` in place of the built-in voice name. Voice consent is checked
again at synthesis.

Both publishers accept `--check`. The graph includes standard SDK input, output,
and event shapes; a structurally valid request still requires its real executor.
Pending executors remain implementation tasks in the master plan. The schema
records reviewed wire adaptations, including SDK-only `output_text`, native error
codes, and official HTTP `usage:null` on active/cancelled responses. A successful
terminal requires actual usage.

`test_contract.py` keeps historical nonconforming wire as negative evidence and
validates new JSON/SSE without filling missing fields. Set
`Q4T_CURRENT_APPLICATION_WIRE` to colon-separated native capture directories and
`Q4T_TEST_OUTPUT_DIR` to a private output directory. `test_background_sdk.mjs`
uses CPU fixtures and kills only its own fixture for recovery. Real model
acceptance must run under the repository's exclusive GPU lease.

Release declarations v3 carry the application schema and a self-contained OpenAPI
document. All packaged OpenAPI references are internal; verification does not
fetch a schema service or need this source tree. SDK-derived type notices remain
in `third_party/licenses/openai-node` and travel with the package.
