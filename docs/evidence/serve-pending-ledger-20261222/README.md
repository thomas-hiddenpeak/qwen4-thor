# 后台项目查询的轮询 ID 和本地工具记录

[#1296](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1296) · A07、A08、A12、Q01 · L1
基线 `776a335d0ed9b33634e9f58502be9e739e167bf0`。[八文件包](readback.json) `047335cf99f8`，回退 [`cd718d21ebdf`](../serve-cancel-preflight-20261222/README.md)。
[使用方法](../../SDK_METHOD_COMPATIBILITY.md#按创建键或-id-查回)

## 为什么不能直接轮询

继续查询项目登记时，应用持有创建键或已知任务 ID。即使挂起快照与请求表面相符，取错的本地历史也会把结果归给另一条任务。旧包在检查历史之前就抛出带 ID 的 `ResponsePending`。现先按[取消前使用的本地记录](../serve-cancel-preflight-20261222/README.md)核账，再交出轮询 ID。按键查回的 JSON 出错时不把首次读到的 ID 写入异常。已知 ID 查询保留调用方的原目标。

终态也不能使用上一响应的 ID。初版只查挂起任务，补做已完成回执时复现了这条遗漏。此前版本的错误和本轮修复分别见[旧包](old.json.gz)与[新包](new.json.gz)。原始派发仍按已有声明独立核对。无法推断未提供的历史或实际租户归属。[流式断点](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1298)另验。

## 六版 SDK 对照

[样本](cases.py)从后台取消夹具构造。19 类挂起记录分别测试排队和生成中，另有 4 类完成记录。每类状态走普通及 beta、按创建键和按已知 ID 共四条路径。使用 Python 2.8.1、2.33.0、3.42.1、3.55.1 同步及异步和 Node 6.34.0、7.47.0 共十种组合。

| 结果 | 每包组数 | 旧包 | 新包 |
|---|---|---|---|
| 合法挂起、部分记录或未传历史 | 480 | 交出轮询 ID | 一致 |
| 已知记录、格式、审批、审核模式或前序 ID 冲突 | 960 | 交出轮询 ID | 拒绝 |
| 合法完成 | 40 | 完成 | 一致 |
| 完成任务沿用上一响应 ID | 40 | 完成 | 拒绝 |
| 回执错配或完成任务沿用原派发 ID | 160 | 拒绝，其中 40 组异常带首次看到的 ID | 拒绝，仅保留已知 ID |

[Python](read.py)和 [Node](read.mjs)使用进程内模拟传输，将 SDK 重试上限设为 2。每包 840 组只按原键发一次带 `q4t_replay_only` 的 POST，840 组只按原 ID 发一次 GET。核对路由、查询、正文及重试次数。没有实际网络请求、模型启动、工具执行或设备变更。另有 [1,520 组取消回放](adjacent.json.gz)和[上一包](../serve-cancel-preflight-20261222/new.json.gz)完全一致。读取器单元通过 Python 493 项和 Node 473 项。

在本提交根目录运行 `python3 -IB docs/evidence/serve-pending-ledger-20261222/verify.py`，核对源码、输入和逐项结果。重新[采集](collect.py)时依次传入六版 SDK 路径表、含 `old` 和 `new` 两个解包目录及对应带同名前缀加连字符压缩包的工作目录、组别和新输出文件。组别可选 `old`、`new` 或 `adjacent`。使用自有工作目录，保留已提交的原始回执。
