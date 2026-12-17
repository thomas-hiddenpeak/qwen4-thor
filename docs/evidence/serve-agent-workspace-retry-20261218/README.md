# Agent 会话删除与工作区写入的断线保护

Thor 主机 L2 已通过。设备 rev794 未更新。旧包使用这些操作时，须关闭 SDK 和代理的自动重试。断线后先用原租户读取当前状态，检查是否已有新文件或新轮次。手工重新发起的请求仍可能执行。

| 请求 | 收到正数 `X-Stainless-Retry-Count` 时的处理 |
|---|---|
| `POST /v1/agents/environments` | 只读本租户相同键、相同请求的现有回执。返回 201 和原环境的当前状态。缺少键或回执时不建立新环境，换正文会得到键冲突 |
| `POST /v1/agents/environments/{environment_id}/files` | 不写文件，不更新工作区活动时钟 |
| `DELETE /v1/agents/sessions/{session_id}` | 不读取最新修订执行删除，保留其关联的响应和工作区 |
| `DELETE /v1/agents/sessions/{session_id}/artifacts/{artifact_id}` | 保留工件和内容 |

不能确定原结果时返回 `409 stored_write_outcome_unknown` 和 `X-Should-Retry: false`。计数为零或缺省仍按初次请求处理。计数头无法识别丢失的代理重试标记。使用自有代理时保留计数和幂等键，禁用隐式重发。使用项目生成的可选 nginx 模板时重新生成配置。原生入口可独立运行。

## 验证范围

- 用候选服务库和生产解析器、处理函数、对象存储运行 [14 项 C++ 用例](units.log)。覆盖重新打开存储、不同租户、回执与正文冲突、队列、工作区文件、工件和计数头边界。生成候选引擎，未启动模型。
- [157 项主机测试和 41 项来源反例](reports.json.gz)通过。两种网关均检查实际转发。两套 OpenAPI 中 23 个操作声明重试计数，其中 15 个同时声明键。
- 本机原生 TLS、C++ 测试后端和 [六版真实 SDK](tls.json.gz)完成 40 组重试。Python 四版各有同步和异步，Node 两版各有异步。10 次带键预热在返回 201 后丢弃响应，第二次均取回原 ID。另 30 次首个请求在传输前丢失，第二次都由服务端拒绝。客户端观测到 80 次尝试，其中 50 次到达后端。
- [18 次 TLS 对照](live.log)包括前后读取、清点环境、异租户删除、主动删除、正常写入、无键、未知键、其他租户和换正文。会话及工件在同一存储副本上，工作区使用同一初始状态的第二份私有副本。工件来自 [CPU 测试轮次](seed.cpp)。准入由本机测试对端提供。两组后端和入口均正常退出。此项没有验证模型质量、跨进程并发修改或设备双包切换。
- [矩阵](matrix.csv)保留[上一版](../serve-sdk-write-header-matrix-20261218/README.md)全部 1,140 行，新增 40 条实际 TLS 观测。预热的旧变体继续保留，按来源即可区分。

```bash
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/stored_write_matrix.py --source cpu_tls_sdk \
  --path '/v1/agents/environments'
python3 -IB docs/evidence/serve-agent-workspace-retry-20261218/verify.py
```

[离线核验](verify.py)绑定了[构建结果](native.json)、[原生入口](ingress.json.gz)、[测试后端](units-link.json)、[设备记录](thor.json)及前版来源。重现实机测试时使用[本组驱动](drivers.json.gz)和仓库构建缓存。在私有构建副本中应用其中的 `seeded-stack.diff`，仅让测试工作区后端接收已准备的对象库。共享测试工具和运行服务无需改动。通过测试程序的 `--seed-workspace` 生成 `objects` 并把单行 JSON 输出存为同目录的 `info.json`。在仓库根运行 [campaign.py](campaign.py)，按顺序传入六版 SDK 路径表、新的 build 子目录和包含这两项的种子目录。通过 `Q4T_FILES_HOST`、`Q4T_FILES_INGRESS` 指定测试程序及候选原生入口。

下一次综合发行将本组放入既有 Agent 验收。主备分别确认同键预热、工作区写入、两种删除和主动操作，再核对回退。未登记前不依赖这四项新保证。
