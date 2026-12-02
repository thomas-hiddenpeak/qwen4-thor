# OpenAI SDK type-derived contract

The item, Realtime, Live, Decisions, Responses multi-agent, Managed Agents,
Evals, ChatKit session and thread, automation and invocation, Vault credential, and hosted environment type graphs in
`src/server/contracts/` are generated from the official OpenAI Node SDK
**7.47.0** declarations. Each graph records its source paths and SHA-256
digests. The SDK uses the Apache-2.0 license. [Original license](LICENSE)

q4t's extractor and native validator are original project code. TypeScript
**5.9.3** is a development-only compiler used by the extractor; it is not
linked, copied into the native service, or required to build the checked-in
contract. Runtime generation, tools, media and state semantics remain q4t's
own implementations; this declaration does not claim those APIs are complete.

The hosted template field sizes supplement the SDK types with facts extracted
from the frozen OpenAI HTTP specification. The extractor records the upstream
commit and content digest. [OpenAPI source](https://github.com/openai/openai-openapi/blob/926a7b8133226630bac025350e84b0ca5c31d45a/openapi.json)

The self-hosted ChatKit endpoint follows the request and event shapes of the upstream Python SDK. q4t implements this protocol in C++. [ChatKit server and types at the reviewed revision](https://github.com/openai/chatkit-python/tree/dacc133c280b39b9334d06ea73f0f1c199e59927/chatkit)

The browser output schema is generated from the reviewed chatkit-python revision with Pydantic 2.13.4. The extractor removes descriptive metadata, requires discriminators on wire objects, and records the input digests. The checked-in schema is used to build public declarations. [Upstream license](../openai-chatkit-python/LICENSE)

The browser input graph is generated from the same reviewed revision. The native validator and the published request schema both use this graph. Regeneration uses Pydantic 2.13.4. The native service loads the compiled declarations. [Input extractor](../../../tools/serve_responses/extract_chatkit_browser_input.py)
