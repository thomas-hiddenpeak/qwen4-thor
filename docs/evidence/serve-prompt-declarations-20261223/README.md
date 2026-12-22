# 按调用时的目录核对注册提示工具

[#1370](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1370) · [用法](../../SDK_METHOD_COMPATIBILITY.md#核实两轮注册提示) · [独立包与回退](../serve-prompt-declarations-package-20261223/README.md)

父轮原请求省略 `tools` 时，从应用保存的注册版本取默认声明。显式传列表则整个替换默认值，空列表也生效。
先独立核对版本与生成选项，再用展开副本比对调用、参数和结果。两次核对都必须看到同一份有序输入。
按[模板展开](../../../src/server/prompt_registry.cpp)、[目录](../../../src/server/responses_tool_catalog_history.cpp)
和[结果合同](../../../src/server/tool_result_contracts.cpp)处理历史、模板和显式输入中开发者的追加声明。
调用之后的声明不能替换已经执行的合同。两轮输入均与保存页逐条核对。
不在原请求中增加本地版本、改写原历史、从响应推断声明或据此派发工具。

## 结果和边界

* [原记录](old.json.gz)来自 `0a087a83ba183027262b6bfce6fb568ef71d035b` 的工具助手。
  [样本](declarations.py)沿用[上组](../serve-followup-prompt-20261223/README.md)视频工具业务值与流事件。
  注册版、声明、覆盖、输入页及异常为模拟对照。六个实际 SDK 走内存传输，未访问真实账户或启动模型。
  按 ID 或原键查回，48 个输入 × 普通或 beta 与多代理头的四种组合 × 十个入口。
  1,920 项中 160 项正确交付，1,040 项正确拒绝，720 项合法输入被误拒。
* 初版增加模板声明后，先行检查仍使用覆盖前的请求，误拒模板改写参数或工具类型的合法调用。
  保留 `overridden-arguments` 与 `overridden-family` 两组。修复后加入断点及跨页对照。
  [最终记录](observed.json.gz)共 68 × 4 × 10 = 2,720 项，预期交付 1,560 项，拒绝 1,160 项。
  原误拒均消除。共 8,360 次 GET 与 640 次带原键的只查 POST，逐项核对路径、选择、页游标和业务值。
  覆盖同名函数与自定义工具、显式空列表、缺少声明、错误角色与版本、参数和输出格式、缺页和后置声明。
* [上一组](../serve-followup-prompt-20261223/README.md)3,120 项结果不变。Python 21 项与 Node 16 项单元通过。
  [类型检查](../serve-followup-prompt-20261223/contract.mts)与六版 SDK 在独立包重放通过。
  仅核实有独立来源的客户端函数、自定义工具及其命名空间。模板中的发现结果、调用、引用和托管工具另需证明。
  这里没有改变模型执行、持久状态、工具审批或设备登记。

## 复核

执行 `python3 -IB docs/evidence/serve-prompt-declarations-20261223/verify.py` 可离线重建样本并核对两批记录。
在项目独占租约内追加上组的 SDK 路径表可回放当前版本。旧对照用同一 `collect` 和 `verify` 中的 `initial` 子集，
取上述原提交的十个客户端文件。需回退时保留版本、执行记录和原提交，涉及模板声明的任务保留新版。
