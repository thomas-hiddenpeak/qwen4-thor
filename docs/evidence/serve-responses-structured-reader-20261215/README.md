# Responses 结构化终态与断点续读

2026-12-15，A07、A12、Q01、Q02，客户端 L1。未改动原生服务、设备登记、持久任务或游标格式。rev782 的主包和回退包仍是原来的读取器。

## 缺陷与修复

[输入和回包](../serve-matroska-selection-20261215/README.md)来自 #613 的一次 Thor 短验。请求明确要求 `start` 和 `end` 两个字段。采用相同的损坏文本替换所有增量、完成事件和终态时，旧客户端仍会认为文字一致，并提交 19 号终态。该情况来自故障注入，原始服务回答正确。

Python 和 Node 读取器现在会在迭代或补查前记录 `text.format` 及根对象要求。对完整答案检查语法、重复键、Unicode、数字长度、嵌套深度、节点数、正文上限、必填和禁止的根字段。读取器保留原始 SDK 对象及数字文本。工具等待、拒答、预热和非完成诊断保留各自的语义。使用时需要[传入原请求](../../../tools/serve_responses/README.md#visible-answers-and-resumable-streams)。完整 Schema 值约束由原生服务执行。

## 有界验收

[矩阵](matrix.py)的成功场景含原始 JSON、20 帧 SSE、每个断点和按 ID 补查。七类故障分别是缺字段、多字段、顶层数组、截断、转义后重名、孤立代理码和非 JSON 数值。每类覆盖直接回包、存储补查、全流及仅剩终态四条路径。六个版本均通过本地模拟传输回放，未新增线上请求。

| 每个 SDK 版本的行为 | 正常通过 | 损坏误收 | 读完整个坏流后的游标 | 只重读坏终态后的游标 |
|---|---:|---:|---:|---:|
| [修复前源码](before.json) | 23 | 28 | 19 | 19 |
| [rev782 同摘要的两套读取器](registered.json) | 23 | 28 | 19 | 19 |
| [修复后源码](current.json) | 23 | 0 | 1 | 18 |

旧包的 Python、Node 及声明逐份比对，主备相同后复用一组运行结果。四版 Python 与两版 Node SDK 每版每个场景只执行对应的读取路径，没有自动重试。另有 [67 项 Python](python.log) 与 [63 项 Node](node.log) 单元测试，含原请求被回调修改、异常后更正重读和超限反例。

在该提交运行 `python3 -IB docs/evidence/serve-responses-structured-reader-20261215/verify.py` 可重放 Python 合同并核对两套分发身份、全部 SDK 判定和游标。六版 SDK 的原始执行入口是 [replay.py](replay.py)。[分发计划](plan.json)相对 #612 只改变三个 Responses 客户端文件。使用随包读取器的客户随下一次综合发行升级。
