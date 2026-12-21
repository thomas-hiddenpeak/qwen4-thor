# 按已存响应 ID 核对断点前的工具顺序

[#1133](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1133) · A07、A12、Q01 · 2026-12-21 · L1

[用户操作](../../SDK_METHOD_COMPATIBILITY.md#按原-id-复核工具事件顺序) · [核验回执](change-validation.json) · [独立包](readback.json) · [SDK 索引](sdk.csv) · [恢复明细](matrix.csv)

## 哪些调用要复核

项目查询同时使用文件搜索和客户端函数 `lookup`，服务端工具额度为一。若函数与文件搜索在同一步产生，函数需要 `path`。
若上一步已经用完额度，在非严格提示模式中下一步可以只提供 `{}`。两次调用的终态和最后几个事件可以完全相同。
[前次逐截点证据](../serve-constrained-function-arguments-20261221/README.md#连续续流的全部截点)中，丢失搜索或 MCP 完成事件后，
单独续读仍有 240 次无法发现同批的参数不合约。

新入口只对已存的流式请求发起一次完整 GET。复用原始请求、同一 ID、请求选项和本地可信历史，
使用独立游标从 0 号 `response.created` 到流结束逐项核对。已确认的进度必须相符。
已有终态时要求原终态序号一致，并与应用传入的 `observed` 比较状态、创建时间、模型、父响应、会话、提示、工具设置、文本设置与有序输出，
包括调用 ID 和参数原文。无终态的游标必须被新终态严格越过。已观察到的终态可在按 ID 回查后传入。
同一 ID 复核依赖服务仍保留可信的完整流和同一投影。数字位置不能证明先前请求，旧检查点不能恢复未保存的模板设置。
不替换原游标，不自动派发或重新写入。保留执行台账，未通过时暂停处理。

## 对照结果

[SDK 回执](sdk.json.gz)在 Thor 本机使用六个已安装的 SDK 及内存传输。
Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步与异步，以及 Node 6.34.0、7.47.0。
每次先做原有续读或断流查回，再用同一游标显式复核。第二个动作由测试驱动单独发起。
普通与 beta 各占一半。未访问真实服务、执行工具、启动模型或切换设备。

| [样本](scenarios.py) | 次数 | 原读法 | 完整回放 |
|---|---:|---|---|
| 合法的同批或后续调用 | 2,760 | 交付 | 交付 |
| 同批缺项且可见先后 | 680 | 拒绝 | 拒绝 |
| 同批缺项但已错过托管完成事件 | 240 | 交付 | 拒绝 |
| 归档项目工具调用及结构化回答 | 40 | 交付 | 交付 |
| 更换 ID、调用或参数，缺帧、截断、迟到事件、终态错位 | 160 | 原流合法 | 拒绝 |

3,680 个截点先核对[既有余流结果](../serve-constrained-function-arguments-20261221/cuts.json.gz)，
再按[原生对照](../serve-constrained-function-arguments-20261221/ordering.json.gz)核对整流。
[项目调用](../serve-prompts-business-20261110/background-replay.wire)和[项目回答](../serve-program-choice-20261216/http.json.gz)
来自两份历史业务记录，独立核对，未把两次操作拼成一个会话。
[160 条明细](indexed.json.gz)是上述回放的子集，补采方法、路径、选择器、SDK 入口和重试计数。
每条只有一次 GET，未带 `starting_after`，重试计数为 0。保留[上次 4,724 条明细](../serve-file-content-20261221/matrix.csv)后新增 160 条，
总计 4,884 条，beta 692 条。原先仅有单次发送记录的 120 组仍保持原分类。

[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1134#pullrequestreview-6434142360)给出注册提示的另一组反例。
初版交接检查拒绝了错位的回退登记，提交 `fe4045f44` 恢复上一份完整记录。
该版的[回放结果](review.json.gz)仍错误放行 140 次，已单独保留。
用同一组归档提示的变体补验 180 次，最后 40 次合法回放通过，80 次父响应、会话、模型或时间冲突被拒绝，
40 次缺失全部函数事件被拒绝，20 次已核对的进度变为工具起始事件被拒绝。
内存游标会保留已见的身份摘要及创建时间。旧检查点仍依赖首次快照和应用账本。
复核了前述 3,880 组及 160 条索引子集，结果与首版一致。

[读取器单测](units.json)共 736 项。恢复矩阵与单次发送指南共 73 项。TypeScript 5.9.3 严格检查[入口和反例](types.mts)。
本机首次复核时精简工作区缺上版包清单，指南检查也缺历史回执。取回同一提交的文件后分别复核通过。

## 获取、回退和复核

[独立包](readback.json) SHA-256 为 `c1900b55043ae810e6b74c9ea29a6b32efb2099182e24bffe8bf8eacf82b2def`。
在合入版本运行 `python3 -IB tools/ci/client_handoff.py --build` 获取。回退到 `278304ac7d74e71a570264526cc0bd2cabc7231cac81650342fcd0c87a45b5c7`
或使用 rev794 随包读取器时，应用要自行取得完整事件和旧终态核对。保留原包、同一租户的原请求、检查点及调用记录。
既有续读接口和检查点格式未改。没有完整流的场景不在该入口的证明范围内。

在仓库根目录复核归档数据。重新执行 SDK 回放时，`root` 指向已核验的包解压目录，
`sdk` 指向以 `python-版本` 和 `node-版本` 为键、本机 Python 解释器或 Node openai 目录为值的 JSON 路径表。

```bash
d=docs/evidence/serve-stored-tool-order-20261221
python3 -IB "$d/verify.py"
out=$(mktemp -d .q4t-work/order.XXXXXX)
python3 -IB "$d/run.py" "$root" "$sdk" "$out/sdk.json"
python3 -IB "$d/run.py" "$root" "$sdk" "$out/indexed.json" --indexed
python3 -IB "$d/run.py" "$root" "$sdk" "$out/review.json" --review
```
