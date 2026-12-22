# 项目查询中的程序与多代理历史

[#1401](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1401) · [应用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对程序和多代理历史) · [L1 回执](change-validation.json)

通过 Python 或 Node 核对已保存的查询时，应用应能继续取得本轮标题和引用，并拒绝不属于这次查询的内容。
这里验证客户端能看到的材料。程序指纹、原始工具权限和执行结果仍由服务核实。

## 路径与依据

* [模板登记](../../../src/server/prompt_template.cpp)使用普通输入合同。程序、调用和结果可作字面输入。
  多代理专有项要通过已有条目的引用，向 Responses 请求发送 `OpenAI-Beta: responses_multi_agent=v1`。
  [HTTP 选择](../../../src/server/chat_http.cpp)与查询参数 `beta` 相互独立。
  [#1403](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1403)保留多代理专有项直接登记的原生工作。
* [展开](../../../src/server/responses_state.cpp)后，[原生输入](../../../src/server/responses_input.cpp)
  按 ID 维护程序及子调用，结果须在所属程序结束之前出现。[省略目标](../../../src/server/tool_result_contracts.cpp)
  还要排除同一调用方下的其他匹配。调用方标识与[程序原始授权](../../../src/server/responses_program.cpp)分开核对。
* [程序原记录](../serve-programmatic-business-20261113/README.md)含本地计算、函数和自定义工具实际查询。
  [原始多代理页](agent-items.json)的摘要与[实机记录](../serve-responses-agent-history-20261123/checks.json)一致。
  首次合成样本两行都有代理名。换用实机条目后复现拒绝，因为结果没有代理名。修正后以动作和调用 ID 配对，
  调用方与结果参与者各自保留。页面增加、删除或改写参与者仍会改变核对结果。

## 执行与边界

[22 组旧版对照](before.json.gz)在 `19730825e05d` 合入的原客户端上全部提前拒绝，共 880 次。
其中普通模式对多代理引用的拒绝符合预期。修后用[场景生成器](cases.py)把既有记录和反例放进两轮项目查询。
程序内容、状态和参与者变化是合同样例，不证明重组的指纹或历史可以在设备上重新执行。
[Python](client.py) 与 [Node](client.mjs) 使用六版 SDK 进程内模拟传输。
[172 组结果](final.json.gz)共 6,880 次，交付标题及引用 1,800 次，请求前拒绝 4,120 次，在冲突页拒绝 960 次。
覆盖按 ID、原键只查、断点、两种选择参数及组合。未启用模型或执行程序。

开发检出首次缺少已登记的历史夹具，默认 Python 未装 SDK，恢复相关文件并选择现有 Python SDK 后，
针对性通过 Python 155 项、Node 170 项。含程序补丁和 Shell、断点内容变化、取消前拒绝以及程序授权保护。
首轮审查补充了同步等待、子消息和省略子函数目标的反例。原版在两种语言各有两项失败。
补上子消息公开页的空概率数组，修正测试中省略消息类型的读取后，检查包括重复下属回复、
回复者不符、越过同步调用的推理与程序，以及缺失或更换调用方的原件。
独立应用可选[单轮包](../serve-registered-program-reader-20261223/README.md)、[续答包](../serve-registered-program-package-20261223/README.md)或[标题包](../serve-program-project-title-20261223/README.md)。

```sh
python3 -IB docs/evidence/serve-registered-program-20261223/verify.py
```

需要重放时，在项目独占租约内为上述命令追加[六版 SDK 路径表](../serve-prompt-references-20261223/README.md)。
