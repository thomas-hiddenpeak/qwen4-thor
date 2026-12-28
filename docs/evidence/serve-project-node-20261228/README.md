# Node SDK 多轮项目查询与中断对账

[引擎 #1700](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1700) 和
[工具仓 #37](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/37) 属于 L1。
新任务使用[固定工具仓源码和命令](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/06b20eca9ed826381940ba6a60586ec62da07a20/README.zh-CN.md#用-node-sdk-查询项目资料)。
[工具仓 PR #38](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/38) 合入后，
[公开主线](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/bae8d9e84b71f2eaf7dd7be13a6affd20425c161)浅克隆与核验的源码树相同，
[主线检查](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/actions/runs/52251880594)通过。

## 业务记录与结论

[采集程序](collect.py)从临时私有目录读取[公开登记记录](../native-device-20261228/issued.json#L4-L7)。
真实 SDK 使用内存传输。第一次响应请求读原文，第二次响应引用原文或在收到部分流后中断。
[六次结果](observed.json)包括回填到第二次请求的实际原文、整份文件摘要、两次捕获字节数和恢复状态。
每组各有一次能力查询、两次 Chat 和一次工具执行。两次离线检查均得到相同状态，未增加请求。

| SDK | JSON | SSE | 读取完成后续答中断 |
|---|---|---|---|
| 6.34.0 | 引用 L4–L7 | 引用 L4–L7 | `REQUEST_OUTCOME_UNKNOWN`，已完成一次读取，无自动重试 |
| 7.47.0 | 引用 L4–L7 | 引用 L4–L7 | `REQUEST_OUTCOME_UNKNOWN`，已完成一次读取，无自动重试 |

客户端检查服务约定、引用与写入状态。模拟回答不能证明模型遵循了指令。
本轮未加载模型、启动设备服务或联络供应商。沿用 rev798，未变更任何客户机上的旧操作。
[旧引擎检出](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/1376674513d5ca0f551d30a4dc91206e5d3e9f9a/tools/serve_protocol)保留旧命令。
回退和在途日志按[原入口说明](../../../tools/serve_protocol/README.md#项目查询与恢复)处置。

## 失败与修正

旧引擎在 `-IB` 模式下导入 `js_client` 失败。非隔离模式省略摘要时，旧适配器将空值作为固定摘要，7.47.0 在发起 Chat 前报告 `protocol identity mismatch`。
迁移后通过包名导入。两仓均区分未指定和显式错误的摘要。
首次浅克隆发现英中文档命令不一致，已统一。
[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/38#pullrequestreview-6527455341)发现重写 JSON 会丢失能力文档的原始字节数与数字类型。
两仓均复现 70 KiB 无别名响应及 `schema_version: 1.0` 被接受。修复后在 Chat 前拒绝两例。
原有别名额外预算仍有效。工具仓还验证两端解释有分歧时停止。

[分发核对](delivery.json)列出 23 个工具仓文件的摘要及各版 SDK 的 19 项实测名称。
工具仓另从浅克隆执行默认发现的 199 项，其中 169 项直接通过，30 项用 Python SDK 3.55.1 补验通过。
引擎保留的验收适配器在原 7.47.0 上执行 20 项桥接检查。各组测试有重叠。
四套客户端归档复建后逐字节一致，解包分别核对 8、10、16、14 份文件。
[Batch 和 Evals 清单](../serve-tool-usage-20261228/batch-evals.sha256)18 项不变。

## 复核

从本引擎提交的根目录执行。第一条只读本仓，第二条可选，`tools_checkout` 指向上述可信工具仓版本。

```bash
e=docs/evidence/serve-project-node-20261228
python3 -IB "$e/verify.py"
python3 -IB "$e/verify.py" --tools "$tools_checkout"
```

重新采集需干净的工具仓 `06b20eca9` 检出，`sdk6` 和 `sdk7` 指向已安装的两个 SDK，Node.js 22+ 和 Python 3.11+。
使用新的输出目录并按项目要求全程持锁。以下命令只使用测试传输。

```bash
run=.q4t-work/node-record-replay
mkdir "$run" &&
python3 -IB tools/evalscope/gpu_exclusive.py --output "$run/lease" --compute-backend nvml --nvml-session -- \
  python3 -IB "$e/collect.py" "$tools_checkout" "$sdk6" "$sdk7" >"$run/observed.json"
```

以租约状态、两个工具计数、请求顺序、原件摘要、引用和终态为准。输出目录不得用于恢复其他操作。
