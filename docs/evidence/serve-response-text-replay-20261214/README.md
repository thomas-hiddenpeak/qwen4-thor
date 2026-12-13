# Responses 流式文字和终态的一致性

2026-12-14，A07、A12、Q01、Q02。此组为客户端 L1，使用已有实机响应。未启动模型或更换 rev780 的主包与回退包。

## 已复现的问题

[项目资料查询](../serve-response-result-binding-20261214/README.md)的真实 48 帧 SSE 中，标题和文档引用一致。只把第 8 号事件中的 ` MODEL` 改为 ` OTHER` 后，显示内容会变成 `OTHER.md`。旧客户端仍交付含 `MODEL.md` 的成功终态并把游标推进到 47。此差异来自故障注入。没有观察到原服务返回错误标题。

新版 Python 同步、异步和 Node 读取器在传入带 `stream: true` 的原请求时，检查完成响应的消息 ID、输出和部件位置、文字或拒答类型、分片、部件和整条消息。上例会被拒绝，游标留在消息之前的 1。读到中断时可从同一位置重读。用旧游标进入消息中段时只核对收到的区间，完整核对需要从头读。已显示的文字无法撤回，应用应等待读取器成功后再采用结果。[接入说明](../../../tools/serve_responses/README.md#visible-answers-and-resumable-streams)

## 范围及复核

[测试矩阵](replay.py)还使用 [24 帧语音原件](../serve-responses-audio-20261212/wire.json.gz)。两组原件逐一覆盖全部 72 个断点的重新连接、已有游标和同 ID 历史查询。拒答和损坏的帧是派生样本。三个读取路径[修复前](before.json)均接受 30 组，现[保留 6 组并拒绝 24 组](after.json)。四版 Python 和两版 Node SDK 使用本地传输，[逐组结果](sdk.json)一致。初次回放时旧测试脚本错误地要求普通 JSON 补查也传续读位置。新的 [Python](transport.py) 和 [Node](transport.mjs) 验证器分别断言续流的查询位置、普通补查不带该字段、请求次数和最终游标。

失败或预算截断保留诊断文字。本次核对文字一致性，不判断引用的真实性、JSON 业务字段或听感。未提供流式选项的现有调用保留原行为。rev780 可配合源码读取器使用，必须使用随包读取器时纳入下一次综合发行。

在本提交的根目录执行 `python3 -IB docs/evidence/serve-response-text-replay-20261214/verify.py` 可复核三个路径和保留的 SDK 判定。
