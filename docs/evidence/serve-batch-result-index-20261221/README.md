# 按原输入核实 Batch 结果文件

对应 #1097，A08、A09、A12 和 Q01。L1 本机离线，对比基线 `a50d05ce642671c711b1259429771596a3792bab`。
[使用示例](../../SERVE_ACCESS.md#按原输入核对-batch-结果文件)适用于同一提交的 Python 和 Node 源码，独立 Chat 和 Responses 包与 rev794 均未变。

## 结论

[观测](observations.json.gz)与独立重建的行位置、含 LF 的字节数及 SHA-256、文件和任务 ID、结果与请求 ID、HTTP、Responses 和错误状态完全相符。
26 个有效样本各运行四次，104 次均返回完整索引。82 个反例各四次，328 次均拒绝。
Python 读整段与 37 字节块，Node 读整段与 71 字节异步块。反例包括漏行、额外文件、两文件重复、错误任务、行次序、长度与摘要冲突、截断、非法 JSON 和容量失败。
Chat 混合任务的第二行 502 与首行分开，取消任务保留 HTTP 200 内的 cancelled。
程序查询的五行还原为 400、200、400、200、200，两个错误没有顶替后续答案。

* 从 [Batch 业务](../serve-batch-business-20261111/)取 Chat、Completions、Responses、取消和回退任务，从[审核](../serve-moderations-business-20261111/)取正常任务，复用这六组输入、创建 ID、终态和结果原件。
* [向量](../serve-embeddings-business-20261111/)两组保留终态与结果字节，输入为重建样本，ID 来自终态。[程序查询](../serve-program-batch-20261220/README.md)按已脱敏数组重新编码。文件元数据根据原生写出规则和字节长度重建，创建时间取任务终态时间，显式期限变体另作调整。其余为标注的变体，见 [cases.py](cases.py)。
* [原查询](../serve-sdk-batch-receipts-20261218/README.md)使用 Python 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步，以及 Node 6.34.0、7.47.0。重新采集当前源码，1,150 条观测与原修复版逐项一致。另有 Python 12 项、Node 12 项定向单元通过，两版 Node 的新旧调用示例通过 TypeScript 5.9.3 严格检查。未新增实机请求或模型启动。

## 首轮评审修复

[初版观测](initial.json.gz)用 `751486edd3b2d3662f749bae231976751e1855c4` 的两个读取器运行扩展输入，合计 12 次误拒、104 次误收。
修复后生成接口逐行核对模型别名，向量和审核用批次规范名。Chat 与 Completions 的显式请求标识核对成功正文，响应行仍保留单独的执行标识。
Responses 不允许重复资源、错误 ID 或冲突完成时间。每份文件核对实际保留秒数，默认 30 天。
首次收紧时间字段时，通用 File 类型的到期字段可选，导致严格类型检查失败。[类型示例](types.mts)补上读取前的显式检查，两版复验通过。
这些校验不能独立证明部署时注册过该别名，仍须核实原任务和文件来源。

## 重放

从仓库根目录运行 `python3 -IB docs/evidence/serve-batch-result-index-20261221/verify.py` 重建预期和 Python 结果并校验已记录的两端观测。
重采集需要 Node 22 或更新版本和上述六版 SDK。用空目录 `$work`，`$plan` 为含 node 可执行文件路径及 sdks 映射的 JSON，键为 python-版本或 node-版本，值为 Python 可执行文件或 openai 包目录。

```sh
python3 -IB docs/evidence/serve-sdk-batch-receipts-20261218/run.py "$plan" tools/serve_responses "$work/lookup" after
python3 -IB docs/evidence/serve-batch-result-index-20261221/verify.py "$work" "$work/lookup"
```

## 限制与回退

适用于原生 q4t 行顺序、文件命名和终态。进度中或失败任务即使有前缀文件也不能按整批消费。
调用者需确保原件来自同一可信入口、租户和任务。相同 ID、长度和字段不能排除同形内容替换。
已有独立摘要时传入校验，读取索引所指字节时再核对行摘要。索引只检查行与接口外层，仍须按业务合同复查正文、工具决策和执行记录。
若回退到旧源码，保留原输入和结果，人工核对两份文件和每行状态。未知时勿重发或重复执行。
