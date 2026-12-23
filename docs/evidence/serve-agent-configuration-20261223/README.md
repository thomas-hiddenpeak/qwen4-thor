# 查回已提交的多代理任务

[#1438](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1438) 接续[保留的历史消息](../serve-retained-messages-20261223/README.md)。
[创建合同](../../../src/server/responses_plan.cpp)按字段是否出现判断命名选择。[原键查回](../../../src/server/responses_api.cpp)按命名选择区分目标。
[响应快照](../../../src/server/responses_output.cpp)允许省略这项配置。可见配置不得覆盖原请求，局部投影不能授予新工具权限。

* [项目查询样本](cases.py)沿用[项目记录和审批](../serve-verified-project-title-20261223/README.md)，独立改变父轮、续答或两者。
  保留原键只查回、按 ID 读取、断线续读、六版 SDK、Python 同步和异步、Node、beta 查询与命名头四种组合。
  覆盖省略、空、启用、禁用、零、整数形式的小数，另有缺少开关、错误字段、布尔数、负数和非整数。
* [改动前](before.json.gz)主线 `ccb91d5bd18d8b8b9210ad42e31166f12e92268f` 和修后版本使用同一套输入样本和 SDK 驱动，67 组共 2,680 次都能交付标题。
  [改动后](after.json.gz)1,120 次配置错误，420 次查回选择缺失，均在访问 SDK 前拒绝。
  [逐项核对](verify.py)其余 1,140 次交付，7,600 条 GET 和 380 条只查回 POST，保持原方法、路径、分页、断点位置、选择与结果。
  本地父轮只有配置时，允许续答不携带该字段。涉及多代理条目的历史仍按原规则检查。
* 初次新增检查，两端均未拦截错误选择和绑定，Python 异步尝试访问模拟客户端。追加复现了冲突终态回放和原始数值舍入。
  修后 Python 读取器 601 项和续答 26 项，Node 577 项和续答 19 项。保留取消、先前签发的断点、最初的请求材料和审批。
  使用模拟传输。未新增模型推理、外部请求、审批、设备或持久化变更。

[首轮独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1441#pullrequestreview-6473975541)发现部分 Python SDK 将未声明的回包配置放入 `model_extra`。
使用真实 SDK 模拟传输另加 720 次对照，独立于上面的 2,680 次。[修正前](echo-before.json.gz)为 `da5b279174b36fc9710219392925efa4027a5398`。
四版 Python 按 ID、原键查回及 2.8.1 续读共 144 次误交付，其余冲突能被识别。
[修正后](echo-after.json.gz)缺少选择的 360 次均未发送，配置冲突的 240 次在首次响应后停止，未查输入页。
合法配置和普通 JSON 中恰好名为 `model_extra` 的字段共 120 次交付。原件、正文及分页保持不变。

在源码目录用 `python3 -IB docs/evidence/serve-agent-configuration-20261223/verify.py` 检查记录。
在项目独占租约内附上 [SDK 路径表](../serve-prompt-references-20261223/README.md)重放修后用例。
[八文件包](../serve-agent-configuration-reader-20261223/README.md) · [十文件包](../serve-agent-configuration-package-20261223/README.md) · [十六文件包](../serve-agent-configuration-title-20261223/README.md)
