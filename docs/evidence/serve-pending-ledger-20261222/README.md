# 后台项目查询的轮询 ID 和本地工具记录

[#1296](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1296) · A07、A08、A12、Q01 · L1
基线 `776a335d0ed9b33634e9f58502be9e739e167bf0`。[八文件包](readback.json) `1d2d281427a3`，回退 [`cd718d21ebdf`](../serve-cancel-preflight-20261222/README.md)。
[使用方法](../../SDK_METHOD_COMPATIBILITY.md#按创建键或-id-查回)

## 为什么不能直接轮询

继续查询项目登记时，应用持有创建键或已知任务 ID。即使挂起快照与请求表面相符，取错的本地历史也会把结果归给另一条任务。旧包在检查历史之前就抛出带 ID 的 `ResponsePending`。现先按[取消前使用的本地记录](../serve-cancel-preflight-20261222/README.md)核账，再交出轮询 ID。按键查回的 JSON 出错时不把首次读到的 ID 写入异常。已知 ID 查询保留调用方的原目标。

终态也不能使用上一响应的 ID。初版只查挂起任务，补做已完成回执时复现了这条遗漏。此前版本的错误和本轮修复分别见[旧包](old.json.gz)与[新包](new.json.gz)。原始派发仍按已有声明独立核对。无法推断未提供的历史或实际租户归属。[流式断点](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1298)另验。

## 非空的挂起快照

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1299#pullrequestreview-6454754050)发现，所有挂起样本都清空了输出。实际上 [MCP 执行](../../../src/server/responses_mcp_execution.cpp)会在调用前持久化 `calling`，[程序执行](../../../src/server/responses_program_execution.cpp)也能先发布子调用。本地审批指向 read，回包实际调用 other，首版仍交出 ID。已补齐目标、决定、参数、程序归属和历史结果的对照。只有本地参数片段时，两端的已知前缀也必须相容。终态没有工具输出时仍核对审批记录。

第一份结果夹具缺少完成状态，正反例同时被形状校验拒绝。另一个父调用夹具共享了本地历史的对象。现明确补入 `completed`，仅替换回包中的父调用字段，逐项检查报错原因。

[第二轮复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1299#pullrequestreview-6454848659)找到首次工具搜索被误拒、未收齐参数就能复用历史 ID 和 MCP 调用中参数变长三个问题。在[启动搜索](../../../src/server/responses_tool_search_output.cpp)和[记录输出](../../../src/server/responses_tool_search_execution.cpp)之间核实原生标记。现在按执行模式检查初始空对象，按可见标识确认历史归属。MCP 进入 `calling` 后按完整原文比对已知参数。第一版完成态搜索反例缺少用量明细，改用原回执用量后核实仍拒绝未闭合的搜索。

## 六版 SDK 对照

[样本](cases.py)从后台取消夹具构造。19 类挂起记录分别测试排队和生成中，另有 6 类完成记录、44 类非空生成中记录及 2 类已取消记录。每类状态走普通及 beta、按创建键和按已知 ID 共四条路径。使用 Python 2.8.1、2.33.0、3.42.1、3.55.1 同步及异步和 Node 6.34.0、7.47.0 共十种组合。

| 结果 | 每包组数 | 旧包 | 新包 |
|---|---|---|---|
| 合法挂起、部分记录或未传历史 | 480 | 交出轮询 ID | 一致 |
| 已知记录、格式、审批、审核模式或前序 ID 冲突 | 960 | 交出轮询 ID | 拒绝 |
| 生成中有相容的工具记录 | 320 | 交出轮询 ID | 一致 |
| 生成中出现冲突的工具记录 | 560 | 交出轮询 ID | 拒绝 |
| 空输出取消与本地审批相符 | 40 | 取消 | 一致 |
| 空输出取消与本地审批冲突 | 40 | 取消 | 拒绝 |
| 搜索启动、直接调用及 MCP 的相容输入 | 360 | 交出轮询 ID | 一致 |
| 执行方式、调用 ID、搜索启动参数或 MCP 原文冲突 | 520 | 交出轮询 ID | 拒绝 |
| 任务已完成但搜索仍在启动 | 80 | 拒绝，其中 40 组异常带首次看到的 ID | 拒绝，仅保留已知 ID |
| 合法完成 | 40 | 完成 | 一致 |
| 完成任务沿用上一响应 ID | 40 | 完成 | 拒绝 |
| 回执错配或完成任务沿用原派发 ID | 160 | 拒绝，其中 40 组异常带首次看到的 ID | 拒绝，仅保留已知 ID |

[Python](read.py)和 [Node](read.mjs)使用进程内模拟传输，将 SDK 重试上限设为 2。每包 1,800 组只按原键发一次带 `q4t_replay_only` 的 POST，1,800 组只按原 ID 发一次 GET。核对路由、查询、正文及重试次数。没有实际网络请求、模型启动、工具执行或设备变更。另有 [1,520 组取消回放](adjacent.json.gz)和[上一包](../serve-cancel-preflight-20261222/new.json.gz)完全一致。读取器单元通过 Python 495 项和 Node 475 项。

在本提交根目录运行 `python3 -IB docs/evidence/serve-pending-ledger-20261222/verify.py`，核对源码、输入和逐项结果。重新[采集](collect.py)时依次传入六版 SDK 路径表、含 `old` 和 `new` 两个解包目录及对应带同名前缀加连字符压缩包的工作目录、组别和新输出文件。组别可选 `old`、`new` 或 `adjacent`。使用自有工作目录，保留已提交的原始回执。
