# 只查询未收到 ID 的 Responses 回答

2026-12-17，独立包 L1。保留[上一版 Chat 查询](../serve-chat-answer-lookup-20261216/README.md)及八文件结构。
本包 SHA-256 为 `3c069d23f96c0b2803f5ef97a559b832aea54252b2930026960691bfc630eea6`。
按[独立包核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)从受信任的提交生成或核对。
[文件核对](readback.json)只有三份 Responses 读取器和类型文件变化，持久任务运行时不变。

## 使用

此功能需要支持[创建回执](../serve-responses-creation-receipt-20261217/README.md)的原生入口和引擎。设备上已登记的 rev792 缺少此能力。
先在相同入口、相同租户获取并解析 `GET /v1/capabilities`。确认代理会转发原始的请求头和正文。
客户端在首次创建前把原始 JSON 正文、唯一键及多代理选择保存在受保护的应用状态中。首次创建带 `Idempotency-Key` 并保持存储开启。
不要在日志中记录键或含凭据的输入。关闭创建时的自动重试。已经拿到回答 ID 时优先按 ID 查询或续流。

首发后没有收到回答 ID 时，传入原始正文，不要加入查询标志或 SDK 选项。以下例子使用现有 SDK 客户端和从同一服务获取的能力对象。

~~~python
from tools.serve_responses.stream_client import recover_stored_response, ResponsePending

try:
    response = recover_stored_response(client, original_body, key=original_key, capabilities=caps)
except ResponsePending as pending:
    response_id = pending.response_id
~~~

~~~js
import { recoverStoredResponse, ResponsePending } from './tools/serve_responses/stream_client.mjs'
try {
  const response = await recoverStoredResponse(client, originalBody, {key: originalKey, capabilities: caps})
} catch (error) {
  if (!(error instanceof ResponsePending)) throw error
  const responseId = error.response_id
}
~~~

- 异步 Python 用 `await recover_stored_response_async(...)`。原请求开启多代理时分别传 `multi_agent=True` 或 `multiAgent: true`。本地已有原 ID 时可用 `response_id` 或 `responseId` 核对。
- 每次操作向 SDK 提交一次仅查询的 POST，禁用该请求的自动重试。按请求校验返回的 JSON 或从头重放的 SSE。应用要核对最终状态，避免重复派发工具。
- 排队或运行中的 JSON 只抛出携带 ID 和状态的 `ResponsePending`。后续可按 ID 轮询。流不完整、ID 或原配置不符均停止恢复。404、409、断线以及旧服务能力缺失均不能证明首次请求未执行，不要改发普通创建。
- 客户端无法鉴别代理是否篡改了请求。原键和正文须匹配。仅查询标志保留但头被剥离时，原生服务拒绝。不能假定第三方端点提供相同保证。

## 核验范围

- [六个版本](results.json)使用[实机原记录](../serve-responses-creation-receipt-20261217/observation.json.gz)和明确列出的[派生反例](cases.py)做离线回放。Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步与异步客户端，以及 Node 6.34.0、7.47.0 各运行 14 项，共 140 份请求记录。每项只发送一次，传输按字段比对查询标志、原文、选择头和原键。503 为合成状态，多代理检查只验证传输选择头。未重新启动模型。
- [回归记录](checks.json.gz)保留初轮失败。补全稀疏检出缺失的历史样本，将 41 份实机 JSON 或 SSE 作为 CI 默认严格样本。显式指定的原生采集路径仍优先，沿用每组严格校验和总数大于 20 的要求。历史业务和恢复记录分别保留 14、44 个不合规样本。旧崩溃错误只绑定单一文件摘要并要求持续拒绝。
- 校正已实现的 image 和 q4t_audio 字段清单，以及 ChatKit 浏览器从已存记录分页的既有 101 条行为。管理 GET 仍限 100。应用合同 33、Chat 存储 16、协议 35、CI 选择 29、Python 读取器 190、Node 读取器 181 项通过。TypeScript 5.9.3 在两个 SDK 上均通过严格调用检查，跳过依赖库内部的类型检查。
- 运行 `python3 -IB docs/evidence/serve-responses-receipt-client-20261217/verify.py` 可离线核对上述证据。运行 `python3 -IB tools/ci/client_handoff.py --build` 可生成独立包。设备随包客户端和声明在下次适用综合发行合批同步。
