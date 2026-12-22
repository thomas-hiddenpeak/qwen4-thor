# 保留含推理或压缩条目的工具历史

[#1393](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1393) · [SDK 手册](../../SDK_METHOD_COMPATIBILITY.md#保留注册提示中的推理与压缩历史) · [回执](change-validation.json)

## 问题与边界

[模板](../../../src/server/prompt_template.cpp)只在指令和消息文本展开变量。其他历史保留字面内容，
按[输入形状](../../../src/server/contracts/openai_item_types_v1.json)核对。以往遇到推理或压缩条目，
单轮读取器可能放弃整个工具目录，续答读取器会在发送前拒绝。现在两者保留原顺序、工具选择与独立保存的引用。
推理条目必须保留 ID 和摘要数组。[输入页](../../../src/server/conversation_state.cpp)可能隐藏推理密文。
[压缩条目](../../../src/server/responses_state.cpp)省略 ID 时按公开封装核对 ID，内容认证仍由服务完成。

补充首位压缩对照时发现，缺原件也可能继续读回。按[服务实际组合的历史](../../../src/server/responses_execution.cpp)
核对，先前轮次必须是绑定原所有者且非空的独立快照。没有这段历史时需要与压缩条目对应的前文。
覆盖缺失、替换、直接输入和引用。没有调用外部工具、修改权限或启动模型。

## SDK 与交付

[已审批项目查询](../serve-verified-project-title-20261223/README.md)保留原始文档及引文。
[场景](cases.py)组合[既有记录](../serve-compaction-business-20261109/automatic.wire)和构造的历史，
仅用于客户端判定，没有把组合数据提交给服务，也不能据此推断服务端会接受任意历史与密文的组合。
[Python](client.py)四版同步异步与 [Node](client.mjs) 两版分别切换 beta 和多代理头，在项目独占租约内使用进程模拟传输。

| 对照 | 场景 | 正常交付 | 发送前拒绝 | 在首个冲突页拒绝 |
|---|---:|---:|---:|---:|
| [主线 f2d0450abde6](before.json.gz) | 16 | 0 | 640 | 0 |
| [修订后](final.json.gz) | 77 | 1,440 | 1,040 | 600 |

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1396#pullrequestreview-6468402460)后的 4 组双端反例均在原提交复现。混入文件或网页搜索及代码解释器历史时也要保留目录，
无法核验的历史须在调用 SDK 前停止。首位压缩的[前文](../../../src/server/responses_compaction.cpp)只能来自一处，
推理恢复的[缺失前缀](../../../src/server/responses_crypto.cpp)位于整个历史之前。
有同步工具尚未结算时，已出现结果或用户插话后再插入推理会违反[输入顺序](../../../src/server/responses_input.cpp)。
[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1396#pullrequestreview-6468498354)又发现
搜索和代码执行的历史结果会影响下一批调用。两端改用同一套规则处理继承和注册条目。
已复现上一批完成后误拒推理、尚有一项同步结果待返回时误放行推理。新增同轮与跨轮对照。
原 16 组中 6 组包含这种顺序，逐字段保留为拒绝案例，其余 10 组继续验证正常交付。
另补推理在用户插话前、首尾独立前文、混合搜索记录、未知条目和篡改查询等对照。
按 ID、原键只查及断线续流分别核实请求选择、起始位置、读取次数、标题和引文。
覆盖父轮和后续模板、引用、历史调用、压缩 ID、重复项、内容与类型变更。源树 Python 81 项、Node 112 项通过。

```sh
python3 -IB docs/evidence/serve-registered-history-20261223/verify.py
```

重新跑 SDK 时在项目独占租约内追加[路径表](../serve-prompt-references-20261223/README.md)。
[单轮包](../serve-history-reader-20261223/README.md)和[续答包](../serve-history-package-20261223/README.md)
分别隔离核验。标题示例仍需相同版本源码。设备包、服务状态和授权不变。
