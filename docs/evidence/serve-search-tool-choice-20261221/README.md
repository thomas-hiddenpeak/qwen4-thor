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

## 首审后补验

[独立首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1176#pullrequestreview-6438211887)指出允许列表会忽略拼错日期的类型，文件搜索也漏查存储和结果数量。两组均以相同原生程序和十个本地入口检查，初始误判分别保留。每组只统计本组输入，含先前出现过的正常请求。

| 组别 | 输入与原生准备 | 每个本地入口的变化 |
|---|---|---|
| 名称与日期 | [12 个请求](variants.py)，[原生结果](variants-ready.txt.gz) | [修订前](variants-before.json.gz) 6 个误放行，[修订后](variants-after.json.gz)全部一致。原生准备对未知名称返回 `responses_input_resolution_required`，没有推断为 HTTP 400 |
| 文件搜索声明 | [32 个请求](limits.py)，[原生结果](limits-ready.txt.gz) | [修订前](limits-before.json.gz) 20 个误放行，[修订后](limits-after.json.gz)全部一致。存储超过 16 个属于资源超限，ID、分数与结果数错误属于无效请求 |

允许列表成员复用同一请求的单工具选择合同，禁止嵌套列表。文件搜索的 ID、数量和分数约束仅作用于待提交的工具和历史。未改写 SDK 回包或会话存档。可将复查命令中的 `replay.py` 分别换为 `variants.py` 和 `limits.py`，依次与解压后的 `variants-after.json.gz` 和 `limits-after.json.gz` 对照。

## 限制只用于创建和计数

[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1176#pullrequestreview-6438294547)发现第一次修订把文件搜索约束加到了提示模板和压缩请求共用的历史定义。现改在创建和计数的根部检查本轮声明及两种历史更新。含 51 个结果配额的既有历史仍能读取，实际提交创建或计数时才应用本轮限额。

[边界脚本](boundary.py)对两种输入各检查 11 个入口。每组值依次为应用、打包合同。[首审提交](boundary-cc9e830cc.json.gz)每份均接受 22 例。[第一次修订](boundary-e001a2758.json.gz)只接受 4 个会话存档，对模板和压缩多拒绝了 10 例。[本次修订](boundary-current.json.gz)接受原来的 14 个模板、压缩和存档请求，拒绝 8 个创建与计数请求。可用复查命令运行 `boundary.py`，与解压后的 `boundary-current.json.gz` 比较。
