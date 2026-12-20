# 逐条核对 MCP 审批决定与原提案

[#1087](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1087) · A07、A11、A12、Q01 · L1 · [应用步骤](../../SDK_METHOD_COMPATIBILITY.md#提交-mcp-审批决定)

## 使用条件

独立包 `8798a42fa951b1e4578341cac5814b86eaa4c4222ab341754125fe81668bd846` 增加 Python、Node 和 TypeScript 的本地组装入口。
[回退包](../serve-response-envelope-values-20261221/README.md) `fe9e334dc03122d6c946013a5aaf26773cc1a2c91d6ebe634cec067d895bf22a`
和 rev794 随包版需要应用手工核对并组装，也须核对已有执行回执与提案是否冲突。服务和设备未改。
[八文件清单](readback.json)中仅两个读取器和一份声明变化。单次写入助手另取同一提交的源码。

真实审批前，应用独立确认客户、原始服务配置、授权、已展示的提案和未决记录。按[原生准备逻辑](../../../src/server/responses_mcp_preparation.cpp)
逐项提交布尔决定。批次上限为 64，实际可用数还取决于[该轮调用预算](../../../src/server/responses_mcp_execution.cpp)。
[理由上限](../../../src/server/responses_mcp_state.cpp)为 65,536 个 UTF-8 字节。助手仅组装所选条目，
不代替用户决策，不验证后续完整正文、权限和当前远端状态。已送达后保留原件，结果未知时不要再次执行。

## 反例和对照

父请求带上一轮 ID 时，把原提案与同 ID 的执行回执拼入同一响应。旧读取器在两种顺序下均接受。
当前读取器拒绝这一矛盾。保留同一服务、工具和参数，只换回执的审批 ID 仍通过。
[样本](cases.py)取自[项目资料查询](../serve-mcp-approval-correlation-20261216/scenarios.py)的允许和拒绝记录。
原地址已替换为不可用的测试地址。冲突、错误和流式封装为构造条件，未执行真实工具或启动模型。

[Python](client.py) 2.8.1、2.33.0、3.42.1、3.55.1 各跑同步和异步，[Node](client.mjs) 6.34.0、7.47.0 走内存 Fetch。
普通及 beta 各 52 组，合计 1,040 组。每组先取原提案。160 组同时运行旧包对照。
其余 880 组使用新入口。各组核对方法、查询串、键、完整正文、请求数和终态。

| 情形 | 组数 | 预期 |
|---|---:|---|
| 同一 ID 既待审批又已执行或拒绝 | 80 | 旧包接受，新包拒绝 |
| 不同 ID | 80 | 两包通过 |
| 审阅快照、决定或重复有误 | 360 | 不发写入 |
| 原始允许和拒绝回执 | 80 | 各 40 组，保留调用状态、ID 与原参数 |
| 回执错配、遗漏或重复 | 320 | 停止移交 |
| 未知、键冲突、认证失败 | 120 | 各 40 组，不重发 |

520 组首次写入后模拟连接中断。每组再按原键原正文仅增加 `q4t_replay_only=true` 查询一次。无额外写入。
同名提案逆序选择、只选一项、原始参数、布尔值、理由字节边界和快照独立性由两端单元测试覆盖。

[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1088#pullrequestreview-6432060246)时，
候选 `888bb46f8bdb` 误拒仅有指令的请求，误收损坏的请求、重复标签、复用历史引用及非法 ID。
按[输入规则](../../../src/server/responses_input.cpp)、[声明绑定](../../../src/server/responses_mcp_binding.cpp)、
[历史身份](../../../src/server/responses_state.cpp)及[原生 ID](../../../include/q4t/server/application_routes.h)补齐两端单测。
覆盖显式、空和省略引用类型，分别检查同 ID 和不同 ID。用 128 位合法 ID 和多种无效值核对两处身份。
修正后重采上表的六版记录，原始反例保留在评审及单测中。

[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1088#pullrequestreview-6432077006)发现
`67a3ccafdab1` 会把非字符串的压缩内容当作已有历史。两端现按[压缩封装](../../../src/server/responses_compaction.cpp)
核对标记、可见身份以及内容非空。缺省 ID 时也核对封装中的条目 ID。两端单测保留非字符串、
空内容、错误格式、ID 冲突及三种有效 ID 写法，六版 SDK 按更新后的文件重采。内容认证由服务负责。

## 复核

从仓库根目录执行 `python3 -IB docs/evidence/serve-mcp-review-submission-20261221/verify.py`。
[复核脚本](verify.py)按原始项目记录及[观测结果](observed.json.gz)检查。重新采集时追加六版 SDK 路径表和工作目录两个参数。
路径表以 `python-版本` 对应解释器、`node-版本` 对应 SDK 包目录。工作目录下 `old`、`new` 放两个已解包版本。
脚本先核对文件摘要，采集成功后才替换观测。另将[类型用例](types.mts)复制到同级目录，分别以两版 Node SDK 运行
`tsc --strict --noEmit --skipLibCheck --target es2022 --module nodenext --moduleResolution nodenext types.mts`。
