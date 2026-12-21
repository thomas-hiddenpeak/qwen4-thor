# 程序工具和混合允许列表

[#1174](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1174) 的 L1 源码交付。基线 `bd3eabb14f70a7f91fb441e2c793ff0256c8c9f4`。回退到基线时需自行核对程序工具和函数选择，仍由服务最终确认。[接入说明](../../SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)适用于创建和计数。

## 复现和结果

[样例](cases.py)生成 [82 个不同请求](inputs.jsonl.gz)，其中 34 个合法。检查程序工具和解释器的声明、直接与列表选择、同名函数、仅允许程序调用、容器标识、历史更新及函数和自定义工具选择中的多余字段。

保留[首次结果](initial-cc9e830cc.json.gz)，在 `cc9e830cc45cb7f099688e2526bf6bdceb7eb2bd` 每个入口误放行 36 个。合入 [#1176](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1176) 后复查，[基线结果](before.json.gz)每个入口仍误放行 32 个。两轮均无误拒绝。[本次修订](after.json.gz)后十个入口均符合预期。十个入口包括两种常用校验器、应用合同和打包合同的普通与 beta 创建和计数。语义检查使用项目的扩展校验器。

[原生记录](ready.txt.gz)对照[准备检查](../serve-public-tool-choice-20261221/probe.cpp)和[链接摘要](../serve-public-tool-choice-20261221/preparation-link.json)。程序 SHA-256 为 `06b82d8a99d16c8ddfb2ebb5e9c81e010b8fae23719e8b2c293812b5faa907cf`。每个输入按普通创建、普通计数、beta 创建、beta 计数依次运行共享准备与输出约束，包含 6 个只能在最终输出约束中发现的错误。没有请求路由、模型、容器、工具或设备操作。未核实外部资源和 token 数。未提供的父响应由服务解析。解释器使用自动选择或禁用选择时的无效调用方，以及搜索内部名称的服务端检查留在 [#1175](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1175)。

## 离线复查

在仓库根目录检查留档。后两行使用项目合同测试所需的 Python 环境。

```sh
d=docs/evidence/serve-program-tool-choice-20261221
python3 -IB "$d/verify.py"
python3 -IB "$d/replay.py" | cmp - <(gzip -dc "$d/after.json.gz")
```
