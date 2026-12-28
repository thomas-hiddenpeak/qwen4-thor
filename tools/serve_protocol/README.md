# SRV-08 合同与固定 JavaScript SDK

> 研发脚本按原路径从[配套工作区](../../docs/DEVELOPMENT_WORKSPACE.md)根目录运行。
> 已签发任务和设备操作使用原版工具与操作目录。临时工作区不能用于签发或登记。

[读取公开历史](../../docs/SDK_METHOD_COMPATIBILITY.md#提交历史游标前的检查)时，配套校验器通过 `x-q4t-approval-alias` 比较 MCP 回执的两个请求标识。
仅用标准校验器时，请自行确认它们相同。会话和 Responses 的消息阶段与自定义工具状态按各自合同核对。

[Responses 函数声明](../../docs/SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)由 `x-q4t-response-tools` 检查。普通与 beta 的创建、计数都用同版源码。校验在私有副本上推断严格模式。工具发现还会核对延迟和被替换的声明。

[Chat 非严格工具参数](../../docs/SDK_METHOD_COMPATIBILITY.md#chat-提交前的工具参数检查)按本轮约束检查。启用后，配套校验器对开放参数使用 `x-q4t-tool-result-schema` 核对局部引用和约束边界。严格函数仍按生成规则检查。更换并行设置或改为 JSON 回答后，需重新校验请求。

[Chat 图片与 PDF 的共享预算](../../docs/evidence/serve-chat-history-media-budgets-20261218/README.md)已通过 L1。显式声明的内联图片和 PDF 按原始字节计入同一个 50,000,000 字节上限。视频展开的展示帧不会重复计入。远程地址、文件 ID 的实际字节数与部署方收紧的额度仍由服务端检查。使用同版 Validator 执行 x-q4t-file-sources。读回时只核对当前页，优先使用 original_content_parts。OpenAPI 联合类型的超额字段位置见 ValidationError.context。

使用 `load_validators()["response_compact"]` 检查压缩请求。[旧版 MCP 字符串错误](../../docs/evidence/serve-sealed-mcp-input-20261217/README.md)只有在失败调用之后还有带密文的压缩条目时才能恢复。保留原始输入，勿把合成密文用于续答。

检查[会话创建和追加](../../docs/evidence/serve-conversation-batch-results-20261217/README.md)可用 `conversation_create` 和 `conversation_items_create`。有完整历史或原始调用记录时再用 `validate_stored_results`。返回 `False` 表示仍需原生服务解析，历史未知时请勿传入空列表。

[Responses 创建与计数](../../docs/evidence/serve-responses-generation-graph-20261217/README.md#使用)可用 `load_validators()` 返回的 `responses` 和 `input_tokens` 检查。`x-q4t-response-tools` 核对内联声明、命名空间、动态选择及[直接工具结果配对](../../docs/evidence/serve-inline-tool-pairing-20261217/README.md)。直接函数的字符串结果按[调用时的约束](../../docs/evidence/serve-inline-output-values-20261217/README.md)检查。已存或跨程序历史由服务端解析。

[生成结构校验](../../docs/evidence/serve-nested-chat-fields-20261217/README.md)中的 `x-q4t-generation-schema` 核对当前回答或严格函数自己的引用、必填字段、长度、嵌套深度和枚举总量。普通 JSON Schema 库会忽略此扩展。

[生成请求检查](../../docs/evidence/serve-candidate-inputs-20261217/README.md)需要同版声明和配套校验器。`x-q4t-tool-selection` 对照本轮声明，`x-q4t-distinct-token-ids` 按十进制值去重，`x-q4t-completion-candidates` 计算整批候选总数。

`x-q4t-audio-items` 用于[音频输入和存储页](../../docs/evidence/serve-chat-audio-contract-20261217/README.md)。同一请求最多 8 段，共享 25 MiB 源数据上限。用配套校验器检查跨消息数量、编码和容器头。

比较 Chat 和预检的[嵌套消息及工具历史](../../docs/evidence/serve-nested-presence-review-20261217/README.md)时，可按案例查看原生错误路径和五份声明的判定。

配套校验器用 `x-q4t-stored-projection` 核对[原始分段与消息展示内容](../../docs/evidence/serve-stored-projection-20261216/README.md)。

`x-q4t-video-timeline` 和 `x-q4t-visual-items` 在配套校验器中检查帧时间戳及视觉来源总数。见[使用示例与五个入口对照](../../docs/evidence/serve-chat-video-contract-20261216/README.md)。

保存 Responses 或 Realtime 模板时，按[声明与校验用法](../../docs/evidence/serve-realtime-prompt-contract-20261216/README.md)核对变量替换、消息分段和检索结果。

控制字段按整串校验，普通正文和 JSON 参数允许保留末尾换行。模型标签还需核对 UTF-8 字节数及部署别名。[请求边界与模板对照](../../docs/evidence/serve-wire-string-boundaries-20261216/README.md)保留旧声明差异及原生提示。

`x-q4t-assistant-history` 在配套校验器中核对推理别名和原文引用。使用与声明同一提交的 `check_contract.py`，按[用法与七个入口对照](../../docs/evidence/serve-assistant-history-relations-20261216/README.md)区分提交消息和已存记录。

生成请求声明时，工具会核对已存 Chat 共用的应用定义，再生成 OpenAPI。应用定义需要更新时，使用仓库内固定 SDK 类型图复核。若应用声明还有无关差异，先按[应用构建说明](../serve_responses/README.md)核对来源。`--check` 只读。[分页与回归验证](../../docs/evidence/serve-stored-chat-association-20261216/README.md)

在仓库根目录运行 `python3 -IB tools/serve_protocol/build_contract.py --check-semantics` 可单独核对输入规则和来源指纹。声明改动使用 `--check`。开发环境按 `requirements-schema.txt` 安装测试依赖后，可用 `python3 -B -m unittest tools.serve_protocol.test_history_association` 核对同步历史。普通校验器会忽略跨消息关联和无 ID 参数的扩展规则，线上可用原生 Chat 预检。[示例与边界](../../docs/evidence/serve-chat-history-presence-20261216/README.md)

启用 Chat 审核时，Python 和 Node 客户端在返回结果前校验方向、类别、分类用量及请求中的拦截条件。复核历史时需保留原始请求。[原始回包、反例与旧任务](../../docs/evidence/serve-review-terminal-20261214/README.md)

使用受管原生入口时，将 OpenAPI 客户端的服务地址设为实际部署地址，
为普通 API 操作配置 `ProjectKey`。ChatKit 浏览器使用会话凭据，附件上传
使用上传描述符中的凭据，图片预览直接请求返回的签名 URL。Realtime
会话还可使用相应的短期凭据。要求客户端证书的入口需同时配置 TLS
证书。原生入口的健康探针使用项目 Key，`/metrics` 和 `/v1/config`
通过本机运维监听访问。

本目录针对已交付文本服务，不是另一个模型 runner。冻结范围、预算和
尚未完成项见[阶段合同](../../docs/SERVE_PROTOCOL_2026-11-03.md)。
已按限定范围完成真实 HTTP 验收：10生成尝试/16拒绝/1启动，包含预期
截断与新凭据恢复；见[结果及边界](../../docs/SERVE_PROTOCOL_RESULT_2026-11-03.md)。
默认 ELF / sidecar 保持 SRV-07 身份，新增客户端有独立版本绑定记录。

## 机器合同

- [完整输入结构](../../docs/serve-chat-request-v1.schema.json)：53 个顶层字段，
  嵌套消息、工具与有限 schema，显式 null、默认和组合拒绝。
- [必需语义清单](../../docs/serve-input-semantics-v1.json)：精确 JSON 数字、
  UTF-8 字节、工具历史完整批次、有限 schema 语义和源码身份。
- [OpenAPI 3.1](../../docs/serve-openapi-v1.json)：167 条路径的请求及已有响应
  投影。capabilities 是可扩展发现对象，不宣称完整响应字段静态 schema。

`response_format` 为 null 时也可使用原始提示和非解析输出。使用旧声明的客户端可省略该字段。JSON、严格工具和强制工具的组合要求继续生效。[原生与两版声明对照](../../docs/evidence/serve-chat-history-shapes-20261214/README.md)

标准 JSON Schema 不能独自证明准入；`x-q4t-*` 是有意标明的额外规则。
`check_contract.py` 的受限扩展检查精确数值和字节，其余强制语义由生产
C++ 探针覆盖。探针不分词、不编译 grammar、不加载模型；动态预算使用
真实 `/v1/chat/preflight`，预检也不预留槽位或保证生成成功。

独立探针默认从当前检出生成协议头，只编译请求规划与解析所需的 CPU
源码。可用 `--generated` 指定已核对的生产生成目录。
[八个业务驱动](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/serve_protocol/build_probe.py)使用同一种输入格式。同一次改动中被选中的
驱动共用一个临时探针，直接运行单个驱动时也能自行构建。配置专用
`Q4T_*_PROBE` 后保留该选择，路径无效时检查失败。媒体预检另需分词器。
Chat 输入和采样共用固定版本的 Schema 校验环境。没有 `ensurepip` 时，
检查器通过系统 pip 的 `--python` 选项向临时环境安装依赖，要求本机
pip 支持该选项。也可预先配置版本匹配的 `Q4T_SCHEMA_PYTHON`。

```bash
python3 -B tools/serve_protocol/build_contract.py --check
python3 -B tools/serve_protocol/build_probe.py \
  --output .q4t-work/serve-protocol-20261103/new-probe
python3 -B tools/serve_protocol/check_contract.py \
  --probe .q4t-work/serve-protocol-20261103/new-probe/contract_probe \
  --output .q4t-work/serve-protocol-20261103/new-contract-check
```

已有证据身份不变时直接复用；上述命令不是要求每次重新验收。

## JavaScript 接入

实际验证固定 Node 24.18.0、官方 `openai` 7.47.0。SDK 只装入工作目录，
锁文件随源码保存，禁用安装脚本；不从全局模块或环境中的 API key 回退。

```bash
mkdir -p .q4t-work/js-sdk
cp tools/serve_protocol/package*.json .q4t-work/js-sdk/
npm ci --prefix .q4t-work/js-sdk --ignore-scripts --no-audit --no-fund
```

[`chat_client.mjs`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/examples/js/chat_client.mjs) 接收显式注入的 `OpenAI`
类和 `/v1` base URL，提供 `models()`、`capabilities()`、`chat()`。
固定 SDK 的解析结果与原始 wire 再次对照：响应 ID/model/created、usage、
唯一终态、DONE 和完整 EOF；出现额外尾帧、缺少 usage 或不完整参数即拒绝。
SSE 在内部逐块消费，但返回完整事务；目前没有面向 UI 的 delta 回调。

使用 `makeRequest()` 创建新 request_id/cancel_token；`prepareToolCalls()`
完整校验所有函数及参数后才产生执行计划。`appendToolResults()` 要求
每个 ID 恰有一个结果，并按调用顺序回填。验证器必须纯函数，返回
undefined 或抛错，不能在验证时执行工具。只有完整 stop 才可 appendFinal。

客户端边界为响应 8MiB、单 SSE 事件 1MiB、128 个工具调用、JSON 深度64/
65536节点、JS 安全整数。拒绝重复 JSON 键、非有限值、非法 Unicode 和
整数精度丢失。JS 数学整数可使用精确指数/小数拼写；现有 Python 业务
read 参数还要求原 JSON 解析为 int，所以桥接层会更严格拒绝 `1.0` 等
拼写，不会在两端验证分歧时执行工具。自动重试始终关闭，拒绝重定向。

## 项目查询与恢复

独立的 `query_project.py` 已迁到[工具仓 `06b20eca9`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/06b20eca9ed826381940ba6a60586ec62da07a20/README.zh-CN.md#用-node-sdk-查询项目资料)。
在该仓私有检出中运行，Node 发送请求，Python 保存原始字节、核对工具计划并执行核准的只读操作。
参见[使用和恢复说明](../../docs/SDK_METHOD_COMPATIBILITY.md#用-node-sdk-查询项目资料)。
本目录的 `js_client.py`、`sdk.mjs` 和 `run_sdk.mjs` 仍供引擎合同测试和设备验收使用。
服务部署、启动及恢复均无需安装工具仓。

旧任务保留[原检出](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/1376674513d5ca0f551d30a4dc91206e5d3e9f9a/tools/serve_protocol)、本地资料、身份和原日志。
该版命令使用 `python3 -B`，请显式传入原先核对过的 `--protocol-sha256`。
旧桥接层会把未指定的摘要误判为不匹配。当前桥接层保留显式摘要检查并从原始响应验证能力文档。
资料缺失是工具返回的业务结果。断线不撤销已完成的工具读取，离线检查也不启动重试。
404 或 202 单独出现时，仍需核对原请求的处置结果。

## 本机验证

CPU mock 是实际固定 SDK + 内存 Fetch，无 HTTP 监听/模型执行；
`fixture_transport.mjs` 仅由离线测试显式 preload，生产桥接移除环境 preload。
测试覆盖完整批次、业务错误、断流、Node退出、日志篡改和零自动重试。

开发完成并提交后，使用绝对路径 guard 统一启动整阶段：

```bash
python3 -B tools/serve_protocol/stage.py prepare
python3 -B tools/serve_protocol/stage.py launch
python3 -B tools/serve_protocol/stage.py finalize
```

launch 全程持锁，CPU 与包身份先验证；同一模型进程完成普通、严格工具、
业务错误、多来源与真实 TCP 切断恢复，最终只结束自有 PID。失败不自动
补跑；原 10 生成 / 20 负例 / 2 启动 / 首次 guard 起30分钟上限不能重置。
本阶段无运行时改动，不复制替换相同默认 ELF，也不改变旧发布接受声明。

## SDK 写请求重试

准入前的限流或恢复拒绝可返回 `Retry-After`。入口已经向上游传输
写请求、随后无法取得响应头时，会在错误响应中给出
`X-Should-Retry: false`。已发送的响应流沿用原来的终止方式。
如果客户端连接本身中断，调用方需要通过持久化业务状态核对操作结果。

后端也可能收到写入超时，而事务已经在磁盘上提交。核心与原生入口在
`object_commit_unknown` 等提交或外部调用结果未确认的 HTTP 错误上返回
`X-Should-Retry: false`。例如，创建会话收到此错误时，可从错误消息取出
`conv_…`，用原客户身份查询该会话。重新提交创建请求可能产生另一个会话。
跨源浏览器客户端需要在接入的 CORS `exposed_headers` 中配置
`x-should-retry` 才能读取这个响应头。

在项目根目录运行以下 CPU 检查。SDK 版本和安装路径由测试者传入。
`--native` 指向原生入口，也可用 `--nginx` 指向可选 nginx 二进制。
每个客户端依次收到准入前 429、准入前 503 和上游已接收 POST 后的 503。

```bash
python3 -B -m tools.serve_protocol.check_retry_clients \
  --native build/q4t-ingress --output .q4t-work/retry-clients-01 \
  --python-sdk 3.55.1 "$SDK_VENV/bin/python" \
  --node-sdk 7.47.0 "$SDK_PACKAGES/openai"
```
