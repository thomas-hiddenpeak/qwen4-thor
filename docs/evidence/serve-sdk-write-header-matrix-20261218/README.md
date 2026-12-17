# 按 SDK 和操作查询写入恢复行为

[矩阵](matrix.csv)覆盖两套 OpenAPI 中声明幂等键或重试计数的 20 个写操作，各有六个 SDK 版本的观测。共有 1,090 条写入和 50 条相关读取。前 [998 行](../serve-conversation-delete-retry-20261218/README.md)的内容及顺序保持不变。这个范围按请求头声明划分，其他写操作仍要单独评估。

按方法、路径模板、SDK、操作、错误码或来源精确筛选。多个条件取交集。完整核验不能与筛选合用。

```bash
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/stored_write_matrix.py --method POST \
  --path '/v1/agents/sessions/{session_id}/events' --sdk node-6.34.0
python3 -IB tools/serve_audit/stored_write_matrix.py --source cpu_tls_sdk
python3 -IB tools/serve_audit/stored_write_matrix.py --method DELETE
```

## 新增的 142 行

| 操作 | 条数 | 证据和适用范围 |
|---|---:|---|
| [Batch 查回](../serve-batch-write-recovery-20261217/README.md) | 12 | 复用真实 SDK 和本机 CPU TLS 的观测。Python 同步和 Node 异步用资源方法。本租户取回 200，另一租户收到 409 |
| [Evals 定义创建、修改和运行查回](../serve-eval-write-recovery-20261217/README.md) | 70 | 复用通用 SDK POST 经内存传输收到的七类真实响应，包括未知键、其他租户和已删除结果 |
| [Agent 会话创建、更新和事件](../serve-agent-session-retry-20261218/README.md) | 50 | 客户端首次收不到响应时重试一次。工具结果匹配原回执时收到空 202，创建、更新、无回执取消和未命中键收到禁止重试的 409 |
| [环境预热](../serve-environment-sdk-20261130/issued-six-sdk.json) | 10 | 给已有成功样本的请求加固定键，验证客户端重试行为。原样本没有键，服务端去重能力须另验 |

`http_attempts` 是客户端发送次数。前两组没有记录计数头，`retry_counts` 留空。后两组用 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步客户端及 Node 6.34.0、7.47.0 的异步客户端，各发两次，计数 0 和 1。前三个较旧的入口版本（Python 2.8.1、2.33.0 和 Node 6.34.0）用通用 POST，其余用资源方法。核对路径、Beta 头、键、正文哈希、错误和返回值。数据源 `offline_sdk` 为内存回放，`offline_variant` 为修改过输入条件的回放。六版覆盖不代表六次模型实测。

## 空响应核实

Node 6.34.0 的第一次内存回放在空 202 上尝试解析 JSON。[错误](node-6.34.0.err)和原始脚本、首次结果保存在 [传输记录](transport.json.gz)。原夹具缺少服务实际发送的 `Content-Length: 0`。补齐后只复验该版本。另用该客户端经原生和可选网关分别访问本机 CPU 测试后端，丢弃首次成功响应并检查第二次。两边四条响应都为 202、长度 0，重试携带同一键及计数 1。原生入口省略首次的零计数，可选入口传 0。此对照验证空响应传输，不启动模型。

## 复核

从仓库根执行 `python3 -IB docs/evidence/serve-sdk-write-header-matrix-20261218/verify.py` 即可离线核验原始回执、正文摘要、矩阵和 [14 项测试结果](tests.log)。[来源清单](change-validation.json)绑定脚本和记录。若需要重现客户端观察，在本地 JSON 的 `node` 填 Node 可执行路径，`sdks` 以矩阵的六个 SDK 名为键，分别填 Python 解释器和 Node 包根目录的绝对路径。以下两个命令各用一个新的构建子目录。第二个命令另需通过环境变量 `Q4T_INGRESS` 和 `Q4T_TEST_NGINX` 指定[已核对的两个网关](../serve-gateway-write-headers-20261218/thor.json)。

```bash
d=docs/evidence/serve-sdk-write-header-matrix-20261218
python3 -IB "$d/replay.py" build/sdk-paths.json build/sdk-write-observations
python3 -IB "$d/empty.py" build/sdk-paths.json build/sdk-write-empty
```

本组按 L1 交付，可直接离线使用。设备 rev794 保持停止。依赖 Agent 写入重试保护时需等待下一次综合发行，旧包请关闭 SDK 和代理的自动重试。
