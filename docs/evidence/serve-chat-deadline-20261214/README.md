# Chat 请求预算、预检和持久工具日志

2026-12-14，A01、A12、Q01、Q02。原生 [Chat 合同](../../../src/server/chat_contract.cpp)和 [schema](../../serve-chat-request-v1.schema.json)允许 `request_timeout_ms` 取 1 至 10,800,000 的整数。服务端和模型均未修改。客户端网络等待时间仍可独立缩短，[使用说明](../../AGENT_TOOL_CLIENT_2026-11-02.md)列出默认值与单位。

## 客户端 L1

从[原生实机短验](../serve-http-pressure-20261214/README.md)复用同一条 JSON 和一条 SSE 原始响应。模拟传输固定返回 42，检查客户端是否在发送前拒绝错误输入，以及发送时是否保持原参数。每个读取器运行 32 例。没有重新占用 GPU，也未实等三小时。

| 读取器 | 原主线和 rev782 两包 | 修复后 |
|---|---|---|
| Python | 误拒 6 例，分别为两种传输下的 2.0、1,200,001 和 10,800,000 | [12 例合法、20 例发出前拒绝](candidate.json) |
| Node [6.34.0](node-6.34.0.json) 和 [7.47.0](node-7.47.0.json) | 20 例错误输入均交给了 Fetch | 两版与 Python 结果一致 |
| Python 工具日志 | [7 份均暴露待执行工具](recovery-old.json) | [保留 2 份，拒绝 5 份](recovery-new.json) |

预检和正式发送均核对凭据、流式参数与预算。测试包括极小非整数被浮点舍入成整数的反例。恢复校验针对保存时的参数，不能用来判断远端请求是否已执行。Python 客户端 87 项、工具恢复 37 项、桥接 16 项、回执 21 项、两版 Node 各 99 项，全部通过。

## Thor 状态升级 L2

[核对已登记两包](thor.json)的清单和实际客户端文件。用临时目录和 18 份归档源码核对[四种任务的显式升级](upgrade.json)。完成、待执行、请求结果未知、工具结果未知四种状态不变。替换来源时拒绝升级。只在明确提供已知结果后继续一次模拟模型调用，未自动重放工具。另有 [4 项迁移回归](tasks.log)通过。没有操作业务任务或更换设备发行。

可在对应提交运行 `python3 -IB docs/evidence/serve-chat-deadline-20261214/verify.py`。它重放 [Python 驱动](replay.py)和[日志读取](recover.py)，核对 [Node 驱动](replay.mjs)的结果、任务来源与分发差异。
