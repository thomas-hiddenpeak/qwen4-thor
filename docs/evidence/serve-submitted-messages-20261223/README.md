# 在项目资料查回和工具交付前核对实际提交的消息

[#1434](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1434) 对照[消息联合](../../../src/server/responses_item_shape.cpp)、[输入与引用处理顺序](../../../src/server/responses_state.cpp)、[媒体来源](../../../src/server/file_input.cpp)、[普通创建](../../../src/server/responses_plan.cpp)和[模板追加输入](../../../src/server/prompt_registry.cpp)。

* [72 组样本](cases.py)来自[只读项目资料](../serve-verified-project-title-20261223/README.md)。父轮分别直接带上历史和使用注册前缀。
  按原 ID、原键和断点用[同一适配器](../serve-prompt-catalog-tools-20261223/README.md)回放六版 SDK 的标准、beta 与多代理选择。
  断线续读使用合法原件，损坏原件的续读另在单元中确认不会交付工具、发起查询或污染断点。
* [修正前](before.json.gz)取自 `66a7321a57188222b323e81c94003b7ea7ff62b0`。输入中的空 ID、空状态可能被页面补齐，缺失或冲突的图片来源可能被隐藏。
  其中 640 次仍交付标题，另 800 次在第三次请求后才失败。两端此前还在正文为 `null` 时交付过工具调用。
* [修正后](after.json.gz)所有 1,440 次错误均在发送前拒绝。1,440 次合法查询的标题、引用和每次请求保持一致。
  [验证器](verify.py)核对 9,600 次 GET 和 480 次只查回 POST 的分页、查询、确认序号与标头。
  覆盖真实输入里的花括号、短消息、带类型或 ID 的历史、图片和文件。没有下载媒体、派发工具、启动模型或更新设备。
* Python 252 项、Node 174 项定向通过。初次新增用例在 Python 有 19 处缺少拒绝，Node 两组失败。
  旧测试中出现带 ID 却缺状态、图片缺细节的原件。补全合法样本，保留原断点和历史冲突断言，另测旧写法被拒绝。
  本次输入改成显式空值曾抢先报消息错误，已恢复先报断点不一致。普通创建拒绝空输入，注册提示允许空的追加输入。
* [首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1437#pullrequestreview-6473549184)与[首轮检查](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/51252018313)后补测。
  无模板的多代理消息查回、按键、续读和取消要求原选择。消息与推理、引用或注册前缀冲突时拒绝。
  MCP 审批区分注册提示的空追加和普通请求的空输入。另两组动作夹具改用完整状态和文本部件，保留原冲突断言。
  保留本地历史冲突的错误类别，两端读取器分别通过 598 和 574 项。
  [复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1437#pullrequestreview-6473593941)后补测压缩条目省略 ID 时与消息的冲突。覆盖同号、异号、两种顺序和模板拼接。

用 `python3 -IB docs/evidence/serve-submitted-messages-20261223/verify.py` 离线核对。
在项目独占租约内可追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)复放。
[八文件包](../serve-submitted-messages-reader-20261223/README.md) · [十文件包](../serve-submitted-messages-package-20261223/README.md) · [十六文件包](../serve-submitted-messages-title-20261223/README.md)
