# 续读时核对注册提示的缓存、压缩与访问设置

[#1391](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1391) · [使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示的缓存压缩与访问设置) · [回执](change-validation.json)

## 21 个可注册的 Responses 字段

[原生注册](../../../src/server/prompt_template.cpp)区分 Responses 与 Realtime。[复核程序](verify.py)对照 Responses 字段集合。
以下为各字段的核对入口，每项仍受原件、部署及可见回包的限制。

| 字段 | 现有核对 |
|---|---|
| `model`、`instructions`、`reasoning`、`temperature`、`top_p`、`max_output_tokens`、`truncation` | [生成设置与模板变量](../serve-registered-generation-20261223/README.md) |
| `text` | [继承格式](../serve-verified-project-title-20261223/README.md) |
| `input` | [条目引用](../serve-prompt-references-20261223/README.md)、[已结算的调用](../serve-prompt-results-20261223/README.md)。带推理过程等异构历史的工具目录仍需专项核实 |
| `tools`、`tool_choice`、`parallel_tool_calls`、`max_tool_calls` | [工具搜索和声明](../serve-prompt-search-20261223/README.md) |
| `include`、`top_logprobs` | [两轮原件和输出投影](../serve-followup-prompt-20261223/README.md) |
| `prompt_cache_options`、`moderation` | [预热、审核和计量](../serve-registered-moderation-20261223/README.md) |
| `prompt_cache_key`、`prompt_cache_retention` | 按[缓存策略](../../../src/server/prompt_cache_policy.cpp)区分空键、无键、512 个字符上限和两种内存保留期拼写 |
| `context_management` | [服务端](../../../src/server/responses_plan.cpp)接受至多一条压缩规则。策略无公开回显，核实原件、有效值和断点绑定 |
| `access_programs` | 按[服务实际选择](../../../src/server/access_program.cpp)区分显式请求、本机默认和回落。公开模型名可以是别名。核对回包及变化，不授予权限 |

## 证据范围

[访问选择](../serve-access-program-business-20261110/)、[缓存](../serve-prompt-cache-business-20261110/)和
[自动压缩](../serve-compaction-business-20261109/)共七份原机记录。先直接读原件，再将设置移入注册定义。
单元回归还核对更换断点字段、取消期间修改模板、原始 JSON 冒充 SDK 扩展属性、显式空对象覆盖。
独立审查时复现了两处缺口。缺少创建时间仍有存储或计量字段的回包不能省去设置。
进度只有 ID 和状态时仍可读，出现实际选择却缺少绑定它的工具选择时，先拒绝并保留原断点。
Python 54 项、Node 51 项通过，修订后六版 SDK 读回与前轮逐项一致。

[SDK 场景](cases.py)固定[已审批的文档查询](../serve-verified-project-title-20261223/README.md)，组合缓存与访问字段并核实标题及引文。
[Python](client.py) 四版同步与异步、[Node](client.mjs) 两版分别切换 beta 与多代理头，
覆盖 ID 查回、原键只查和已有断点续流。使用项目租约内的模拟传输，没有实际改变授权、执行压缩或重新启动模型。

| 对照 | 场景 | 合法交付 | 冲突被放行 | 发送前拒绝 | 首次读回后拒绝 |
|---|---:|---:|---:|---:|---:|
| [主线 c5ee9ce064c3](before.json.gz) | 46 | 1,080 | 760 | 0 | 0 |
| [修订后](final.json.gz) | 111 | 1,800 | 0 | 880 | 1,760 |

首轮候选误拒 704 次。两代 Python SDK 在 `model_extra` 中保留不同字段，读取器现在同时核对声明和扩展属性。
重新验证保留全部原场景。拒绝后没有继续读取输入页，合法交付每次核对六个请求。断点后修改实际选择或策略摘要也会停止交付。

```sh
python3 -IB docs/evidence/serve-registered-selection-20261223/verify.py
```

在项目独占租约内追加[SDK 路径表](../serve-prompt-references-20261223/README.md)可重放组合。
[八文件单轮包](../serve-selection-reader-20261223/README.md)与[十文件续答包](../serve-selection-package-20261223/README.md)分别验包。设备登记不变。
