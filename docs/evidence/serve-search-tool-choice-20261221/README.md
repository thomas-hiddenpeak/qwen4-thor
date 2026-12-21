# Responses 搜索选择与计数

[#1172](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1172) 的 L1 源码交付。基线 `30a3d79c589a0856aaa3080391f951b8685416d3`。
[接入说明](../../SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)覆盖普通与多代理入口。回退到基线时创建和计数改用允许列表，调用人自行核对声明并由服务确认。

## 复现和修订

[样例](cases.py)按固定顺序生成 [144 个不同请求](inputs.jsonl.gz)。覆盖普通与预览网页搜索各两种拼写、文件搜索、显式与列表选择、混用、同名函数、不同版本、重复声明和发现历史。正例 63、反例 81。所有结果均为计划检查，不访问网页、文件库、向量数据库或模型。

[早期中间结果](early.json.gz)保留 15 条经过[工具转换](../serve-native-computer-20261221/probe.cpp)却不满足最终约束的记录。初版 135 条中两条文件搜索重复选择完全相同。按原始输入去重、另加十条发现历史后，保留 14 个不同的延后拒绝。它们包含重复展开的工具和没有对应声明的函数。

[最终原生结果](ready.txt.gz)来自[准备检查](../serve-public-tool-choice-20261221/probe.cpp)，已比对[原生程序与服务库摘要](../serve-public-tool-choice-20261221/preparation-link.json)。每四行依次为普通创建、普通计数、beta 创建与 beta 计数的共享准备路径。比较包含输出约束。此处用相同的内联输入设置计数与 beta 开关，不代表路由层、外部资源或实际 token 数量已验。

[修订前](before.json.gz)每个创建入口有 76 个误放行，每个计数入口有 64 个误放行、12 个误拒绝。[修订后](after.json.gz)两个常用校验器及应用和打包合同的普通与 beta 创建、计数共十个入口均与原生准备检查一致。语义判定需要 q4t 的扩展校验器。未更换设备、独立包、SDK 或回包合同。

## 复查

从仓库根目录运行。第一条只读存档，第二条需要项目合同校验环境。复查后续版本时请核对合同版本。

```bash
d=docs/evidence/serve-search-tool-choice-20261221
python3 -IB "$d/verify.py"
"$Q4T_SCHEMA_PYTHON" -IB "$d/replay.py" | cmp - <(gzip -dc "$d/after.json.gz")
```

生成合同用例还覆盖真实未知历史、显式代理开关、容量 127 与 128、同名函数。未声明为公开函数的内部搜索名称仍可能被原生接受，见 [#1175](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1175)。程序工具与函数选择的相邻差异见 [#1174](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1174)。

## 网页合同检查环境

提交 `203d2dbd8` 的受影响检查通过前四组后，网页合同因系统环境缺少 `referencing` 停在导入阶段。另查到测试必须读取显式的 `Q4T_WEB_API_OUTPUT`。现由受影响检查选择器选择仓库固定的校验环境。未指定目录时使用[七份无损原生 CPU 记录](web-cpu.json.gz)。显式指定时只读所给目录，缺少文件会失败。

[原生测试与链接摘要](web-cpu-source.json)对应[测试入口](../serve-responses-creation-receipt-20261217/entry.cpp)和[网页测试源码](../../../tests/server_responses_web_test.cpp)。原生四项检查使用示例索引、模拟增量和进程内对象存储，未向外发送请求或执行模型。输出按文件校验后保存，保留原始换行。五项网页合同在两个数据入口均通过。显式传入不存在的目录时，三个依赖数据的用例如期报缺少文件。可从仓库根目录运行以下检查。

```bash
python3 -IB tools/ci/selected_unit.py tools/serve_responses/test_web_contract.py
```
