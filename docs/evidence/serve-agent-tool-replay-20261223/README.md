# 回复中的应用工具归属

[#1451](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1451) · [使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对工具调用归属) · [L1 回执](change-validation.json)

[原始调用和回填](../serve-agent-custom-route-20261223/README.md)来自同名工具实机验收。本次没有加载模型或访问真实服务器。
[用例](cases.py)逐一截取前 1 至 15 个事件，从最后核验的游标查回后缀。另核对普通 JSON 查回、署名冲突、相同回显和无关扩展。
使用四版 [Python](client.py) 的同步与异步入口、两版 [Node](client.mjs) 的异步入口。对每项分别使用具名多代理请求头和该请求头加 beta 查询。
每项模拟一次 GET，检测交付前能否构造唯一的应用工具结果。没有执行新工具或发送写入。

[原读取器](before.json.gz)和[新读取器](after.json.gz)各 1,760 项。原先误交付的 1,120 项已拒绝，已有的 160 项拒绝保持。
1,180 个流式冲突都停在事件 1，100 个 JSON 冲突均未交付。480 个合法组合的查回路径、游标和结果一致。
两端单元另查普通函数、从参数开始的后缀、旧名称、程序子调用和 SDK 显式扩展。
异步标志另有两端用例，检查显式布尔值、冲突、数值、空值和线上别名。上面的 1,760 项没有单独改变异步标志。
项目读取仍以 `lookup_invalid` 报告外来函数，读取器会在创建执行记录前拒绝。
[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1452#pullrequestreview-6475735439)发现不含工具事件的中断回执会漏查归属。
两端另用单元覆盖取消结果查回、失败与截断的仅终态续读。冲突保留事件 4，合法的失败和截断可确认到事件 5。按 ID 查回取消结果不增加事件号。

初版夹具把单独查回 JSON 中换成另一合法值的调用 ID 当作可识别冲突。仅有原请求时没有预先知道的调用 ID。
单独查回改验空 ID，跨事件仍检验换成另一合法 ID。业务侧另存原操作和调用 ID 后再判断是否已执行。

在此提交运行 `python3 -IB docs/evidence/serve-agent-tool-replay-20261223/verify.py` 可复核保留结果。
[八文件包](../serve-agent-tool-replay-reader-20261223/README.md)、[十文件包](../serve-agent-tool-replay-package-20261223/README.md)与[十六文件包](../serve-agent-tool-replay-title-20261223/README.md)分别提供隔离回放和原版回退入口。
