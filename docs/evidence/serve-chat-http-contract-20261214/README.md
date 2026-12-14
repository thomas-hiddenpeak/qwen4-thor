# Chat 工具执行前的 HTTP 与请求身份检查

## 采用方式

在 rev782 上可直接使用 [Node 源码客户端](../../../tools/examples/js/chat_client.mjs)或 [Python 源码客户端](../../../tools/examples/chat_client.py)。依赖旧随包客户端时，Node 调用方需自行拦截非 200 响应、错误的媒体类型及混入错误字段的回包。Python 调用方应在请求完成前保持请求字典不变。持久化项目任务须先[审核并应用源码升级计划](../../../tools/project_tasks/README.md)。两份随包客户端保留原样。

## L1 客户端

回放原生[单工具 JSON](../serve-tool-stream-20261108/business-01/auto-json.wire)和[双工具 SSE](../serve-tool-stream-20261108/business-01/parallel.wire)。三次调用计划依次读取 MODEL，或读取 MODEL 和 ARCHITECTURE。使用内存传输，不执行工具。异常报文均由测试构造。模型发现使用单条模型记录的测试数据。

| Node 组合 | 每版例数 | rev782 和原主线 | 修复后 |
|---|---:|---|---|
| 正常或带字符集参数 | 6 | 返回原计划或模型 ID | 相同 |
| HTTP 201、202、206 | 9 | 误收 | 全部拒绝 |
| 错误媒体类型 | 3 | 误收 | 全部拒绝 |
| 缺少媒体类型 | 3 | 接受 SSE，拒绝 JSON，模型列表出错时缺少捕获记录 | 全部拒绝 |
| 成功回包还带有值为 null、false、0 或空字符串的 error | 8 | 误收 | 全部拒绝 |

两份已登记包的 Node 客户端源码摘要相同。主包使用 SDK 7.47.0，回退包使用 6.34.0，修复前的主线使用 7.47.0。新版源码分别通过两版 SDK 的全部 29 例。23 个反例均抛出 `ProtocolError`，保留完整原始回包和 HTTP 状态，只发出一次模拟请求。另有 [9 项 6.34.0 合同](old-sdk.log)覆盖预检、发现、取消、已有错误和新边界。

Python 在调用响应捕获回调之前保存本次请求的顶层字段。两份登记包和原主线均能在回调改写模型名、请求 ID 或候选数后误收错配结果。新版对 JSON 和 SSE 各拒绝 3 例。另 6 个正常用例包括回调重用字典、补写原本省略的 ID 及原样读取。所有用例逐字节核对捕获结果，并核对唯一一次模拟提交的请求。

[原始对照结果和文件摘要](thor.json) · [Node 驱动](replay.mjs) · [Python 驱动](capture.py) · [绑定文件](change-validation.json)

## L2 持久任务

以 [#551 合并时的源码](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/d16ee2e909d0b79f4ae631933a77a44ac4d82cba)写入四份独立 SQLite 任务，核实来源和快照后用新源码生成迁移计划，应用两次以确认幂等。四种状态、已有记录和预算保持。请求结果未知和工具结果未知均未重试，已完成任务可直接读取，仅已保存工具结果的任务在显式续答时发出一次模拟请求。工具重复执行次数为零。变造来源遭拒。使用真实项目文件和测试传输，未迁移用户数据库，没有更换协议、模型、客户或证书，也没有启动 GPU 模型。

[升级记录](upgrade.json) · [历史写入和升级检查](../serve-task-source-upgrade-20261214/verify.py) · [原版运行源码](source-history.tar.gz)

## 离线核对

仓库根目录下执行以下命令。将最后一条的 SDK 目录和版本同时换成 6.34.0 可核对另一版本。历史回执按其对应提交核对。

```sh
p=docs/evidence/serve-chat-http-contract-20261214
python3 -IB "$p/verify.py"
python3 -IB "$p/capture.py" tools/examples docs/evidence/serve-tool-stream-20261108/business-01
python3 -IB "$p/verify.py" "$Q4T_NODE_SDK_DIR" 7.47.0
```
