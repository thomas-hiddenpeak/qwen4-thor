# 防止应用写入因 SDK 断线重试而再次执行

本组已完成 Thor L2 短验。设备保留 rev794。源代码和新版入口一起部署后才有此项保护。使用旧包时，对[清单](routes.json)中的操作禁用 SDK 和代理自动重试。Python 可用 `client.with_options(max_retries=0)`，Node 可用 `client.withOptions({maxRetries: 0})`。

自动化触发会排入一个新任务。重复提交工具结果可能推进另一轮执行，密钥轮换再次执行可能让调用方手中的密钥失效。下列 40 个操作缺少能与原请求核对的 HTTP 回执。服务先核对身份和 Beta 选择，再在执行前拦截正数 `X-Stainless-Retry-Count`。返回 `409 stored_write_outcome_unknown` 和 `X-Should-Retry: false`，原请求是否成功仍需查证。

| 资源 | POST | DELETE |
|---|---:|---:|
| Agent 注册、自动化和环境模板 | 9 | 3 |
| Vault 和凭据 | 4 | 2 |
| Webhook 端点、轮换和测试 | 4 | 1 |
| 提示词和版本 | 3 | 1 |
| Assistants、线程、消息、运行与工具结果 | 10 | 3 |
| 合计 | 30 | 10 |

缺省或零计数仍发起正常操作。先在原租户核对资源或执行历史，密钥丢失时根据接收方实际部署状态协调轮换。代理必须保留该计数，避免自行重发或重置计数。读取和运行取消沿用原处理。带回执的会话事件、预热及其他已发布的查回逻辑保持独立。这组保护不提供无标记重试的去重保证。

## 证据和复核

- [严格 GPU 租约](lease.json)约 42 秒，43 次 NVML 查询正常。一次模型启动、51 条原生 TLS 请求，其中 40 条针对清单使用带正数计数的最小请求，逐项验证拒绝发生在业务执行前。此处没有真的轮换密钥、发送 Webhook 或提交后台任务。
- 用本机私有线程完成首次创建、更新、迟到的修改和删除、复读新状态、另一租户不可见、主动删除及确认。缺少 Beta 标记时仍收到 400。最后一次正常 Chat 从项目发行记录读出 794。[原始响应](wire.json.gz)与[业务及资源记录](observation.json.gz)均可复核。端口、模型、显存账本和锁已清理，13 份保护状态未变。
- 复用模型业务返回的实际 409 和禁止重试头，四版 Python 的同步与异步、两版 Node 的异步共 400 组[内存回放](clients.json.gz)。每组用通用 POST 或 DELETE。初次传输抛出错误，第二次收到 409，均无第三次。SDK 资源方法的参数投影仍需各自的业务样本。
- [6 项 C++、119 项主机测试和 41 项来源反例](reports.json.gz)通过。首次网关合同测试错用了 Evals 的 `evalrun_` 作为线程运行 ID，按接口改用 `run_` 后只复验该用例。原失败和修正结果均保留。两套 OpenAPI 与可选网关模板的请求头范围一致。
- [矩阵](matrix.csv)共 1,580 行，保留[上一版](../serve-agent-workspace-retry-20261218/README.md)的 1,180 行，新增 300 条通用 POST 和 100 条通用 DELETE 的 SDK 观察。63 个声明重试保护的写操作分别有六版 SDK 记录。可按来源查询。

```bash
python3 -IB docs/evidence/serve-application-write-guard-20261218/verify.py
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/stored_write_matrix.py --source offline_sdk \
  --path '/v1/agents/automations/{automation_id}/invocations'
```

[来源清单](change-validation.json)绑定构建、回放、入口与原始结果。下一次综合发行在两包上分别抽查线程新修订、自动化触发和 Webhook 操作的拒绝、正常读写与回退。此处不启动双包构建或长稳。
