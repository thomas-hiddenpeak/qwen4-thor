# 直接工具与程序子调用的发布状态

[#1039](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1039) · L1 · [取包与回退](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)

在 `3a79c0d32`，读取器接受开始即标为 `completed` 的直接调用。若把参数的一部分从增量移到开始项，或将程序发布的一段完整参数拆成前缀和后续增量，拼接结果与终态仍可相同。旧读取器会交出这些调用。
[原生参数生成](../../../src/server/responses_output.cpp)、[程序发布](../../../src/server/responses_program_output.cpp)和[持久回读](../../../src/server/responses_api.cpp)区分两种来源。

* 直接调用的开始项只提供空参数，状态若提供应为 `in_progress`。从参数中途续读时按实际看到的片段核对。
* 程序子调用一次给出完整内容，状态若提供应为 `completed`。断线后查到更长的内容或在续读中收到新增字节都要报错。
* 结束项不能仍在进行中。明确未完成的调用不能与参数已结束的事件同时出现。公开自定义项可以省略状态。此前未收到的事件无法通过单次读回还原。

## 复核

[夹具](cases.py)复用[主备两份发行查询](../serve-responses-stored-terminal-20261211/packaged-lookup-http.json.gz)和[程序子调用归档](../serve-programmatic-qualification-20261115/qualification.tar.gz)中的 `managed-version-02/execution/namespace-call`。
三条原生函数流保留原文，自定义工具、并行位置、状态变化、增量拆分、中断、续读和同 ID 回查由原始记录构造。
[Python](read.py) 2.8.1、2.33.0、3.42.1、3.55.1 同步与异步，[Node](read.mjs) 6.34.0、7.47.0 各回放 151 组，普通及 beta 读取均通过内存传输。
只比较实际可交出的调用，不执行工具。断流回查走普通接口。

| [新旧包对照](observations.json.gz) | 组数 | 结果 |
|---|---:|---|
| 直接调用、并行调用、程序子调用 | 280、20、100 | 原先会交出调用，新版拒绝并保留已确认位置 |
| 中断后矛盾的结束状态 | 320 | 原先会确认终态，新版报协议错误 |
| 合法调用与合法未完成输出 | 450、80 | 保留调用身份与内容，未完成时没有可分派调用 |
| 已有拒绝 | 260 | 两版均拒绝 |

每组比较发送次数、可见调用的类型、名称、调用 ID 和原始参数，以及游标终态与位置。
在本提交执行 `python3 -IB docs/evidence/serve-tool-lifecycle-20261220/verify.py` 核对[八文件清单](readback.json)与 1510 组记录。
追加工作目录和 SDK 路径可重新回放，目录约定见[前版复核说明](../serve-tool-event-name-20261220/README.md#本地复核)。
旧包取自提交 `3a79c0d323a026c94461448229d243701e3174d8`。回退到 `fe4816b8915f` 后，调用方按原事件复核上述状态。
设备 rev794 及其随包客户端未变。无新的服务请求或模型启动。
