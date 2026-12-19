# Responses 的 beta 查询、断线查回和按事件续读

2026-12-19 在 Thor 上完成客户端 L1 验证。服务与登记维持 rev794，未启动模型或在线业务。可以单独更新应用客户端。

## 选取交付物

按[客户端核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)构建并确认[八文件独立包](readback.json)的 SHA-256 为 `18cf19d978284604844c942542da9328d1d6fa870044ef558f1173b8ef94b1f1`。Python 与 Node 读取器及类型声明变化。单次写入另取同一提交的 [Python](../../../tools/serve_responses/write_client.py)、[Node](../../../tools/serve_responses/write_client.mjs) 和 [TypeScript 声明](../../../tools/serve_responses/write_client.d.mts)，按[文件摘要](helpers.json)核对。回退时整体切回[上一个独立包](../serve-conversation-public-shapes-20261218/README.md)和[此前写入文件](../serve-sdk-batch-receipts-20261218/files.json)。旧助手不能保留 beta 路径，回退前先停止依赖此能力的调用。

## 使用边界

| 场景 | 应用应做的事 |
|---|---|
| 提交一次 | 在发出前持久保存租户、键、原始 JSON 和选择器。按[单次写入](../../SDK_METHOD_COMPATIBILITY.md#单次写入)使用一次性客户端。命名 beta 资源自带固定查询。不要在额外参数中重复指定。 |
| 首次响应丢失且未知 ID | 确认原服务声明创建回执、原请求存储结果并使用幂等键。设置 `beta=True` 或 `beta: true`，用原客户端身份和原键单次查回。助手只加 `q4t_replay_only`，保留原 JSON 或 SSE 形式。409 未知时不要自动再次创建。 |
| 已知 ID | JSON 用 retrieve。保存过流式游标时用 resume，只按游标的 ID 发一次流式 GET。仅有 ID 时从首事件起读，序号 0 对应 `starting_after=0`。流式续读沿用原请求和显式投影，拒绝已完成游标。 |
| 取消 | 只向已确认的后台 ID 发一次空正文 POST。保留实际终态，取消丢失后先按 ID 读取。已完成样本不证明抢占正在生成的请求。 |
| 输入分页 | 新版使用 `beta.responses.input_items.list` 或 Node 的 `inputItems.list`。旧版用通用 GET，把 `beta`、顺序、页长和游标放在同一查询对象中。页样本仅验证读取目标和游标。 |
| 删除、压缩、计数 | 只查证这次发送的目标和重试控制。删除响应丢失仍需业务核实。压缩和计数不会据此获得创建回执。 |

查询选择器和多代理头相互独立。沿用原始 `multi_agent` 或 `multiAgent`。禁止在请求体混入 `beta` 或 `betas`。服务[归一化查询并准备回执](../../../src/server/responses_api.cpp)，普通和 beta 请求使用同一个创建回执目标，多代理使用独立目标。不能靠 beta 查询隔离租户或复用同一键创建新对象。服务器[路由](../../../include/q4t/server/application_routes.h)、[头解析](../../../src/server/http_request.cpp)、[原生入口](../../../src/service/ingress_main.cpp)和[分派](../../../src/server/chat_http.cpp)已处理该选择器。复用[查询合同](../../../tests/server_responses_api_test.cpp)和[带计数的删除路由检查](../../../tests/server_http_request_test.cpp)。主线的重试保护头与设备随包能力分列。

## 如何读两份矩阵

[组合索引](sdk.csv)完整保留[原业务表](../serve-eval-client-contract-20261207/matrix.csv)的 1,386 行及其各列，另列恢复表中 8 个项目扩展的 48 个组合。扩展的官方访问方式留空。按 HTTP 方法、保留查询的路径模板及 SDK 版本关联到[恢复明细](matrix.csv)。前 [2,774 行](../serve-sdk-batch-receipts-20261218/matrix.csv)逐字节保留。新增 930 条 `offline_variant`，共 3,704 条。

- `declaration` 对照 [rev794 登记](../serve-combined-delivery-20261217/issued.json)。217 个方法成功码完全一致，2 个 Evals 存在额外的查回成功码，12 个方法待真实后端。扩展单列。
- `source_headers` 来自当前源码的两套 OpenAPI。`sdk_access` 沿用业务表，`observed_access` 是实际调用方式。旧版的 `resource_query` 使用普通资源方法加显式查询。旧 Evals 的 `legacy_cancel` 专用方法不带末尾的 `/cancel`，本次通过 `sdk_post` 验证标准路径。
- 828 个组合有恢复相关观测，包括 125 个已声明的官方 POST 或 DELETE、8 个扩展和 5 个 GET，均覆盖六版 SDK。其余 606 行包含 89 个普通读取方法及 12 个待交付方法。普通业务成功不推导出断线语义。
- `single_attempt_only=yes` 的 120 行仅有单次发送检查。对应 17 个普通 POST 和 beta 删除、压缩、计数。其余行仍须按 `operation`、`source`、`outcome` 和原证据判断。记录次数不等于成功次数。

```bash
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --check
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --summary
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --single-attempt-only --sdk python-3.55.1
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --method POST --path '/responses?beta=true'
python3 -IB tools/serve_audit/stored_write_matrix.py --method GET \
  --path '/v1/responses/{response_id}?beta=true' --operation resume_async
python3 -IB docs/evidence/serve-sdk-beta-recovery-20261219/verify.py
```

## 本次检查

[六版 SDK 记录](results.json.gz)覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步与异步调用及 Node 6.34.0、7.47.0。使用内存传输和带前缀的基础 URL。先验证旧包，再核对解包后的文件。每组都记录了发往传输层的方法、路径、重试计数、多代理头、键和请求体。音频上传仅用合成字节检查表单发送。发起新调用时不依赖外部前置程序。

| 核对项 | 结果 |
|---|---|
| 310 组旧版对照 | 50 组普通请求保持一致。旧助手在发送前拦下 202 组。Node 忽略了 38 组 beta 选择。旧分页示例在 Python 2.8.1 丢掉 4 组选择器，其余 16 组分页保留选择。 |
| 420 组 Responses | 360 组 beta 和 60 组普通路径。110 组游标续读中，50 组取得终态，30 组保留跳转、断线或 404，30 组拒绝缺号、截断和异源终态。单次调用未发生二次派发。 |
| 另 17 个 POST | 474 组专用方法、36 组通用 POST。每种方法和入口分别验证 307、带重试建议的 503 和断线。全部只发一次。 |
| [相关单元与合同](contracts.log) | 562 项通过。另核对 29 类会话条目、466 个字段节点及[两版 Node 的严格类型](types.mts)。 |

[输入样本](cases.py)复用[已登记服务的普通 JSON 和 SSE 记录](../serve-responses-creation-receipt-20261217/README.md)并用[历史 beta 分页](../serve-responses-sdk-business-20261128/requests.json)的 ID 构造两页。流续读使用原事件后缀，错误、投影组合和多代理选择使用离线对照。没有据此声称 beta 真实生成、跨租户恢复或运行中取消已重验。已有 HTTP 证据保留原日期与来源。

[运行器](run.py)接受本机 SDK 路径清单、客户端目录、空结果目录及 `before`、`after` 或 `post`。前两种运行 [Python](python_probe.py) 和 [Node](node_probe.mjs) 的 Responses 对照。第三种运行[普通 POST](post_probe.py) 及其 [Node 对照](post_probe.mjs)。[离线复核](verify.py)不需要 SDK、GPU 或运行中的服务。
