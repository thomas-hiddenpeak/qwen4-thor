# Responses item declaration differential

`sdk_vectors.json` records 679 positive/negative examples checked by the actual
OpenAI Node SDK 7.47.0 declarations and TypeScript 5.9.3. It covers all 33 input,
28 output and 29 conversation union members, plus the ContainerAuto and
ContainerReference hosted shell environments. The graph proposes examples; the
independent compiler evaluates complete JSON literals against SDK declarations.

TypeScript accepts 13 malformed examples at the outer union level because its
excess-property check combines fields from separate members. None satisfies a
concrete declared member. The fixture preserves `union_accepted`, diagnostics,
and all concrete rejection diagnostics. The `accepted` field records the
concrete compiler verdict. The 3,275 concrete assignments establish 98 valid and 581
invalid examples under the SDK declarations. The original failing
634/647 comparison remains in the evidence archive.

The official HTTP `WebSearchToolCall` schema allows a stored call to omit
`action`. The generator reads the pinned OpenAPI and records `http_accepted`
separately for actionless calls. Exactly three cases pass only the HTTP
contract, one in each of input, output and conversation history. The other
676 native expectations agree with the SDK. Twelve explicit negative controls
cover null and unknown actions, unknown status, and missing ID in all three
shapes. [Pinned HTTP schema](https://github.com/openai/openai-openapi/blob/926a7b8133226630bac025350e84b0ca5c31d45a/openapi.json)

This validates JSON type shape, not all API semantics: limits, ownership, tool
correlation, execution, storage and generated content require their own checks.
An incomplete tool history can be stored; generating from that history still
requires the corresponding generation contract.

Regenerate with the development-only tools (outputs belong in `.q4t-work/`):

```bash
node tools/serve_responses/generate_item_types.mjs SDK_DIR TS_DIR GRAPH.json
node tools/serve_responses/item_shape_vectors.mjs SDK_DIR TS_DIR GRAPH.json OUT OPENAPI.json
```

The arguments identify roots containing `node_modules/openai` and
`node_modules/typescript`, and the pinned original HTTP document. Generation
checks both package versions, the source digests and the HTTP document digest.
The service consumes a checked-in graph embedded at build time; Node, the SDK
and TypeScript are not runtime dependencies. The SDK's Apache-2.0 license is
preserved under `third_party/licenses/openai-node/`.
