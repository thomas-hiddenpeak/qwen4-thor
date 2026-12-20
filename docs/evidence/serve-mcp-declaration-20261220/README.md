# 移交 MCP 审批与回执前核对工具声明

2026-12-20 · [#1019](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1019) · A01、A07、A11、A12、Q01 · L1

[项目资料查询](../serve-mcp-business-20261116/README.md)先列出工具并要求审批，再产生同意或拒绝的回执。
旧读取器会核对实际调用，却仍会接受将回包 `tools` 内的审批方式改成 `never` 的记录。
只改服务标签、工具过滤条件、调用方或延迟加载也能复现。应用据此展示的审批范围可能有误。

## 使用和回退

传入本轮原请求和[已核对的提案](../../../tools/serve_responses/README.md#checking-an-mcp-approval-result)。
[原生规划器](../../../src/server/responses_mcp.cpp)移除授权和请求头，保留服务目标和策略。
[响应生成](../../../src/server/responses_execution.cpp)返回初始声明，执行时另有实际可用目录。
按请求中函数、自定义工具和 MCP 的顺序核对声明。MCP 核对标签、服务说明、允许工具、审批规则、
调用方和延迟加载。明确给出 URL、连接器或隧道时还需目标种类和值相同。核对状态只保留目标摘要。
回包声明中出现授权或请求头即停止。精简通知可省略声明。脱敏请求未保留目标时无法确认原目标。
遇到冲突保留原操作和最后确认的游标，先查回执。读取器无法撤销已执行的远端操作。

[生成独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)并核对[八文件摘要](readback.json)。
`11c16590b875` 只变更 Python 和 Node Responses 读取器。回退至
[`6fc2bc7726b8`](../serve-response-operation-20261220/README.md) 时应用自行核对 MCP 声明。保留在途任务的签发版本。
rev794 主备包和旧内置客户端保持原状。

## 首轮评审后的修正

[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1020#pullrequestreview-6429471097)后在 `f45c4ba78` 复现两项遗漏。
只收到终态时，先核对工具规则再绑定游标的响应 ID。发生冲突应立即停止读取，空游标仍可接正确的 ID。
合法终态后断线则保留 ID，重读成功再提交序号。Node 按序列化行为跳过请求中值为 `undefined` 的目标，
保留对显式空值、多目标和异常回包的拒绝。新增的两端单元覆盖上述行为。
六版 SDK 回执复核与首轮 2,400 组逐项一致。这些回执使用预先给定 ID，首帧绑定另由单元覆盖。

## 验收和限制

[复核程序](verify.py)使用已有[业务样本构造器](../serve-mcp-approval-correlation-20261216/scenarios.py)，
用保留域名代换地址。提案单读时去掉请求中的结构化终答要求，原提案另由同一 SDK 读回核对。
审批后覆盖 JSON、进度事件、完整流、从序号 5 续流和断流按原 ID 补查。事件切片、目标替换和冲突均为构造。
使用已有 [Python](../serve-mcp-approval-correlation-20261216/python.py) 与
[Node](../serve-mcp-approval-correlation-20261216/node.mjs) 内存传输，未连接原服务器、模型或工具。

首次构造的进度记录缺失 `object`，两个包均按既有合同拒绝。改用完整资源生成无输出的进度快照后，
首批 2,180 组符合预期。最终加入两种 `read_only` 反例，以下只计最终数据。
Python 2.8.1、2.33.0、3.42.1、3.55.1 分别同步与异步，Node 6.34.0、7.47.0 各一路。
每路 240 例，逐项核对状态、响应 ID、读取顺序与游标。[2,400 组新旧包对照](observations.json.gz)中，
660 组合法声明两端均接受，1,650 组冲突由误收变为拒绝，90 组实际调用或提案错配继续拒绝。

在对应提交运行 `python3 -IB docs/evidence/serve-mcp-declaration-20261220/verify.py` 复核。
重采时再传工作目录和 SDK 路径表。目录内应有按上述摘要生成的 `old.tar.gz`、`new.tar.gz`
与同名解包目录 `old/`、`new/`。路径表以程序中的六个版本标签为键，值分别指向 Python 解释器和 Node 包目录。
[验证回执](change-validation.json)固定输入、客户端及证据。此处不覆盖设备发行、真实外部连接器或跨服务执行保证。
