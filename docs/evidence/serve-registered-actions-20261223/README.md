# 注册提示中保留已经结算的客户端动作

[#1397](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1397) · [调用说明](../../SDK_METHOD_COMPATIBILITY.md#读取注册提示中已结算的客户端动作) · [验证回执](change-validation.json)

应用查询项目资料时，注册版可能已有历史调用和结果。读取器以前在 SDK 调用前拒绝整单。
现在 Python 和 Node 在同一个输入顺序内核对已结算的补丁、计算机、Shell 和本地 Shell 历史，
保留目录、选择与原始请求。动作文字保持字面值，不重新执行历史内容。

## 核对依据

* [模板注册与展开](../../../src/server/prompt_template.cpp)只展开指定消息。登记本身不能证明后续请求的引用和工具顺序可用。
  对照[输入类型](../../../src/server/contracts/openai_item_types_v1.json)、[默认值和 ID](../../../src/server/responses_state.cpp)、
  [历史批次和结果](../../../src/server/responses_input.cpp)及[公开投影](../../../src/server/conversation_state.cpp)。
* 计算机动作按[原确认项](../../../src/server/responses_computer.cpp)核对，缺失与冲突均拒绝。
  [本地 Shell](../../../include/q4t/server/local_shell_history.h)核对当前调用的别名。结果条目使用独立 ID 且缺少目标时，按原件完整匹配。
  补丁失败仍属已返回结果。注册模板里的结果只能配对同一段历史的调用，不能占用上一轮正在等待的 ID。
* [场景](cases.py)用已有 [Shell 读记录](../serve-shell-history-20261126/history.json)、
  [计算机输入](../serve-native-computer-20261221/inputs.jsonl)、[本地回执](../serve-local-shell-20261126/business.json)和
  [会话回放](../serve-conversation-public-shapes-20261218/native.json.gz)，构造客户端的历史组合。
  有些条目补了终态、示例参数与 ID。未向服务提交合成组合，未实际执行命令、写入文件或操作桌面。
  这项检查不保证外部文件仍可用，也不增加工具权限。

## 结果

[Python](client.py) 和 [Node](client.mjs) 使用六版 SDK 的进程内模拟传输。
交叉按 ID、按原键只查、从断点续读、beta 和多代理标记。分别检查路径、请求次数、首次冲突位置、标题与引用。
[上版](before.json.gz)的 24 组场景全部在发送前被拒，共 960 次。
[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1400#pullrequestreview-6468999517)指出旧式本地 Shell 和嵌套形状的问题。
[修复前补验](prior-review.json.gz)保留 22 组共 880 次，其中含来源标注的直接输入错误交付 80 次。另有 800 次提前拒绝，包括原件可核实的本地 Shell 结果和带技能的 Shell 输入。
[存储合同](../../serve-application-v1.schema.json)现区分历史页和直接追加，读取器分别核对原始输入及保留字段。直接提交仍受原有约束。

[修订后](final.json.gz)覆盖原例和补验，扩为 119 组。4,760 次操作中正常交付 1,800 次，发送前拒绝 1,760 次，
在首个冲突页拒绝 1,200 次。另有 Python 84 项、Node 115 项针对性检查和 14 项合同检查。
首轮稀疏检出缺少一组已有回执，补取同提交文件后单独重跑通过。

```sh
python3 -IB docs/evidence/serve-registered-actions-20261223/verify.py
```

重跑 SDK 需在项目独占租约内给上述命令追加[路径表](../serve-prompt-references-20261223/README.md)。
[单轮](../serve-registered-action-reader-20261223/README.md)、[续答](../serve-registered-action-package-20261223/README.md)及
[标题核对](../serve-action-project-title-20261223/README.md)分别核验。现有设备程序没有变化。
