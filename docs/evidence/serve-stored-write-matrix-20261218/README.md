# 按 SDK 和错误码查询写入恢复记录

本次 L1 补齐四版 AsyncOpenAI 的 Chat 创建、查回和读取，并核对全部十个入口在首次 GET 就收到旧历史 409 时的行为。50 次请求均使用内存传输。10 个入口均只发一次请求，没有继续读消息页，也没有提交新写入。服务端行为复用 [Thor 记录](../serve-chat-creation-history-20261217/README.md)。

## 断线后怎样查询

1. 按实际使用的 SDK、方法和路径模板筛选[矩阵](matrix.csv)。Python 同步、异步和 Node 异步在 `operation` 中分别标注。含 SDK 名的 `case` 代表原始样本，执行查询的版本看 `sdk`。
2. 带键写入使用原租户、原键、原始目标和正文查询。收到 `stored_chat_history_changed` 时停止，核实原操作，禁止去掉条件改写当前记录。未获得可靠确认时不要分派工具。具体见[元数据回执](../serve-chat-metadata-readback-20261217/README.md)和[按原操作键查回会话](../serve-stored-write-client-20261217/README.md)。
3. 启用前检查目标服务的能力。设备 rev794 主备包支持普通会话与 Chat 元数据回执。历史标识与条件读写、文件／上传会话／分片创建回执仍需要新版服务。使用 rev794 时每次生成分配唯一完成 ID。

从完整源码目录运行下列命令。第一条核对全部 938 行。第二条列出 10 条首次 GET 冲突及 10 条元数据查回冲突。第三条返回 16 条 Node 会话追加查回记录。

```bash
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/stored_write_matrix.py --error-code stored_chat_history_changed
python3 -IB tools/serve_audit/stored_write_matrix.py --sdk node-7.47.0 \
  --path '/v1/conversations/{conversation_id}/items' --operation lookup_async
```

## 证据边界

| 行数 | 来源和版本 | 复用范围 |
|---:|---|---|
| 358 | [此前发布的矩阵](../serve-file-recovery-matrix-20261217/README.md) | 逐字节保留，含 8 行 Thor TLS、100 行无模型原生 TLS、160 行离线 SDK 及 90 行离线变体 |
| 400 | [会话和 Chat 写入](../serve-stored-write-client-20261217/README.md)，`343a729e6835` | 18 个已录样本和 22 个变体，各在 10 个入口读取 |
| 70 | [条件元数据回执](../serve-chat-metadata-readback-20261217/README.md)，`bbd385eaf801` | 每个入口均含成功与冲突，以及 5 个变体 |
| 60 | [Chat 创建和回执](../serve-chat-creation-history-20261217/README.md)，`0e46c62c7934` 及配套源码 | 4 个同步 Python 和 2 个 Node 入口，每个入口 10 次调用 |
| 50 | [本次新增读取](readers.json)，`bbd385eaf801` 及配套源码 | 40 次异步 Python 成功调用和 10 次首次 GET 冲突 |

`offline_sdk` 复用保存的真实应答，`offline_variant` 对应构造的变化和反例。`sdk_post` 通过 SDK 通用 POST 发送，`resource` 使用 SDK 的资源方法。`http_attempts` 是该行的请求数。`retry_counts` 记录请求头中的计数，早期 60 条只记了调用次数的记录留空。HTTP 200 后的 `protocol` 表示读取器拒绝了不符合约定的回复。核对 SSE 时允许分片重新划分，仍要求标识、用量和终态正确。没有单独把独立 Python 客户端计作一种官方 SDK。

[离线核验](verify.py)对照历史样本摘要、完整表格、[8 项定向测试](tests.log)与[六个 SDK 进程](replay.log)。要复现本次读取，向 [replay.py](replay.py) 依次传入本机 SDK 路径配置、已解压的八文件客户端目录、空输出目录。配置的 `sdks` 将表内六个版本名映射到 Python 解释器或 Node 包目录，`node` 指向 Node 执行文件，`Q4T_SCHEMA_PYTHON` 提供项目的 schema 校验依赖。运行会拒绝覆盖现存结果。无需启动服务、加载模型或替换发行包。
