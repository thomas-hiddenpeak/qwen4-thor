# 可选网关的写入请求头与 OpenAPI

2026-12-18 在 Thor 上按 L2 验证入口转发。引擎、原生入口、设备 rev794 和默认部署均保持原样。可选 nginx 依然由部署方提供。

## 影响

旧的独立和受管理配置共用一份转发表。下表中的 10 个写入操作原本都能到达服务，但在经过该模板时会丢失业务保护头。没有计数时重发可能被视为新请求，缺少键还会影响按回执查回。已将路由表达式与公开路由复用。

| 操作 | 现在透传的头 |
|---|---|
| POST 创建 Batch、Eval、Eval run 或更新 Eval | `Idempotency-Key` 和 `X-Stainless-Retry-Count` |
| POST 创建 File、Upload 或上传 Part | 同上，保留 `q4t_replay_only` 原始查询串 |
| DELETE 已存 Chat、Conversation 或会话条目 | 只传 `X-Stainless-Retry-Count`，保留条件查询 |

OpenAPI 增加 13 条已有写入接口对重试计数的声明。共 20 个操作中 14 个同时声明两头，5 个只接收计数，环境预热只接收键。正数计数对无状态 Chat 或 Responses 不承诺防止重复执行。收到未知结果时先核对实际资源，避免把第一次请求当作未执行。

## 证据和边界

- 在同一台 Thor 上，用私有环回进程和 CPU 上游记录请求。旧模板、修正模板、主线原生入口各发 33 条，覆盖上述 20 个操作、5 个带查询的变体、8 个无关操作。旧模板 15 条漏传，修正后与原生入口 33 条逐条一致。用固定 409 回应验证 `X-Should-Retry: false` 返回客户端。业务状态机及 GPU 不在本轮验证范围内。
- 两种入口共 16 次歧义请求均返回 400。覆盖重复计数、逗号拼接、Connection 和 Trailer 指定计数。CPU 上游收到 0 次。
- 114 项按影响选择的测试、6 项存储和协议补充检查、41 项来源变异通过。两套 OpenAPI 的操作声明逐项与两种生成配置比对。复用[原生入口的 22 个对象与 91 项输入](../serve-agent-session-retry-20261218/ingress.json.gz)。只对新模板和主线入口作转发判断。
- 已部署的旧模板不会自行更新。使用项目可选模板时按同版源码重新生成并检查配置。自有前置请检查实际转发链。新模板无法补回旧引擎缺失的语义，仍须遵守[当前登记版限制](../../DELIVERY_QUEUE_2026-12-12.md)。

可用 `python3 -IB docs/evidence/serve-gateway-write-headers-20261218/verify.py` 复核[完整结果](reports.json.gz)。实测驱动 [capture.py](capture.py) 与 [invalid.py](invalid.py) 需要私有工作目录和明确指定的入口二进制。无需安装系统服务。
