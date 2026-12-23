# 程序回填后的下一次调用

[#1453](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1453) · [操作方法](../../SDK_METHOD_COMPATIBILITY.md#在续答中保留程序派发原件) · [L1 回执](change-validation.json)

早先只在组装结果时核实程序原件，查回下一轮时可能接受原程序没有声明的函数。现在按程序保留当时的工具声明和输入约束。当前请求中同名工具的权限不能替换原声明。

[来源](source.json.gz)取自 [#1292 的固定父响应派生样本](../serve-program-dispatch-20261222/cases.py)中的 `previous_response_id/original/resolved` 和[已有查回能力声明](../serve-followup-resume-20261223/cases.py)的 `video/key`。
原资料查询读取的是当时的登记 792。后续函数、第三轮、输入页和注册选择都是[合成对照](cases.py)，没有加载模型、访问服务器、重新执行工具或写入存储。

## 验收结果

[基线](before.json.gz)来自 `5c48aecf3c0a006d5012cdfde37ff7c9da756218`。[候选](after.json.gz)使用相同输入。每版 3 种原件来源 × 3 种查回方式 × 5 种结果 × 2 种路由 × 10 种 SDK 运行方式。
四版 [Python](client.py) 分别同步、异步，两版 [Node](client.mjs) 各运行一次。按 ID、原操作键、SSE 事件 1 之后分别查回，均覆盖普通和 beta。

| 场景 | 每版组合 | 基线 | 候选 |
|---|---:|---|---|
| 正常调用 | 180 | 两页核对后交付 | 路径和结果相同 |
| 改名、翻转异步标志 | 360 | 误交付 | 第一次返回即拒绝 |
| 增加声明不允许的参数 | 180 | 误交付 | 第一次返回即拒绝 |
| 更改最后一页的回填值 | 180 | 拒绝 | 相同位置拒绝 |

两端适配器逐次断言原键请求除仅回放标志外与最初提交相同，断点原件保持不变。[校验](verify.py)逐项核对方法、路径、选择器、页序和错误原因。
首次改动要求原始请求显式提供工具，导致合法的注册默认声明被拒绝。保留的 `registered` 组覆盖这项回归。绑定独立模板版本后重新比对。两端单元另验分批追加、异步回填、新旧程序同轮接续、上次省略的调用 ID、多个程序结束和模板替换。

在本提交执行 `python3 -IB docs/evidence/serve-followup-program-20261223/verify.py` 复核留存记录。
[首轮独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1454#pullrequestreview-6476039281)发现父轮模板生效的审批与新程序同时出现时，下一次读取会丢失原提案。
该组合在两端单元中先复现，再验证有效原件和提案缺失、错配、跨轮反例。上面的 900 个 SDK 组合不包含该项。
[声明样例](options.mts)与此前的[程序](../serve-program-dispatch-20261222/options.mts)、[断点](../serve-followup-resume-20261223/contract.mts)样例均通过 TypeScript 5.9.3 严格检查。
八文件包另有 [Python](reader.py) 和 [Node](reader.mjs) 各 12 个读取检查，使用调用方提供的原件。工具续答助手只在十、十六文件包和源码中。
