# Evals 模型用量、任务状态与评分读取

2026-12-18 · L1 · [起点 6ef94220e](base.txt) · [文件清单](reader.json) · [使用方法](../../SERVE_ACCESS.md)

## 可直接取用

Python 使用 `EvalRun`、`EvalOutputItem`、`EvalPage` 或 `AsyncEvalPage` 配合原始响应的 `parse(to=...)`，Node 使用 `readEvalResource` 或 `readEvalPage`。运行创建的原键查回也使用相同校验。服务必须声明写入回执方可使用查回。沿用[上一版的查回跳转保护](../serve-sdk-replay-redirects-20261218/README.md)。本次无需更新设备、切换主备或覆盖 Chat 与 Responses 读取器。

从对应提交的仓库根目录导出独立包。归档只有四个读取器与声明文件及许可证。先核对摘要，再解压至独立目录，保留原来的客户端供回退。

```bash
mkdir -p build/clients/20f793f7d67a795895a26777e126e93b70e70930365094db338093f464586cfe
out=build/clients/20f793f7d67a795895a26777e126e93b70e70930365094db338093f464586cfe/q4t-eval-readers.tar.gz
git -c tar.umask=0002 archive --format=tar --mtime=2000-01-01T00:00:00Z 'HEAD^{tree}' -- LICENSE tools/serve_responses/eval_client.{py,mjs,d.ts,d.mts} | gzip -n -6 > "$out"
printf '%s  %s\n' 20f793f7d67a795895a26777e126e93b70e70930365094db338093f464586cfe "$out" | sha256sum --check
```

## 使用边界

- 每个模型单独累计采样、评分和嵌入调用。名称非空且唯一，调用次数为正。四种 token 数均为非负安全整数，总量等于输入与输出之和，缓存量不超过输入。Python SDK 内部字段名不能覆盖公开名称。
- 允许尚未调用模型、单次结果用多个模型、嵌入输出为零和评分中途失败。一次结果落盘前已经可能产生多次模型用量。外部提供的 `sample.usage` 不是服务端计费依据。
- 严格读取器只接受 q4t 原生的五种运行状态和三种逐行结果。扩展字段保留。评分结论使用原始布尔值，分数接受有限数字。禁止根据浮点舍入后的阈值重新判定。
- SDK 已解码后的值无法恢复所有原始 JSON 数字拼写或重复字段。此处核验可观察的类型、范围和字段关系。未验证外部平台账单和新模型质量。

## 验证

[样本来源](cases.py)为 5 份历史传输记录的 99 个运行视图，按完整内容去重为 53 份，另保留两次[原键查回](../serve-eval-write-recovery-20261217/README.md)和[原始评分记录](../serve-eval-pass-threshold-20261217/README.md)。模拟页面、变异用量与失败控制仅用于 SDK 读取校验。四版 Python 各用同步与异步，另有两版 Node。每组比较同一输入在旧源码和本次解包文件上的行为。

| 检查 | 合法且内容保留 | 原来已拒绝 | 新增拒绝 | 合计 |
|---|---:|---:|---:|---:|
| 运行用量 | 1,290 | 74 | 556 | 1,920 |
| 状态、计数与评分 | 90 | 72 | 228 | 390 |
| 总计 | 1,380 | 146 | 784 | 2,310 |

[逐例结果](results.json.gz)保留 6 个原计数转换失败，15 项 Python 回归、两组 Node 合同和两版 SDK 的 TypeScript 检查。旧版接受但转换了类型的异常值也计入误收。已按原 SDK 的值比较，未以 Python 布尔值与整数的相等性推断具体原始类型。验收时未建立外部连接或启动模型。

用 `python3 -IB docs/evidence/serve-eval-model-usage-20261218/verify.py` 复核。重放时向 [run.py](run.py) 传入版本表、读取器文件目录、空输出目录和用例组。用量组为 before 或 after，附加组为 verdicts，源码版本由传入目录决定。表的 node 为可执行路径，sdks 为六版标识到 Python 解释器或 Node SDK 包目录的映射。所有重放文件放在 build 下。
