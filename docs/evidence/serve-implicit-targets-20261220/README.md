# 会话追加后查回未指定目标的函数结果

2026-12-20 · [#991](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/991) · A07、A08、A12、Q01 · L1 · [调用方法](../../SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果) · [回执](change-validation.json)

## 使用和回退

[独立包](readback.json) `2f7e9652445835b08d6bbff0d4980b9f06726f4a1914b888af286aa94e8cfbd3` 只更新两个 Responses 读取器。
按[生成步骤](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)取同版文件。可用于 rev794，未替换设备程序。
[上一包](../serve-call-history-20261220/README.md) `cc4162a9b158e496eef48002598e59c78a92d4b86b3ea212e1ad8e95d07a1289` 可回退。
回退前保留操作键和每项原结果。旧包需自行核对前序调用键和父程序。新请求宜明确指定目标，既有未决操作保持原样。

## 场景

同一追加页里，一个函数和一个自定义工具先后占用同一个调用键。另一个函数名为 `version`，
结果只给出函数名和内容。旧包接受指向唯一同名函数的回执。
另一种错配是程序 p 发出调用，程序 q 回填结果。两者都会使
[原生选择器](../../../src/server/tool_result_contracts.cpp)拒绝后续推断。
现在先在目标结果之前的可见行核对全体函数和自定义工具的身份，再按父程序、名称与命名空间选择未回答的函数。

显式结果、结果之后才发生的歧义、已存条目的原绑定分别核对。找不到可见候选时仍允许目标来自之前的会话。
推断出页外直接调用后，该调用键不能同时绑定本页后续的直接调用或另一份结果。
这条检查不适用于只有显式结果的归档片段。
同页有多次推断时，先用所有推断结果确认哪些调用必然来自页外，再按顺序核对可见行。
缺失的名称与命名空间保留未知。早先的选择条件若必然覆盖第二个候选，或历史键在下次推断前已被复用，则拒绝。
查回页无法证明隐藏历史中没有冲突，也无法替代私有程序授权或应用的工具执行记录。
拒绝时保留未决状态，不执行工具、不创建新操作。

## 核验

[探针](selector.cpp)直接调用 `ResolveFunctionOutputIds`、`BindToolResultContracts` 和 `CheckConversationToolResults`。输入模拟相应的规范化字段，输出记录目标或具体错误位置。
214 组含字符串、类型化结果、缺省和空选择字段、跨父程序、键复用、先给显式结果、可见与不可见历史。
错误目标或内容反例只改返回页。原生步骤覆盖目标与公开绑定，完整回执另核正文。本组没有外部工具声明或私有程序合同。
本次没有写入服务、发起真实网络请求或加载模型。

[对照记录](observations.json.gz)覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步，Node 6.34.0、7.47.0。
合计 2,140 组新旧包对照，每次均按原路径、原键、原正文加 `q4t_replay_only` 查询一次，SDK 的原重试设置不变。
新版修正 1,000 组误收，1,040 组合法结果和 100 组原有拒绝均保留。
[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/992#pullrequestreview-6428540848)后新增的 32 个原生样例包含 22 个冲突。
[首审包](first.json)在十种运行方式下均误收这些冲突，最终版拒绝这 220 组并保留另外 100 组合法对照。
[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/992#pullrequestreview-6428560831)补充 94 个多次推断样例，含 42 个冲突。
[复审包](second.json)误收 420 组，最终版全部拒绝，另 520 组合法场景不变。
另重放[已存原件](../serve-original-result-recovery-20261219/README.md)的 1,340 组不传原件和 1,560 组带原件观察，
含 220 组在本地拒绝的无效原件。两端读取器测试 286 + 280 项通过。Python 保留[已有请求校验器](../../../tools/serve_protocol/response_tools.py)传入空前缀的位置参数。

从仓库根目录执行 `python3 -IB docs/evidence/serve-implicit-targets-20261220/verify.py` 独立复核。
重新采集需准备按版本指向 Python 解释器或 Node 包目录的 SDK 清单，及按摘要解开的基线、首审、复审和最终独立包。

```bash
d=docs/evidence/serve-implicit-targets-20261220
w=.q4t-work/serve-implicit-targets-20261220
mkdir -p "$w"
# 在 "$w/old"、"$w/first"（提交 908e4298e）、"$w/second"（1ab458fe8）和 "$w/new" 下分别保留原目录结构。SDK_PLAN 为上文的清单。
g++-14 -std=c++23 -Wall -Wextra -Werror -O1 -ffunction-sections -fdata-sections \
  -Iinclude -Isrc/server "$d/selector.cpp" src/io/json.cpp src/trace/sha256.cpp \
  src/server/{tool_result_contracts,tool_result_schema,input_snapshot_bindings,output_schema}.cpp \
  src/server/{schema_graph,schema_decimal,http_response,grammar_process,worker_io_broker}.cpp \
  -Wl,--gc-sections -o "$w/selector"
python3 -IB "$d/verify.py" "$SDK_PLAN" "$w"
```
