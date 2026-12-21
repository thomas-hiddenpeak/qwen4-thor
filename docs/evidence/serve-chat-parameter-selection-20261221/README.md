# Chat 在启用约束时核对非严格工具参数

[#1125](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1125) · 2026-12-21 · A01、A04、A05、A12 · L1

取同一提交的[机器合同](../../serve-chat-request-v1.schema.json)与[配套校验器](../../../tools/serve_protocol/check_contract.py)。调用规则见[SDK 手册](../../SDK_METHOD_COMPATIBILITY.md#chat-提交前的工具参数检查)。回到 `ff73f51a5` 时，先用原生预检核对非严格函数在当前约束下是否可用。设备、独立客户端与运行时未变。

## 触发条件

[原生规划器](../../../src/server/output_constraints.cpp)在约束启用时检查工具声明。非严格参数允许开放对象、布尔子项、递归及额外属性的 schema。即使只在生成后核验实际值，参数声明自身也需要合法的结构、边界和局部引用。严格工具仍使用更窄的生成规则。[旧式归一化](../../../src/server/legacy_tools.cpp)会根据并行开关切换选择方式。

## 观测

在 Thor 复用[原生 CPU 探针](../serve-chat-stored-turn-wire-20261221/probe.json)。核对 35 份源文件、124 份头文件、生成的协议标识和可执行文件摘要。现代 13 种、旧式 7 种选择分别组合 7 组声明。全部请求带有已回填的历史工具调用。

* [原始判定](results.json.gz)保留基线与候选。每组对照 Chat 和预检的原生规划、提示准备和解析器初始化，两个入口结果相同，成功时也核对并行开关与旧式输出选择。共 88 组允许，52 组在函数参数路径拒绝。
* 逐组核对文本、视觉合同和两种 OpenAPI 发布形式下的提交、预检与按键查回原件，每版 1,120 次。基线每个入口误收 52 组，候选全部吻合。查回只验证请求形态，未访问存储。
* [53 项单测](unit.txt)通过。[原有合同](regression.json.gz)按[固定列表](selection.txt)通过 218 项，142 项允许，76 项拒绝。没有模型、HTTP、GPU、语法后端执行或设备切换。实际工具权限和回答的内容校验仍由原有执行路径负责。

## 复核

在此提交的完整仓库运行 `python3 -IB docs/evidence/serve-chat-parameter-selection-20261221/verify.py` 核对回执。
重采使用项目的 schema Python 环境与摘要相同的探针，把工作目录放在 `.q4t-work/` 下。
保留本次的 [verify.py](verify.py)，先在基线仓库的相同相对路径以探针、暂存 JSON 为两个参数执行，再在本提交仅以该暂存 JSON 为参数执行。后一步将重写本组压缩记录，使用独立副本。按原用例重跑时，向 `tools/serve_protocol/check_contract.py` 传入 `--case-list`、`--probe` 和新的 `--output` 目录。
