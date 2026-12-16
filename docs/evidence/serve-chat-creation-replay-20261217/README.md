# 丢失响应后阻止重复创建已存 Chat

2026-12-17，基于[主线 #740](base.txt)验证原生 TLS 和引擎候选。设备保持 rev792，
本项在下次综合发行前仅适用于含该改动的源码构建。

## 接入行为

[六版 SDK 的断线回放](../serve-chat-save-retry-20261216/README.md)证明了只靠错误响应头的局限。
原生入口之前仅向会话和带 ID 的 Chat 资源转交重试次数，根路径丢失了该信息。
现在可查 `GET /v1/capabilities` 的 `application_state.stored_chat_creation_retry`。
对于通过请求规划的 `POST /v1/chat/completions`，适用以下行为。

| 请求 | 处理 |
|---|---|
| `store=true` 且 `X-Stainless-Retry-Count` 为正数 | 文件、搜索与生成前返回 JSON 409，错误码 `stored_chat_outcome_unknown`、参数 `store`，携带 `X-Should-Retry: false`。流式请求也不会先发 200。 |
| 首发或未标重试 | 按原有创建合同执行。已存在的显式 ID 仍返回 `object_revision_conflict`。 |
| 未保存 | `store` 缺省、空值或 false 均不触发此保护。 |
| 已存记录更新 | 保留[原四个写入回执路径](../serve-stored-write-keys-20261216/README.md)。创建 Chat 没有取得幂等键回执。 |

重试次数仅说明客户端再次发送。首发可能没到、还在运行、已失败或已完成。服务端不凭此标记查询租户数据或推断首发成功。
代理可能剥离字段，手动重发也可能携带零次标记。创建时仍应禁用自动重试，使用唯一的
`request_id` 并保护匹配的 `cancel_token`。已知原 ID 时在原租户下[只读核对回答](../serve-chat-answer-lookup-20261216/README.md)。
没有 ID 时可在原租户内查看列表辅助定位，不能凭相似内容认定是同一请求。404 或无法确认时保持结果未知，不自动补发。

## L2 定向证据

- [原生构建](native.json)对照已登记引擎和[前一候选](../serve-chat-save-memory-20261216/native.json)，核对 1,155 个输入及 632 个编译单元的依赖。
  245 个受影响对象中复用 67 个已核验的对象。[入口](ingress.json.gz)另编译 22 个对象。
  [46 项原生测试](unit.json.gz)无失败或跳过，另有 [22 项历史关联](history_association.log)及 [13 项已存历史](stored_history.log)通过。
- [业务记录](observation.json.gz)及[驱动](business.py)使用真实 TLS 服务、单个模型和两个临时租户。
  [传输适配](bridge.py)将 [Python 3.55.1](sdk.py) 和 [Node 7.47.0](sdk.mjs) 生成的请求体和重试次数送入 TLS。
  在首发完整成功后向 SDK 模拟丢失响应，第二次传回真实错误。每个 SDK 允许两次重试，实际各发送两次 POST。
  该故障注入覆盖提交后客户端没收到响应的场景，未在服务端生成过程中切断 TCP。
- 17 条业务请求，三次生成都回答 42。显式 ID 的 JSON 和自动 ID 的 SSE 各生成一次，重试前后累计输出均停在 3 和 6。
  普通非存储重试正常生成，总计 9。已存记录恰有两条，原 ID 均可读回。自动 ID 是验证端从首发流提取的，断线客户端没有收到。
  另测异租户、新 ID、缺失文件三次标记重发，错误一致。非法参数仍返回 400。
- [独占租约](lease.json)持续约 54 秒，50 次 NVML 查询正常。采样不能排除采样间隔内的干扰。
  [退出记录](thor.json)确认无残留进程和测试资源域，原主备、停止意图和 13 份受保护文件未变。
  在对应提交根目录运行 `python3 -IB docs/evidence/serve-chat-creation-replay-20261217/verify.py` 可离线检查上述证据和 21 个反例。

本次未执行性能验收、整机维护、长稳或设备发行。下次综合发行将该场景加入同一组主备写回执核对。

## 并行主线核对

实机短验的源码基线为 #740。同期 #741 更新了交接检查和文档。合并时核对 1,155 个协议输入、
入口依赖与实际执行的登记读取函数 `verify_registration`，内容保持一致。验收输入清单中的
`refresh_release_handoff.py` 在 #740 的摘要为 `e1d4ee9361d0df296d7b25500b4e3f640d2efdcb2ef03c6082e01c1162e2f9ed`，
新版本仅修改写入摘要的 `refresh` 函数。按 #741 规则重新核对本机停止态和本次变更，不重复启动模型。
