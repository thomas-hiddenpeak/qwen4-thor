# Chat 与 Responses 的独立 CPU 合同检查

[引擎 #1710](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1710) · [工具仓 #48](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/48) · [配套工作区](../../DEVELOPMENT_WORKSPACE.md) · [核验清单](change-validation.json)

## 可复现的故障与修复

[原始错误摘要](baseline.json)来自两个干净构建入口。基线 `de9ed2d28`
在生成头文件时执行 `set_source_files_properties`，`cmake -P` 没有可配置的编译单元。
问题早于两仓分离。引擎 `f034c8102` 仅在 CMake 工程模式下设置 METEOR 的编译选项。
两种模式仍读取同一份源清单、模板和词表，核对数据摘要。

在 [Thor 主机](device.json)上对共享构建路径做 L2 针对性验证。工程模式配置
`tests/host` 并用 Ninja 实际编译 `eval_meteor.cpp`，保留 `-ffp-contract=off`。
[生成记录](generation.json)列出两种模式一致的 19 个文件，其中 18 个与失败前已经生成的文件逐字节一致。
脚本模式也生成了 `eval_meteor.h`。临时副本替换测试词表后，脚本在生成此头文件之前报错。
原始词表及已登记包不变。

## 覆盖与边界

[Chat 探针](probe.json)调用共享的原生请求规划、提示准备和解析器初始化。
[逐项输入与观察](cases.json.gz)保存输入对象、项目 schema 校验和原生结果。
完整重放比较拒绝参数、错误对象和有效计划。助手历史中的旧式调用不应改变本轮输出格式。

| 范围 | 接受 | 拒绝 | 核对内容 |
|---|---:|---:|---|
| 320 个工具控制组合 | 186 | 134 | 16 组工具及选择字段，交叉并行开关的省略、空值、真、假和 5 组解析、流式或 JSON 条件 |
| 80 个助手历史组合 | 62 | 18 | 内容省略、空值、文本、拒绝、历史调用和两种调用格式的冲突 |
| 18 个结果回填位置 | 5 | 13 | 旧式函数与按 ID 回填的角色、字段及空值约束 |

共 418 个位置，417 个不同请求。`result-0-2` 与 `result-0-6` 均为同名函数的空结果。
逐条判定一致，所有接受项的 `legacy_output` 和 `parallel_tool_calls` 均符合本轮控制条件。
[Responses 原始输出](items.log)有 6 个测试通过，679 个本地类型向量匹配，3 个仅适用 HTTP 的向量未运行。
[首轮 37 项回归](related.log)采用引擎 `f034c8102` 和工具 `3fdc89613`。
[配套版本 39 项](paired.log)采用引擎 `51cdca867` 和工具 `1ab1bbb6b`。包含同一批 37 项和
新增的两项生成检查，共 6 个构建测试。两份日志分别保留，[来源记录](test-sources.json)
列出首轮构建测试脚本的原摘要。复核仅隐去临时目录名。

核验清单覆盖生成器读取的 1,215 个协议输入，以及另 113 个构建、源码、测试和数据输入。
除了编译器依赖和工程配置，还按实际导入和读取补入测试文件与传递依赖。
在临时副本单独改动三份 METEOR 头文件、构建测试、两套工具验收模块、配套日志和来源记录时，
八个反例都被变更检查拒绝。
本次没有请求真实服务、启动模型、执行工具、测试 SSE 终态或换包。
A01 与 A07 仍保留其他字段、响应投影、媒体历史和真实组合。

## 回放

在引擎两份工作流固定的[独立工作区](../../DEVELOPMENT_WORKSPACE.md)根目录执行。
第一条复核已保存的构建和请求结果。完整输入、配套日志和来源摘要由
[变更选择器](../../../CONTRIBUTING.md#从问题到提交)核对。重新编译需要 CMake、g++-14，逐项重放还需要安装
`tools/serve_protocol/requirements-schema.txt` 的独立研发环境。

```bash
python3 -IB docs/evidence/serve-cpu-contract-20261228/verify.py
python3 -B -m unittest tools.serve_protocol.test_build_probe
python3 -IB tools/serve_protocol/build_probe.py --output .q4t-work/chat-probe
python3 -B docs/evidence/serve-cpu-contract-20261228/verify.py --probe .q4t-work/chat-probe/contract_probe
python3 -IB tools/ci/responses_item_contract.py
```

回退时将引擎及两份工具固定点一起还原至 [基线组合](baseline.json)。
旧组合会重现上述独立检查失败，暂停依赖该检查的新验收。保留已签发证据和客户断点。
工作区不得作为发行身份。设备仍使用原 rev798。
