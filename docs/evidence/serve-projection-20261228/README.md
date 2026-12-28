# Responses 输入页的调用标识与独立客户端交接

[引擎 #1712](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1712) · [工具仓 #51](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/51) · [取包及核验](../../SDK_METHOD_COMPATIBILITY.md#核对应用目录)

L1。新操作使用[工具仓 `b62cc3141`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/b62cc314117eea355708b3d7081ea4029766c48e)。
普通和 beta 输入页有一个坏条目就拒绝整页。保留上次确认的游标、原请求、选择器和授权。
仅在查清冲突后按原路径重读。不能由单页推断跨页配对，更不能由回包触发重发。

## 交付渠道

[清单与前后摘要](packages.json)记录完整工具提交和归档身份。
[原清单](clients-before.json)与[新清单](clients-after.json)分别取自两版工具仓的 `clients.json`。
引擎基线为 `250124afbcfc00e4f54be5ebb52a26187d94f487`。
仅 `write_client.py`、`write_client.mjs` 的内容变化，类型声明未变。
在已合入的工具提交上用深度 1 的干净检出生成四包，逐包检查压缩内容和解压目录。

| 用途 | 文件数 | 旧 SHA-256 前缀 | 新 SHA-256 前缀 |
|---|---:|---|---|
| 单轮 | 8 | `1840fc20adff` | `1840fc20adff` |
| 工具续答 | 10 | `7ace54658a93` | `b739ae8e07c1` |
| 项目标题 | 16 | `7c57a618775e` | `f951bce1f65f` |
| 发行记录查询 | 14 | `2f47a14b398c` | `2f47a14b398c` |

在工具仓根目录使用 `python3 -IB tools/client_handoff.py`。Batch 和 Evals 从源码使用，
另核对[许可及 17 个文件](batch-evals.sha256)。工具仓本机 207 项离线检查通过，
包括带 NumPy 和 SDK 的补验。[工具仓主线检查](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/actions/runs/52294646942)通过。
在途操作保留签发版本及整个操作目录。需要前版时从
[工具仓 `1ab1bbb6b`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/1ab1bbb6b32937f6650bbf9e52857e194510ab84)
取包并人工核对 ID。回退研发环境时两处工作流与工具提交一起还原。
配套工作区的 `tools/ci/client_handoff.py` 读取历史引擎交付记录，不能签发本次两份新包。
未变更服务端、设备或历史客户端。

## 六版 SDK 内存传输

Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步入口及 Node 6.34.0、7.47.0，
覆盖 API Key 和支持工作负载身份的组合。每版客户端共 128 个分页样本乘 18 种客户端与身份组合。
[修复前](before.json.gz)与[修复后](after.json.gz)均为模拟响应，
没有实机请求。两份变更包分别解压后重放，记录与新版源码一致。

| 逐次观察 | 修复前 | 修复后 |
|---|---:|---:|
| 合法页原样返回 | 828 | 828 |
| 异常页错误返回 | 1,368 | 0 |
| 异常页拒绝 | 108 | 1,476 |

检查请求路径、参数、游标、请求次数、多代理头与可见内容。覆盖可省略的函数结果目标、
媒体、程序父调用、搜索执行方、截图、UTF-8 字节边界和跨页重读。
调用标识按[原生输入](../../../src/server/responses_input.cpp)、
[计算机动作](../../../src/server/responses_computer.cpp)和
[工具搜索](../../../src/server/responses_tool_catalog_history.cpp)核对。
[会话归档](../../../src/server/conversation_state.cpp)仍可保留更长的 ID。
旧版允许了 2,196 次返回，其中包含误收。核验程序输出中的 `valid` 统计当版实际返回数。

按[配套工作区](../../DEVELOPMENT_WORKSPACE.md)还原本次引擎与工具提交，在该目录运行下列命令。
第一条复核两份记录、两处固定版本与四包摘要。逐一替换八个前后摘要或任一工作流版本的十个反例均被拒绝。
另两组配套单测分别通过 139 项和 128 项，覆盖写入助手及工具续答。

```sh
python3 -IB docs/evidence/serve-projection-20261228/verify.py
sha256sum -c docs/evidence/serve-projection-20261228/batch-evals.sha256
python3 -B -m unittest tools.serve_responses.test_write_client tools.serve_responses.test_tool_input_recovery
node --test tools/serve_responses/test_write_client.mjs tools/serve_responses/test_tool_input_recovery.mjs
```

[回执](change-validation.json)绑定配套程序和数据。核验程序只在工具仓提供。
实际主备和真实模型业务范围见[设备交接](../native-device-20261228/README.md)。
